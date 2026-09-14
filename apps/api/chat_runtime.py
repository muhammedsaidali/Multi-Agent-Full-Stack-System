"""Production graph execution and cooperative chat cancellation boundaries."""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from threading import Event, Lock
from typing import Protocol
from uuid import UUID

from packages.agent_graph import (
    AgentGraphDependencies,
    AgentGraphRequest,
    AgentGraphResult,
    BoundedAgentGraph,
    EvidenceSource,
    ResearchEvidence,
    postgres_checkpointer,
)
from packages.agent_graph.agents import (
    HybridRetrievalResearchAgent,
    PersistentConversationLoader,
    StructuredQueryRewriter,
    StructuredSupervisorAgent,
    StructuredSynthesisAgent,
    StructuredVerificationAgent,
)
from packages.config import (
    load_agent_graph_settings,
    load_conversation_memory_settings,
    load_persistence_settings,
    load_retrieval_settings,
    load_settings,
)
from packages.memory import ConversationMemoryService
from packages.memory.rewriting import QueryRewriteService
from packages.memory.summarization import ConversationSummarizer
from packages.models import ModelGateway, create_model_gateway
from packages.retrieval import (
    GatewayPairwiseScorer,
    HashedTermFrequencyEncoder,
    HybridRetrievalResult,
    HybridRetrievalService,
    RetrievalScope,
)
from packages.storage import (
    QdrantVectorStore,
    SessionFactory,
    create_qdrant_client,
    session_scope,
)
from packages.storage.repositories import ConversationMemoryRepository, RetrievalEventRepository


class AgentGraphExecutor(Protocol):
    """Execute one fully authorized graph request outside the HTTP event loop."""

    def execute(self, request: AgentGraphRequest) -> AgentGraphResult: ...


class _GatewayDenseEncoder:
    def __init__(self, gateway: ModelGateway, *, model_version: str) -> None:
        self._gateway = gateway
        self._model_version = model_version

    @property
    def model_version(self) -> str:
        return self._model_version

    def embed(self, text: str) -> Sequence[float]:
        return self._gateway.generate_embedding(text)


class _DisabledWebResearch:
    """Return no external evidence until a deployment configures an approved provider."""

    def research(self, queries: tuple[str, ...]) -> tuple[ResearchEvidence, ...]:
        del queries
        return ()


class _RecordingRetrievalService:
    """Attach each measured retrieval attempt to the active graph run."""

    def __init__(
        self,
        service: HybridRetrievalService,
        repository: RetrievalEventRepository,
        *,
        run_id: UUID,
    ) -> None:
        self._service = service
        self._repository = repository
        self._run_id = run_id

    def retrieve(self, query: str, scope: RetrievalScope) -> HybridRetrievalResult:
        result = self._service.retrieve(query, scope)
        self._repository.record(
            query=query,
            scope=scope,
            result=result,
            settings=load_retrieval_settings(),
            agent_run_id=self._run_id,
        )
        return result


class ProductionAgentGraphExecutor:
    """Assemble existing Phase 08-11 services for one isolated graph execution."""

    def __init__(self, session_factory: SessionFactory, gateway: ModelGateway) -> None:
        self._session_factory = session_factory
        self._gateway = gateway

    def execute(self, request: AgentGraphRequest) -> AgentGraphResult:
        settings = load_settings()
        generation_gateway = (
            self._gateway
            if request.model_provider == "ollama"
            else create_model_gateway(settings=settings, provider_name=request.model_provider)
        )
        generation_model = (
            settings.ollama_text_model
            if request.model_provider == "ollama"
            else settings.groq_text_model
        )
        retrieval_settings = load_retrieval_settings()
        graph_settings = load_agent_graph_settings()
        client = create_qdrant_client(retrieval_settings)
        try:
            store = QdrantVectorStore(client, retrieval_settings)
            retrieval = HybridRetrievalService(
                settings=retrieval_settings,
                store=store,
                dense_encoder=_GatewayDenseEncoder(
                    self._gateway,
                    model_version=settings.ollama_embedding_model,
                ),
                sparse_encoder=HashedTermFrequencyEncoder(
                    bucket_count=retrieval_settings.retrieval_sparse_hash_buckets
                ),
                scorer=GatewayPairwiseScorer(
                    generation_gateway,
                    model_version=generation_model,
                ),
                tracer=generation_gateway.tracer,
            )
            with session_scope(self._session_factory) as session:
                recording_retrieval = _RecordingRetrievalService(
                    retrieval,
                    RetrievalEventRepository(session),
                    run_id=request.run_id,
                )
                memory = ConversationMemoryService(
                    ConversationMemoryRepository(session),
                    QueryRewriteService(generation_gateway),
                    ConversationSummarizer(generation_gateway),
                    settings=load_conversation_memory_settings(),
                    model_name=generation_model,
                )
                dependencies = AgentGraphDependencies(
                    supervisor=StructuredSupervisorAgent(generation_gateway),
                    document_research=HybridRetrievalResearchAgent(
                        recording_retrieval,
                        source=EvidenceSource.DOCUMENT,
                    ),
                    multimodal_research=HybridRetrievalResearchAgent(
                        recording_retrieval,
                        source=EvidenceSource.VISUAL,
                    ),
                    web_research=_DisabledWebResearch(),
                    synthesis=StructuredSynthesisAgent(generation_gateway),
                    verification=StructuredVerificationAgent(generation_gateway),
                    query_rewriter=StructuredQueryRewriter(generation_gateway),
                    conversation_loader=PersistentConversationLoader(memory),
                    tracer=generation_gateway.tracer,
                )
                with postgres_checkpointer(
                    load_persistence_settings().database_url
                ) as checkpointer:
                    result = BoundedAgentGraph(
                        dependencies,
                        settings=graph_settings,
                        checkpointer=checkpointer,
                    ).invoke(request)
                if result is None:
                    raise RuntimeError("agent graph paused unexpectedly")
                return result
        finally:
            client.close()


class ChatStopRegistry:
    """Process-local wake-up signals backed by authoritative database state."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._events: dict[UUID, Event] = {}

    def register(self, source_message_id: UUID) -> None:
        with self._lock:
            self._events[source_message_id] = Event()

    def request_stop(self, source_message_id: UUID) -> None:
        with self._lock:
            event = self._events.get(source_message_id)
            if event is not None:
                event.set()

    def is_stopped(self, source_message_id: UUID) -> bool:
        with self._lock:
            event = self._events.get(source_message_id)
            return event.is_set() if event is not None else False

    def discard(self, source_message_id: UUID) -> None:
        with self._lock:
            self._events.pop(source_message_id, None)


@lru_cache(maxsize=1)
def get_chat_stop_registry() -> ChatStopRegistry:
    return ChatStopRegistry()


__all__ = [
    "AgentGraphExecutor",
    "ChatStopRegistry",
    "ProductionAgentGraphExecutor",
    "get_chat_stop_registry",
]
