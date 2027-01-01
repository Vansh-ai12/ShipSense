import logging
import os
import re
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from kafka import KafkaAdminClient
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

import db.models  # noqa: F401
from app.api.agent_decisions import router as agent_decisions_router
from app.api.agents import router as agent_router
from app.api.auth import router as auth_router
from app.api.delivery import router as delivery_router
from app.api.operations import router as operations_router
from app.api.pickup import router as pickup_router
from app.api.ship import router as ship_router
from app.api.shipment import admin_router, shipment_router
from app.api.studio import router as studio_router
from services.observability import configure_logging, request_id_var, shipment_id_var

configure_logging()
logger = logging.getLogger(__name__)
app = FastAPI()
dashboard_dir = Path(__file__).resolve().parents[1] / "dashboard"
app.mount("/dashboard/assets", StaticFiles(directory=dashboard_dir), name="dashboard-assets")
origins = [value.strip() for value in os.getenv("ALLOWED_ORIGINS", "").split(",") if value.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID"])


@app.middleware("http")
async def request_context(request: Request, call_next):
    supplied_id = request.headers.get("X-Request-ID", "")
    request_id = supplied_id if re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", supplied_id) else str(uuid.uuid4())
    token = request_id_var.set(request_id)
    shipment_match = re.search(r"/shipments/([0-9a-fA-F-]{36})(?:/|$)", request.url.path)
    shipment_token = shipment_id_var.set(shipment_match.group(1) if shipment_match else None)
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/dashboard"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
            )
        else:
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if request.url.path.startswith("/admin"):
            response.headers["Cache-Control"] = "no-store"
        return response
    finally:
        shipment_id_var.reset(shipment_token)
        request_id_var.reset(token)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return JSONResponse(status_code=exc.status_code,
                        content={"code": f"HTTP_{exc.status_code}", "message": message,
                                 "request_id": request_id_var.get()}, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422,
                        content={"code": "VALIDATION_ERROR", "message": "Request validation failed",
                                 "request_id": request_id_var.get()})


@app.exception_handler(Exception)
async def internal_error(request: Request, exc: Exception):
    logger.error("Unhandled request error (%s)", type(exc).__name__)
    return JSONResponse(status_code=500,
                        content={"code": "INTERNAL_ERROR", "message": "Internal server error",
                                 "request_id": request_id_var.get()})


app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(ship_router, prefix="/ships", tags=["ships"])
app.include_router(agent_router, tags=["agents"])
app.include_router(pickup_router, tags=["pickup"])
app.include_router(delivery_router, tags=["delivery"])
app.include_router(shipment_router, tags=["shipments"])
app.include_router(admin_router, prefix="/admin", tags=["admin"])
app.include_router(agent_decisions_router, prefix="/admin", tags=["agent investigations"])
app.include_router(operations_router, prefix="/admin", tags=["operations"])
app.include_router(studio_router, prefix="/admin/studio", tags=["simulation studio"])


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/dashboard")


@app.get("/dashboard", include_in_schema=False)
def dashboard():
    return FileResponse(dashboard_dir / "index.html")


@app.get("/healthz")
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    from db.engine import engine
    from services.redis_client import redis_client
    checks = {}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["postgres"] = True
    except Exception:
        checks["postgres"] = False
    try:
        redis_client.ping()
        checks["redis"] = True
    except Exception:
        checks["redis"] = False
    try:
        kafka = KafkaAdminClient(bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP", "localhost:9094"),
                                 request_timeout_ms=3000, bootstrap_timeout_ms=3000)
        kafka.close()
        checks["kafka"] = True
    except Exception:
        checks["kafka"] = False
    ready_now = all(checks.values())
    return JSONResponse(status_code=200 if ready_now else 503,
                        content={"status": "ready" if ready_now else "not_ready", "checks": checks})


@app.get("/metrics")
def metrics():
    from sqlmodel import Session, select

    from db.engine import engine
    from db.models import DeliveryStatus, Shipment
    from services.metrics import SHIPMENTS_BY_STATUS
    with Session(engine) as session:
        for status in DeliveryStatus:
            count = len(session.exec(select(Shipment.id).where(Shipment.status == status)).all())
            SHIPMENTS_BY_STATUS.labels(status=status.value).set(count)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
