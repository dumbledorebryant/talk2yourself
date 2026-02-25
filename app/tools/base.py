from abc import ABC, abstractmethod


class BaseTool(ABC):
    """
    MCP-style tool abstraction for the Tool Access Layer.

    Each tool wraps a single external system (database, vector store, S3,
    Stripe) and exposes a clean async interface to the Skill Layer above it.

    Design rules:
    - Tools contain ZERO business logic.
    - Tools are I/O adapters only: translate Python calls into external system
      operations and return Python objects.
    - Skills depend on tool interfaces, not concrete implementations,
      making it straightforward to swap backends (e.g., S3 → GCS) without
      touching business logic.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier for this tool (used in logging and DI)."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Human-readable description of the external system this tool wraps."""
        ...
