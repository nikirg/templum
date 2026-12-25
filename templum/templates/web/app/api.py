from fastapi import FastAPI
from templum.batteries.services.health.router import health_router

from app.config import Config
from app.setup import AppSetup

config = Config()
setup = AppSetup(config)

api = FastAPI(title=config.APP_NAME, lifespan=setup.lifespan)
api.include_router(health_router)
