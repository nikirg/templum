from dataclasses import dataclass

from pydantic import BaseModel


@dataclass(frozen=True, slots=True)
class VectorMatch[T: BaseModel]:
    item: T
    score: float  # the greater, the closer
