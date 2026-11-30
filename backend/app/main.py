from fastapi import FastAPI
from contextlib import asynccontextmanager
from app.api.auth import router as auth_router
from app.api.agents import router as agent_router
from app.api.ship import router as ship_router
from app.api.pickup import router as pickup_router
from app.api.delivery import router as delivery_router
import db.models

from db.engine import create_db_and_tables

@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield

app = FastAPI(lifespan=lifespan)

app.include_router(auth_router, prefix="/auth", tags=["auth"])

app.include_router(ship_router, prefix="/ships", tags=["ships"])

app.include_router(agent_router, tags=["agents"])

app.include_router(pickup_router, tags=["pickup"])

app.include_router(delivery_router, tags=["delivery"])

@app.get("/healthz")
def healthz():
    return {"status": "ok"}