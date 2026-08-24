"""Lazy worker runtime construction without import-time service connections."""

from functools import lru_cache

from sqlalchemy.orm import Session

from packages.config import (
    load_document_processing_settings,
    load_multimodal_processing_settings,
    load_object_storage_settings,
    load_persistence_settings,
    load_retrieval_settings,
    load_settings,
)
from packages.ingestion import (
    DocumentArtifactService,
    DocumentProcessingStageHandlers,
    GatewayTextEmbedder,
    MultimodalImageProcessor,
    MultimodalProcessingStageHandlers,
    ParentChildDocumentChunker,
    PdfDocumentParser,
    PdfiumPageRenderer,
    PdfPageImageExtractor,
    PdfPlumberTableExtractor,
    PerceptualImageEmbedder,
    RetrievalIndexingStageHandlers,
    SelectiveOcrDocumentParser,
    TesseractOcrEngine,
    VisualAssetService,
)
from packages.ingestion.pipeline import IngestionPipeline
from packages.models import create_model_gateway
from packages.retrieval import HashedTermFrequencyEncoder
from packages.storage import (
    QdrantVectorStore,
    create_database_engine,
    create_minio_storage,
    create_qdrant_client,
    create_session_factory,
)


@lru_cache(maxsize=1)
def get_ingestion_pipeline() -> IngestionPipeline:
    """Build one process-local runner; engine connections remain lazy."""

    engine = create_database_engine(load_persistence_settings())
    session_factory = create_session_factory(engine)
    storage = create_minio_storage(load_object_storage_settings())
    settings = load_document_processing_settings()
    renderer = PdfiumPageRenderer()
    parser = SelectiveOcrDocumentParser(
        PdfDocumentParser(
            parser_version=settings.document_parser_version,
            ocr_min_text_characters=settings.document_ocr_min_text_characters,
        ),
        renderer,
        TesseractOcrEngine(timeout_seconds=settings.document_ocr_timeout_seconds),
        languages=settings.document_ocr_languages,
        render_dpi=settings.document_pdf_render_dpi,
    )
    artifact_service = DocumentArtifactService(
        storage,
        page_image_extractor=PdfPageImageExtractor(
            renderer=renderer,
            extractor_version="pdfium-page-image-v1",
        ),
        table_extractor=PdfPlumberTableExtractor(extractor_version="pdfplumber-v1"),
        render_dpi=settings.document_pdf_render_dpi,
    )
    chunker = ParentChildDocumentChunker(
        chunker_version=settings.document_chunker_version,
        parent_max_characters=settings.document_parent_chunk_max_characters,
        child_max_characters=settings.document_child_chunk_max_characters,
        child_overlap_characters=settings.document_child_chunk_overlap_characters,
    )
    document_handlers = DocumentProcessingStageHandlers(
        session_factory,
        storage,
        parser=parser,
        artifact_service=artifact_service,
        chunker=chunker,
    )
    handlers = dict(document_handlers.as_mapping())
    multimodal_settings = load_multimodal_processing_settings()
    retrieval_settings = load_retrieval_settings()
    model_settings = None
    gateway = None
    if (
        multimodal_settings.multimodal_processing_enabled
        or retrieval_settings.retrieval_indexing_enabled
    ):
        model_settings = load_settings()
        gateway = create_model_gateway(settings=model_settings)
    if multimodal_settings.multimodal_processing_enabled:
        assert model_settings is not None
        assert gateway is not None
        visual_processor = MultimodalImageProcessor(
            gateway,
            TesseractOcrEngine(timeout_seconds=multimodal_settings.multimodal_ocr_timeout_seconds),
            multimodal_settings,
        )
        image_embedder = PerceptualImageEmbedder()
        text_embedder = GatewayTextEmbedder(
            gateway,
            model_version=model_settings.ollama_embedding_model,
        )

        def create_visual_service(session: Session) -> VisualAssetService:
            return VisualAssetService(
                session,
                storage,
                visual_processor,
                image_embedder=image_embedder,
                text_embedder=text_embedder,
                vision_model_version=model_settings.ollama_vision_model,
                ocr_model_version="tesseract-v1",
            )

        multimodal_handlers = MultimodalProcessingStageHandlers(
            session_factory,
            create_visual_service,
        )
        handlers.update(multimodal_handlers.as_mapping())
    if retrieval_settings.retrieval_indexing_enabled:
        assert model_settings is not None
        assert gateway is not None
        retrieval_store = QdrantVectorStore(
            create_qdrant_client(retrieval_settings),
            retrieval_settings,
        )
        retrieval_handlers = RetrievalIndexingStageHandlers(
            session_factory,
            retrieval_store,
            dense_encoder=GatewayTextEmbedder(
                gateway,
                model_version=model_settings.ollama_embedding_model,
            ),
            sparse_encoder=HashedTermFrequencyEncoder(
                bucket_count=retrieval_settings.retrieval_sparse_hash_buckets
            ),
        )
        handlers.update(retrieval_handlers.as_mapping())
    return IngestionPipeline(session_factory, handlers)
