"""Qdrant collection, indexing, and tenant-filtered candidate retrieval."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import cast
from uuid import UUID

from qdrant_client import QdrantClient, models

from packages.config import RetrievalSettings
from packages.retrieval import (
    DenseVectorKind,
    EvidenceModality,
    RetrievalChannel,
    RetrievalPayload,
    RetrievalScope,
    RetrievedCandidate,
    SparseVectorValues,
)


class QdrantStoreError(RuntimeError):
    """Base failure exposed by the retrieval storage boundary."""


class QdrantSchemaMismatchError(QdrantStoreError):
    """The existing collection cannot satisfy this application's vector contract."""


class InvalidRetrievalVectorError(QdrantStoreError):
    """A point or query vector violates the configured collection contract."""


PAYLOAD_INDEXES: tuple[tuple[str, models.PayloadSchemaType], ...] = (
    ("authorized_user_ids", models.PayloadSchemaType.UUID),
    ("workspace_id", models.PayloadSchemaType.UUID),
    ("document_id", models.PayloadSchemaType.UUID),
    ("document_version_id", models.PayloadSchemaType.UUID),
    ("document_page_id", models.PayloadSchemaType.UUID),
    ("evidence_id", models.PayloadSchemaType.UUID),
    ("parent_id", models.PayloadSchemaType.UUID),
    ("modality", models.PayloadSchemaType.KEYWORD),
    ("deleted", models.PayloadSchemaType.BOOL),
)


