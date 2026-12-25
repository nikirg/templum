from typing import get_args, get_origin

from pydantic import BaseModel


def generic_model(cls: type, base: type) -> type[BaseModel]:
    """The model a subclass names in the brackets of ``base``, or of a generic
    class that inherits it: ``Document`` of
    ``class DocumentRepository(PostgresRepository[Document])``."""
    for ancestor in cls.__mro__:
        for generic in ancestor.__dict__.get("__orig_bases__", ()):
            origin = get_origin(generic)
            if isinstance(origin, type) and issubclass(origin, base):
                model = get_args(generic)[0]
                if isinstance(model, type) and issubclass(model, BaseModel):
                    return model
    raise TypeError(f"{cls.__name__} must name its model: {base.__name__}[Model]")
