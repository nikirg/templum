from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from templum.runtime.http import UvicornConfig

if TYPE_CHECKING:
    from templum.runtime.http import DependencySetup


class Setup(StrEnum):
    LOCAL = "local"


class Config(BaseSettings):
    APP_NAME: str = "{{project_name}}"
    APP_AUTH_TOKEN: SecretStr | None = None
    APP_SETUP: Setup = Setup.LOCAL
    APP_REPLICA_CONCURRENCY: int = 10
    UVICORN: UvicornConfig = UvicornConfig()

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        # An env variable of a nested model, like UVICORN__HOST, changes that
        # field and keeps the defaults given here to the others.
        nested_model_default_partial_update=True,
    )

    def build_setup(self) -> "DependencySetup":
        match self.APP_SETUP:
            case Setup.LOCAL:
                from app.setups.local import LocalSetup

                return LocalSetup(self)
