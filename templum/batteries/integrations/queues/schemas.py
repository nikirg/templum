from uuid import UUID

from pydantic import BaseModel


class Message[T: BaseModel](BaseModel):
    id: UUID
    body: T