class QdrantVectorStore:
    """Own one named-vector collection and enforce every retrieval scope filter."""

    def __init__(self, client: QdrantClient, settings: RetrievalSettings) -> None:
        self._client = client
        self._settings = settings

    @property
    def collection_name(self) -> str:
        """Return the configured collection name for diagnostics."""

        return self._settings.qdrant_collection_name

    def ensure_collection(self) -> None:
        """Create or validate the dense/sparse collection and payload indexes."""

        name = self.collection_name
        if self._client.collection_exists(name):
            self._validate_existing_collection()
        else:
            self._client.create_collection(
                collection_name=name,
                vectors_config={
                    self._settings.qdrant_text_dense_vector_name: models.VectorParams(
                        size=self._settings.qdrant_text_dense_vector_size,
                        distance=models.Distance.COSINE,
                    ),
                    self._settings.qdrant_image_dense_vector_name: models.VectorParams(
                        size=self._settings.qdrant_image_dense_vector_size,
                        distance=models.Distance.COSINE,
                    ),
                },
                sparse_vectors_config={
                    self._settings.qdrant_sparse_vector_name: models.SparseVectorParams(
                        index=models.SparseIndexParams(on_disk=False)
                    )
                },
            )
        for field_name, field_schema in PAYLOAD_INDEXES:
            self._client.create_payload_index(
                collection_name=name,
                field_name=field_name,
                field_schema=field_schema,
                wait=True,
            )

    def upsert(
        self,
        payload: RetrievalPayload,
        *,
        text_dense: Sequence[float] | None = None,
        image_dense: Sequence[float] | None = None,
        sparse: SparseVectorValues | None = None,
    ) -> None:
        """Persist one traceable point with the representations it supports."""

        vectors: dict[str, list[float] | models.SparseVector] = {}
        if text_dense is not None:
            vectors[self._settings.qdrant_text_dense_vector_name] = self._validate_dense(
                text_dense,
                expected_size=self._settings.qdrant_text_dense_vector_size,
                label="text dense",
            )
        if image_dense is not None:
            vectors[self._settings.qdrant_image_dense_vector_name] = self._validate_dense(
                image_dense,
                expected_size=self._settings.qdrant_image_dense_vector_size,
                label="image dense",
            )
        if sparse is not None:
            vectors[self._settings.qdrant_sparse_vector_name] = models.SparseVector(
                indices=list(sparse.indices),
                values=list(sparse.values),
            )
        if not vectors:
            raise InvalidRetrievalVectorError("at least one retrieval vector is required")
        if payload.modality is EvidenceModality.TEXT and text_dense is None:
            raise InvalidRetrievalVectorError("text evidence requires a text dense vector")
        if payload.modality is EvidenceModality.VISUAL and image_dense is None:
            raise InvalidRetrievalVectorError("visual evidence requires an image dense vector")
        self._client.upsert(
            collection_name=self.collection_name,
            points=[
                models.PointStruct(
                    id=payload.point_id,
                    vector=vectors,
                    payload=payload.to_qdrant_payload(),
                )
            ],
            wait=True,
        )

    def delete_document_version(self, *, workspace_id: UUID, document_version_id: UUID) -> None:
        """Remove all stale points for one version before an idempotent rebuild."""

        self._client.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="workspace_id",
                            match=models.MatchValue(value=str(workspace_id)),
                        ),
                        models.FieldCondition(
                            key="document_version_id",
                            match=models.MatchValue(value=str(document_version_id)),
                        ),
                    ]
                )
            ),
            wait=True,
        )

    def dense_search(
        self,
        vector: Sequence[float],
        *,
        scope: RetrievalScope,
        vector_kind: DenseVectorKind = DenseVectorKind.TEXT,
        limit: int | None = None,
    ) -> tuple[RetrievedCandidate, ...]:
        """Retrieve one deterministic, tenant-filtered dense candidate pool."""

        if vector_kind is DenseVectorKind.TEXT:
            vector_name = self._settings.qdrant_text_dense_vector_name
            expected_size = self._settings.qdrant_text_dense_vector_size
        else:
            vector_name = self._settings.qdrant_image_dense_vector_name
            expected_size = self._settings.qdrant_image_dense_vector_size
        response = self._client.query_points(
            collection_name=self.collection_name,
            query=self._validate_dense(vector, expected_size=expected_size, label="query dense"),
            using=vector_name,
            query_filter=self.build_filter(scope),
            limit=limit or self._settings.retrieval_candidate_pool_size,
            with_payload=True,
            with_vectors=False,
        )
        return self._candidates(
            response.points,
            channel=RetrievalChannel.DENSE,
            scope=scope,
        )

    def sparse_search(
        self,
        vector: SparseVectorValues,
        *,
        scope: RetrievalScope,
        limit: int | None = None,
    ) -> tuple[RetrievedCandidate, ...]:
        """Retrieve one deterministic, tenant-filtered sparse candidate pool."""

        response = self._client.query_points(
            collection_name=self.collection_name,
            query=models.SparseVector(indices=list(vector.indices), values=list(vector.values)),
            using=self._settings.qdrant_sparse_vector_name,
            query_filter=self.build_filter(scope),
            limit=limit or self._settings.retrieval_candidate_pool_size,
            with_payload=True,
            with_vectors=False,
        )
        return self._candidates(
            response.points,
            channel=RetrievalChannel.SPARSE,
            scope=scope,
        )

    @staticmethod
    def build_filter(scope: RetrievalScope) -> models.Filter:
        """Translate the complete scope into mandatory Qdrant payload conditions."""

        conditions: list[models.FieldCondition] = [
            models.FieldCondition(
                key="authorized_user_ids",
                match=models.MatchValue(value=str(scope.user_id)),
            ),
            models.FieldCondition(
                key="workspace_id",
                match=models.MatchValue(value=str(scope.workspace_id)),
            ),
        ]
        if not scope.include_deleted:
            conditions.append(
                models.FieldCondition(key="deleted", match=models.MatchValue(value=False))
            )
        if scope.selected_document_ids:
            conditions.append(
                models.FieldCondition(
                    key="document_id",
                    match=models.MatchAny(
                        any=[str(document_id) for document_id in scope.selected_document_ids]
                    ),
                )
            )
        if scope.selected_version_ids:
            conditions.append(
                models.FieldCondition(
                    key="document_version_id",
                    match=models.MatchAny(
                        any=[str(version_id) for version_id in scope.selected_version_ids]
                    ),
                )
            )
        selected_modalities = {modality.value for modality in scope.modalities}
        if selected_modalities != {modality.value for modality in EvidenceModality}:
            conditions.append(
                models.FieldCondition(
                    key="modality",
                    match=models.MatchAny(any=sorted(selected_modalities)),
                )
            )
        return models.Filter(must=conditions)

    def _validate_existing_collection(self) -> None:
        info = self._client.get_collection(self.collection_name)
        vectors = info.config.params.vectors
        sparse_vectors = info.config.params.sparse_vectors or {}
        if not isinstance(vectors, Mapping):
            raise QdrantSchemaMismatchError("collection must use named dense vectors")
        expected = {
            self._settings.qdrant_text_dense_vector_name: (
                self._settings.qdrant_text_dense_vector_size
            ),
            self._settings.qdrant_image_dense_vector_name: (
                self._settings.qdrant_image_dense_vector_size
            ),
        }
        for vector_name, vector_size in expected.items():
            actual = vectors.get(vector_name)
            if (
                actual is None
                or actual.size != vector_size
                or actual.distance != models.Distance.COSINE
            ):
                raise QdrantSchemaMismatchError(
                    f"collection vector {vector_name!r} does not match size/distance contract"
                )
        if self._settings.qdrant_sparse_vector_name not in sparse_vectors:
            raise QdrantSchemaMismatchError("collection is missing the configured sparse vector")

    @staticmethod
    def _validate_dense(
        vector: Sequence[float],
        *,
        expected_size: int,
        label: str,
    ) -> list[float]:
        values = [float(value) for value in vector]
        if len(values) != expected_size:
            raise InvalidRetrievalVectorError(
                f"{label} vector has size {len(values)}; expected {expected_size}"
            )
        if any(not math.isfinite(value) for value in values):
            raise InvalidRetrievalVectorError(f"{label} vector must contain only finite values")
        if not any(value != 0 for value in values):
            raise InvalidRetrievalVectorError(f"{label} vector must not be all zero")
        return values

    @staticmethod
    def _candidates(
        points: Sequence[models.ScoredPoint],
        *,
        channel: RetrievalChannel,
        scope: RetrievalScope,
    ) -> tuple[RetrievedCandidate, ...]:
        ordered = sorted(points, key=lambda point: (-point.score, str(point.id)))
        candidates: list[RetrievedCandidate] = []
        for rank, point in enumerate(ordered, start=1):
            if point.payload is None:
                raise QdrantStoreError(f"Qdrant point {point.id} omitted its payload")
            point_id = UUID(str(point.id))
            payload = RetrievalPayload.from_qdrant_payload(
                point_id=point_id,
                payload=cast(dict[str, object], point.payload),
            )
            if not _payload_matches_scope(payload, scope):
                raise QdrantStoreError("Qdrant returned evidence outside the authorized scope")
            candidates.append(
                RetrievedCandidate(
                    point_id=point_id,
                    channel=channel,
                    rank=rank,
                    score=point.score,
                    payload=payload,
                )
            )
        return tuple(candidates)


def _payload_matches_scope(payload: RetrievalPayload, scope: RetrievalScope) -> bool:
    """Revalidate provider output so a bad filter or payload fails closed."""

    if (
        payload.workspace_id != scope.workspace_id
        or scope.user_id not in payload.authorized_user_ids
    ):
        return False
    if payload.deleted and not scope.include_deleted:
        return False
    if scope.selected_document_ids and payload.document_id not in scope.selected_document_ids:
        return False
    if scope.selected_version_ids and payload.document_version_id not in scope.selected_version_ids:
        return False
    return payload.modality in scope.modalities


def create_qdrant_client(settings: RetrievalSettings) -> QdrantClient:
    """Create the production client without exposing an optional secret."""

    api_key = settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None
    return QdrantClient(
        url=str(settings.qdrant_url).rstrip("/"),
        api_key=api_key,
        timeout=settings.qdrant_request_timeout_seconds,
    )
