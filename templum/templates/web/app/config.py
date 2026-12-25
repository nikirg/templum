from pydantic_settings import BaseSettings, SettingsConfigDict
from templum.runtime.http import UvicornConfig


class Config(BaseSettings):
    APP_NAME: str = "{{project_name}}"
    UVICORN: UvicornConfig = UvicornConfig()

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        # An env variable of a nested model, like UVICORN__HOST, changes that
        # field and keeps the defaults given here to the others.
        nested_model_default_partial_update=True,
    )
