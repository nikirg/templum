import re

from pydantic import BaseModel


def stored_name(model: type[BaseModel]) -> str:
    """The name a model is stored under: its table, its queue, the prefix of
    its keys. It is the pydantic title of the model, by default the name of
    the class, in the plural: ``UserToken`` → ``user_tokens``."""
    return name_from_title(model.model_config.get("title") or model.__name__)


def name_from_title(title: str) -> str:
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", title)
    name = re.sub(r"\W+", "_", words).lower()
    if re.search(r"[^aeiou]y$", name):
        return f"{name[:-1]}ies"
    if name.endswith("sis"):
        return f"{name[:-2]}es"  # Analysis: analyses.
    if re.search(r"[^siu]s$", name):
        return name  # Plural already: CountWords.
    if re.search(r"(s|x|z|ch|sh)$", name):
        return f"{name}es"
    return f"{name}s"
