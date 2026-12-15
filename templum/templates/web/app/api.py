"""The api of the product: its FastAPI options and middleware. The routers
are listed in ``app/routers.py``."""

from templum.runtime.http import TemplumAPI

from app.config import Config
from app.routers import ROUTERS

config = Config()

api = TemplumAPI(
    config.build_setup,
    ROUTERS,
    replica_concurrency=config.APP_REPLICA_CONCURRENCY,
    fastapi_options={"title": config.APP_NAME},
)
