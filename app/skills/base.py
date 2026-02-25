from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from pydantic import BaseModel

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)


class BaseSkill(ABC, Generic[InputT, OutputT]):
    """
    A Skill encapsulates a single, well-defined business capability.

    Skills are the heart of the business logic layer. They:
    - Accept a strongly-typed Pydantic input model.
    - Use Tools (database, vector store, storage, payment) for I/O.
    - Return a strongly-typed Pydantic output model.
    - Are stateless between calls — all state lives in the DB.

    The clear input/output contract makes skills independently testable:
    mock the tools, pass an input, assert the output.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier used by SkillRouter to reference this skill."""
        ...

    @abstractmethod
    async def execute(self, input: InputT) -> OutputT:
        """Execute the skill. Must be async."""
        ...
