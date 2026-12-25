from fastapi import APIRouter, FastAPI

from templum import DependencySetup


def api_with(setup: DependencySetup, *routers: APIRouter) -> FastAPI:
    api = FastAPI(lifespan=setup.lifespan)
    for router in routers:
        api.include_router(router)
    return api
