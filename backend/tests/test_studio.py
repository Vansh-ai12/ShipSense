from datetime import timedelta
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlmodel import Session

from AI_agent import studio as studio_module
from AI_agent.studio import studio_graph
from app.main import app
from db.engine import engine
from db.models import (
    Client,
    DeliveryStatus,
    Notification,
    OutboxEvent,
    ProcessedEvent,
    Shipment,
    utc_now,
)
from services import worker_heartbeat
from services.generator import hash_api_key
from services.simulation import SIM_CLIENT_NAME, simulation_client_key
from workers import simulator

PAYLOAD = {
    "external_order_id": "studio-test",
    "pickup_address": {"address": "Pickup", "lat": 37.7749, "lng": -122.4194},
    "delivery_address": {"address": "Dropoff", "lat": 37.7849, "lng": -122.4094},
    "order_price": 10, "order_quantity": 1,
}


def snapshot():
    return {
        "agents": [{"status": "AVAILABLE", "shipment_id": None, "location_source": "ping",
                    "in_redis_geo": True}],
        "shipments": [{"id": "12345678-0000-0000-0000-000000000000", "status": "on_hold",
                       "hold_reason": "NO_AGENT_IN_RANGE"}],
        "investigations": [{"status": "awaiting_approval", "shipment_id": "12345678-0000",
                            "reason": "Nearby agent available."}],
        "redis_online": True,
    }


def test_studio_graph_routes_and_returns_real_trace(monkeypatch):
    monkeypatch.setenv("STUDIO_CHAT_LLM_ENABLED", "false")
    result = studio_graph.invoke({"question": "Where are the agents?", "snapshot": snapshot()})
    assert [step["agent"] for step in result["trace"]] == ["coordinator", "fleet", "reply"]
    assert "fleet has 1 agent," in result["answer"]
    assert result["mode"] == "local"


def test_studio_graph_combines_specialists_and_followup(monkeypatch):
    monkeypatch.setenv("STUDIO_CHAT_LLM_ENABLED", "false")
    result = studio_graph.invoke({"question": "Summarize fleet and shipment exceptions",
                                  "previous_question": "Why are shipments on hold?",
                                  "snapshot": snapshot()})
    assert {step["agent"] for step in result["trace"]} == {
        "coordinator", "fleet", "shipments", "exceptions", "reply"}
    assert "awaiting approval" in result["answer"]
    assert "NO_AGENT_IN_RANGE" in result["answer"] or "1 on hold" in result["answer"]


def test_studio_requires_admin():
    client = TestClient(app)
    assert client.get("/admin/studio/snapshot").status_code == 401
    assert client.post("/admin/studio/chat", json={"question": "Status"}).status_code == 401
    assert client.post("/admin/studio/chat-stream", json={"question": "Status"}).status_code == 401


