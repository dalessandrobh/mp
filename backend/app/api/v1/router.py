from fastapi import APIRouter

from app.api.v1.routes import (
    ab_tests,
    amazon,
    auth,
    health,
    hub,
    kpi,
    links,
    paid_tests,
    parameters,
    pins,
    portfolio,
    products,
    publishing,
    triggers,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(triggers.router)
api_router.include_router(portfolio.router)
api_router.include_router(products.router)
api_router.include_router(publishing.router)
api_router.include_router(parameters.router)
api_router.include_router(links.router)
api_router.include_router(pins.router)
api_router.include_router(amazon.router)
api_router.include_router(paid_tests.router)
api_router.include_router(kpi.router)
api_router.include_router(hub.router)
api_router.include_router(ab_tests.router)
