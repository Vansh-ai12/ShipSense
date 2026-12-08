import os
import uuid

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from sqlmodel import Session, SQLModel

os.environ.setdefault("DATABASE_URL", os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://shipsense:shipsense@localhost:5432/shipsense_test",
))
os.environ.setdefault("REDIS_URL", os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15"))
os.environ.setdefault("JWT_SECRET", "pytest-only-jwt-secret")
os.environ.setdefault("CODE_SECRET", "pytest-only-otp-secret")

import db.models  # noqa: F401
from app.main import app
from db.engine import engine
from db.models import (
    AgentAvailability,
    AgentStatus,
    Client,
    DeliveryAgent,
    Role,
    User,
    utc_now,
)
from services.auth import create_access_token, hash_password
from services.generator import hash_api_key


@pytest.fixture(scope="session")
def services_available():
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        redis = Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=1)
        redis.ping()
    except Exception as exc:
        pytest.skip(f"integration services unavailable: {type(exc).__name__}")
    yield


@pytest.fixture
def clean_services(services_available):
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        for table in reversed(SQLModel.metadata.sorted_tables):
            session.execute(table.delete())
        session.commit()
    redis = Redis.from_url(os.environ["REDIS_URL"])
    redis.flushdb()
    yield
    with Session(engine) as session:
        for table in reversed(SQLModel.metadata.sorted_tables):
            session.execute(table.delete())
        session.commit()
    redis.flushdb()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def seed():
    def create(agent_count: int = 1):
        with Session(engine) as session:
            api_key = "test-api-key"
            client_row = Client(client_name=f"test-{uuid.uuid4()}", api_key_hash=hash_api_key(api_key),
                                api_key_prefix="ss_test")
            admin = User(name="Test Admin", email=f"{uuid.uuid4()}@example.test",
                         password=hash_password("test-admin-password"), role=Role.ADMIN)
            session.add(client_row)
            session.add(admin)
            agents = []
            for number in range(agent_count):
                agent = DeliveryAgent(name=f"Agent {number}", phone=f"+14155550{number:03d}",
                                      password_hash=hash_password("agent-test-password"))
                session.add(agent)
                session.flush()
                availability = AgentAvailability(agent_id=agent.id, status=AgentStatus.AVAILABLE,
                    last_seen_at=utc_now(),
                    latitude=37.7749, longitude=-122.4194)
                session.add(availability)
                agents.append(agent)
            session.commit()
            agent_ids = [agent.id for agent in agents]
            from services.redis_client import redis_client
            for agent in agents:
                redis_client.geoadd("agents:available", (-122.4194, 37.7749, str(agent.id)))
            return client_row.id, admin.id, agent_ids
    return create


@pytest.fixture
def auth_headers(seed, clean_services):
    def create(agent_count: int = 1):
        client_id, admin_id, agents = seed(agent_count)
        return {
            "client_id": client_id,
            "api_key": "test-api-key",
            "admin": {"Authorization": f"Bearer {create_access_token(str(admin_id), Role.ADMIN.value)}"},
            "agents": [{"Authorization": f"Bearer {create_access_token(str(agent_id), Role.DELIVERY_AGENT.value)}"}
                       for agent_id in agents],
            "agent_ids": agents,
        }
    return create