def test_studio_is_scoped_and_streams_completed_nodes(auth_headers, client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SIMULATION_ENABLED", "true")
    monkeypatch.setenv("SIMULATION_SECRET", "test-simulation-secret-123456789")
    monkeypatch.setenv("STUDIO_CHAT_LLM_ENABLED", "false")
    auth = auth_headers()
    with Session(engine) as session:
        session.add(Client(client_name=SIM_CLIENT_NAME,
            api_key_hash=hash_api_key(simulation_client_key()), api_key_prefix="ss_sim"))
        session.commit()
    unrelated = client.post("/ships/register_event", headers={"X-API-Key": auth["api_key"]},
                            json=PAYLOAD)
    simulated = client.post("/ships/register_event", headers={"X-API-Key": simulation_client_key()},
                            json=PAYLOAD)
    assert unrelated.status_code == simulated.status_code == 201
    sid = simulated.json()["shipment_id"]
    with Session(engine) as session:
        from sqlmodel import select
        event = session.exec(select(OutboxEvent).where(OutboxEvent.key == sid)).one()
        session.add(ProcessedEvent(event_id=event.id, consumer="notifier"))
        session.add(Notification(event_id=event.id, channel="client_webhook", status="sent"))
        session.commit()
    response = client.get("/admin/studio/snapshot", headers=auth["admin"])
    assert response.status_code == 200
    assert response.json()["agents"] == []  # The unrelated agent from the fixture is excluded.
    assert sum(response.json()["counts"].values()) == 1
    assert response.json()["shipments"][0]["id"] == str(UUID(sid))
    assert response.json()["pipeline"]["outbox_total"] == 1
    assert response.json()["pipeline"]["consumers"] == {"notifier": 1}
    assert response.json()["pipeline"]["notifications"] == {"sent": 1}
    assert response.json()["pipeline"]["published"] == 0
    response = client.post("/admin/studio/chat-stream", headers=auth["admin"],
                           json={"question": "Summarize the simulation"})
    assert response.status_code == 200
    import json
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events[-1]["type"] == "complete"
    assert events[-1]["mode"] == "local"
    assert [e["step"]["agent"] for e in events if e["type"] == "step"] == [
        "coordinator", "fleet", "shipments", "exceptions", "reply"]
    monkeypatch.setenv("APP_ENV", "production")
    assert client.get("/admin/studio/snapshot", headers=auth["admin"]).status_code == 403
    assert client.get("/admin/studio/snapshot", headers=auth["agents"][0]).status_code in (403, 404)


def test_worker_status_reports_redis_values(monkeypatch):
    class FakeRedis:
        def mget(self, keys):
            return ["2026-01-01T00:00:00Z", *([None] * (len(keys) - 1))]

    monkeypatch.setattr(worker_heartbeat, "redis_client", FakeRedis())
    result = worker_heartbeat.worker_status()
    assert result[0]["online"] is True
    assert result[1]["online"] is False


def test_chat_falls_back_when_optional_model_is_unavailable(monkeypatch):
    def unavailable():
        raise TimeoutError("Model unavailable")

    monkeypatch.setattr(studio_module, "chat_model", unavailable)
    result = studio_graph.invoke({"question": "Fleet status", "snapshot": snapshot()})
    assert result["mode"] == "local"
    assert result["trace"][-1]["agent"] == "reply"
    assert "fleet has 1 agent" in result["answer"]


def test_simulator_retries_when_temporary_otp_is_lost(monkeypatch):
    calls = []
    sid = "12345678-0000-0000-0000-000000000000"

    def fake_request(_client, _agent, method, path, **kwargs):
        calls.append((method, path, kwargs))
        if method == "GET":
            return {"work": {"simulation": True, "shipment_id": sid,
                            "status": "out_for_delivery", "assignment_status": "accepted",
                            "delivery_attempts": 1,
                            "delivery": {"lat": 37.78, "lng": -122.41}}}
        return {}

    class EmptyRedis:
        def get(self, _key):
            return None

    monkeypatch.setattr(simulator, "request", fake_request)
    monkeypatch.setattr(simulator, "redis", EmptyRedis())
    agent = simulator.SimAgent(0, "unused", "unused", 37.77, -122.42)
    simulator.tick_agent(None, agent, "normal")
    assert calls[-1][1] == "/agents/ping"  # Notification delivery gets time to complete.
    agent.otp_wait_since = simulator.time.monotonic() - 31
    simulator.tick_agent(None, agent, "normal")
    assert calls[-1] == ("POST", f"/shipments/{sid}/delivery-failed",
                         {"json": {"reason": "other"}})


def test_obsolete_simulation_notification_cannot_replace_current_code(auth_headers, client,
                                                                    monkeypatch):
    from services import notifications, simulation
    from services.generator import hash_code
    from services.redis_client import redis_client

    auth = auth_headers()
    response = client.post("/ships/register_event", headers={"X-API-Key": auth["api_key"]},
                           json=PAYLOAD)
    sid = response.json()["shipment_id"]
    monkeypatch.setattr(simulation, "is_simulation_shipment", lambda *_args: True)
    with Session(engine) as session:
        shipment = session.get(Shipment, UUID(sid))
        shipment.status = DeliveryStatus.OUT_FOR_DELIVERY
        shipment.delivery_code_hash = hash_code("112233", sid)
        shipment.delivery_code_expires_at = utc_now() + timedelta(minutes=5)
        obsolete = Notification(event_id=uuid4(), channel="sms", payload={
            "shipment_id": sid, "encrypted_code": notifications.encrypt_otp("445566")})
        current = Notification(event_id=uuid4(), channel="sms", payload={
            "shipment_id": sid, "encrypted_code": notifications.encrypt_otp("112233")})
        session.add_all([obsolete, current])
        session.commit()
        obsolete_id, current_id = obsolete.id, current.id
    assert notifications.drain_notifications() == 1
    assert redis_client.get(simulation.otp_key(sid)) == "112233"
    with Session(engine) as session:
        assert session.get(Notification, obsolete_id).status == "superseded"
        assert session.get(Notification, current_id).status == "sent"
