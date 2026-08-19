"""Lazy worker runtime construction without import-time service connections."""

from functools import lru_cache

from packages.config import (
    load_document_processing_settings,
    load_object_storage_settings,
    load_persistence_settings,
)
from packages.ingestion import (
    DocumentArtifactService,
    DocumentProcessingStageHandlers,
    ParentChildDocumentChunker,
    PdfDocumentParser,
    PdfiumPageRenderer,
    PdfPageImageExtractor,
    PdfPlumberTableExtractor,
    SelectiveOcrDocumentParser,
    TesseractOcrEngine,
)
from packages.ingestion.pipeline import IngestionPipeline
from packages.storage import (
    create_database_engine,
    create_minio_storage,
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
    handlers = DocumentProcessingStageHandlers(
        session_factory,
        storage,
        parser=parser,
        artifact_service=artifact_service,
        chunker=chunker,
    )
    return IngestionPipeline(session_factory, handlers.as_mapping())
