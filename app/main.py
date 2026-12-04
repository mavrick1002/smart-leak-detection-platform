"""FastAPI app (owner: Person B).

Mounts Person A's intelligence router (queue, status, DMA detail, scenarios, ingest, /ready) and
Person B's ops (health, version, metrics, faults) and case/audit routers. At startup it creates all
tables, loads the Data_Pack baseline once and warms the queue cache (Person A's ensure_loaded()).
"""
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator

from app.core.logging_setup import setup_logging

setup_logging(os.getenv("LOG_LEVEL", "INFO"))

from app.api import admin, cases, health, intel  # noqa: E402
from app.api.health import APP_VERSION  # noqa: E402
from app.bootstrap import ensure_loaded  # noqa: E402


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_loaded()
    yield


app = FastAPI(title="NRW Leak Prioritization Command Platform", version=APP_VERSION, lifespan=lifespan)

for r in (health.router, admin.router, cases.router, intel.router):
    app.include_router(r)

Instrumentator().instrument(app).expose(app)  # -> /metrics (HTTP metrics + every nrw_* metric)
