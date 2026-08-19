"""Stable application-facing failures raised by persistence operations."""


class PersistenceError(RuntimeError):
    """Base class for controlled repository failures."""


class EntityNotFoundError(PersistenceError):
    """Raised when a requested durable entity does not exist."""

    def __init__(self, entity: str) -> None:
        super().__init__(f"{entity} was not found")


class DuplicateEntityError(PersistenceError):
    """Raised when a unique durable entity already exists."""

    def __init__(self, entity: str) -> None:
        super().__init__(f"{entity} already exists")


class WorkspaceAccessError(PersistenceError):
    """Raised when a user is not a member of the requested workspace."""

    def __init__(self) -> None:
        super().__init__("user is not a member of this workspace")


class IngestionSourceNotReadyError(PersistenceError):
    """Raised when a document version cannot enter the ingestion queue."""
