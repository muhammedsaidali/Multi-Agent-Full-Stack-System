"""Lazy worker runtime construction without import-time service connections."""

from functools import lru_cache

from packages.config import load_persistence_settings
from packages.ingestion.pipeline import IngestionPipeline
from packages.storage import create_database_engine, create_session_factory


@lru_cache(maxsize=1)
def get_ingestion_pipeline() -> IngestionPipeline:
    """Build one process-local runner; engine connections remain lazy."""

    engine = create_database_engine(load_persistence_settings())
    return IngestionPipeline(create_session_factory(engine))
