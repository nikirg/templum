from templum.batteries.health.router import health_router
from templum.runtime.http import TemplumAPI

from app.config import Config
from app.setup import AppSetup

config = Config()

api = TemplumAPI(
    lambda: AppSetup(config),
    routers=[health_router],
    fastapi_options={"title": config.APP_NAME},
)
