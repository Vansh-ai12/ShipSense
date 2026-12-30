import concurrent.futures
from datetime import timedelta
from uuid import uuid4

from sqlmodel import Session, select

from db.engine import engine
from db.models import (
    AgentAvailability,
    AgentStatus,
    AssignmentStatus,
    DeliveryStatus,
    ExceptionType,
    Order,
    OutboxEvent,
    Shipment,
    ShipmentAssignment,
    ShipmentException,
    Track,
    utc_now,
)
from services.events import EventEnvelope, EventType
from services.generator import hash_code, verify_code
from services.state_machine import ALLOWED_TRANSITIONS, can_transition
from workers.dispatcher import on_no_agent_available, on_offer_closed
from workers.tasks import sweep_dispatch_retries, sweep_offer_timeouts


def register(client, api_key: str, external_id: str = "order-1"):
    return client.post("/ships/register_event", headers={"X-API-Key": api_key}, json={
        "external_order_id": external_id,
        "pickup_address": {"address": "Pickup", "lat": 37.7749, "lng": -122.4194},
        "delivery_address": {"address": "Dropoff", "lat": 37.7849, "lng": -122.4094},
        "order_price": 15.5, "order_quantity": 1,
        "recipient_name": "Test Recipient", "recipient_phone": "+14155550123",
    })


def create_offer(shipment_id, agent_id, status=DeliveryStatus.PICKUP_PENDING, expires_at=None):
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        shipment.status = status
        session.add(ShipmentAssignment(shipment_id=shipment_id, agent_id=agent_id,
            status=AssignmentStatus.OFFERED, expires_at=expires_at or utc_now() + timedelta(minutes=1)))
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == agent_id)).one()
        availability.status = AgentStatus.ASSIGNED
        availability.current_shipment_id = shipment_id
        session.commit()


def test_state_machine_table_covers_every_pair():
    statuses = list(DeliveryStatus)
    assert set(ALLOWED_TRANSITIONS) == set(statuses)
    for source in statuses:
        for target in statuses:
            assert can_transition(source, target) == (target in ALLOWED_TRANSITIONS[source])


def test_otp_hash_verify_and_lockout(auth_headers, client, seed):
    auth = auth_headers()
    response = register(client, "test-api-key")
    shipment_id = response.json()["shipment_id"]
    code = "123456"
    stored = hash_code(code, shipment_id)
    assert stored != code
    assert verify_code(code, shipment_id, stored)
    assert not verify_code("654321", shipment_id, stored)
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        shipment.status = DeliveryStatus.OUT_FOR_DELIVERY
        shipment.delivery_code_hash = stored
        shipment.delivery_code_expires_at = utc_now() + timedelta(minutes=5)
        shipment.code_attempts = 1
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == auth["agent_ids"][0])).one()
        availability.status = AgentStatus.ON_DELIVERY
        availability.current_shipment_id = shipment.id
        session.commit()
    result = client.post(f"/shipments/{shipment_id}/deliver", headers=auth["agents"][0],
                         json={"code": "654321"})
    assert result.status_code == 403
    with Session(engine) as session:
        assert session.get(Shipment, shipment_id).code_attempts == 0
    locked = client.post(f"/shipments/{shipment_id}/deliver", headers=auth["agents"][0],
                         json={"code": code})
    assert locked.status_code == 423
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        shipment.code_attempts = 3
        shipment.delivery_code_expires_at = utc_now() - timedelta(seconds=1)
        session.commit()
    expired = client.post(f"/shipments/{shipment_id}/deliver", headers=auth["agents"][0],
                          json={"code": code})
    assert expired.status_code == 423


def test_happy_path_register_to_delivered(auth_headers, client):
    auth = auth_headers()
    response = register(client, "test-api-key")
    assert response.status_code == 201
    shipment_id = response.json()["shipment_id"]
    agent_id = auth["agent_ids"][0]
    create_offer(shipment_id, agent_id)
    assert client.post(f"/shipments/{shipment_id}/accept", headers=auth["agents"][0]).status_code == 200
    assert client.post(f"/shipments/{shipment_id}/pickup", headers=auth["agents"][0]).status_code == 200
    assert client.post(f"/shipments/{shipment_id}/in-transit", headers=auth["agents"][0]).status_code == 200
    assert client.post(f"/shipments/{shipment_id}/out-for-delivery",
                       headers=auth["agents"][0]).status_code == 200
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        notification = session.exec(select(OutboxEvent).where(
            OutboxEvent.payload["event_type"].as_string() == EventType.OUT_FOR_DELIVERY.value
        )).first()
        from db.models import Notification
        sms = session.exec(select(Notification).where(Notification.channel == "sms")).one()
        from services.notifications import _decrypt_otp
        code = _decrypt_otp(sms.payload["encrypted_code"])
        assert shipment.delivery_code_hash
        assert notification
    result = client.post(f"/shipments/{shipment_id}/deliver", headers=auth["agents"][0],
                         json={"code": code})
    assert result.status_code == 200
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == agent_id)).one()
        tracks = session.exec(select(Track).where(Track.shipment_id == shipment_id)).all()
        assert shipment.status == DeliveryStatus.DELIVERED
        assert availability.status == AgentStatus.AVAILABLE
        assert availability.current_shipment_id is None
        assert {track.status for track in tracks} >= {
            DeliveryStatus.ORDER_RECEIVED, DeliveryStatus.AGENT_ASSIGNED,
            DeliveryStatus.PICKED_UP, DeliveryStatus.IN_TRANSIT,
            DeliveryStatus.OUT_FOR_DELIVERY, DeliveryStatus.DELIVERED,
        }


def test_parallel_duplicate_registrations_are_idempotent(auth_headers, client):
    auth_headers()
    def one(_):
        return register(client, "test-api-key", "same-external-id").status_code
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        statuses = list(pool.map(one, range(50)))
    assert all(code in {200, 201} for code in statuses)
    with Session(engine) as session:
        orders = session.exec(select(Order).where(Order.external_order_id == "same-external-id")).all()
        shipments = session.exec(select(Shipment).join(Order).where(
            Order.external_order_id == "same-external-id")).all()
        assert len(orders) == len(shipments) == 1


def test_two_agents_have_one_offer_winner(auth_headers, client):
    auth = auth_headers(agent_count=2)
    shipment_id = register(client, "test-api-key").json()["shipment_id"]
    create_offer(shipment_id, auth["agent_ids"][0])
    results = []
    def accept(headers):
        return client.post(f"/shipments/{shipment_id}/accept", headers=headers).status_code
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(accept, auth["agents"]))
    assert sorted(results) == [200, 409]


def test_offer_expiry_reoffers_and_late_accept_conflicts(auth_headers, client):
    auth = auth_headers(agent_count=2)
    shipment_id = register(client, "test-api-key").json()["shipment_id"]
    create_offer(shipment_id, auth["agent_ids"][0], expires_at=utc_now() - timedelta(seconds=1))
    with Session(engine) as session:
        assert sweep_offer_timeouts(session) == 1
        from workers.dispatcher import on_offer_closed
        on_offer_closed(EventEnvelope(event_id=uuid4(), event_type=EventType.OFFER_EXPIRED,
                                      shipment_id=shipment_id), session)
        session.commit()
    late = client.post(f"/shipments/{shipment_id}/accept", headers=auth["agents"][0])
    assert late.status_code == 409
    with Session(engine) as session:
        expired = session.exec(select(ShipmentAssignment).where(
            ShipmentAssignment.shipment_id == shipment_id,
            ShipmentAssignment.status == AssignmentStatus.EXPIRED)).one()
        assert expired.status == AssignmentStatus.EXPIRED
        offered = session.exec(select(ShipmentAssignment).where(
            ShipmentAssignment.shipment_id == shipment_id,
            ShipmentAssignment.status == AssignmentStatus.OFFERED)).one()
        assert offered.agent_id == auth["agent_ids"][1]
        assert session.exec(select(OutboxEvent).where(
            OutboxEvent.payload["event_type"].as_string() == EventType.OFFER_EXPIRED.value)).first()


def test_no_agent_retries_then_holds(auth_headers, client, monkeypatch):
    auth_headers()
    shipment_id = register(client, "test-api-key").json()["shipment_id"]
    monkeypatch.setenv("MAX_DISPATCH_ATTEMPTS", "2")
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        shipment.status = DeliveryStatus.PICKUP_PENDING
        session.commit()
    with Session(engine) as session:
        env = EventEnvelope(event_id=uuid4(), event_type=EventType.NO_AGENT_AVAILABLE,
                            shipment_id=shipment_id)
        on_no_agent_available(env, session)
        session.commit()
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        assert shipment.status == DeliveryStatus.PICKUP_PENDING
        assert shipment.dispatch_attempts == 1
        assert shipment.next_dispatch_at is not None
        shipment.next_dispatch_at = utc_now() - timedelta(seconds=1)
        session.commit()
    with Session(engine) as session:
        assert sweep_dispatch_retries(session) == 1
        session.commit()
    with Session(engine) as session:
        on_no_agent_available(EventEnvelope(event_id=uuid4(),
            event_type=EventType.NO_AGENT_AVAILABLE, shipment_id=shipment_id), session)
        session.commit()
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        assert shipment.status == DeliveryStatus.ON_HOLD
        assert shipment.hold_reason == "NO_AGENT_IN_RANGE"
        assert session.exec(select(ShipmentException).where(
            ShipmentException.shipment_id == shipment_id,
            ShipmentException.type == ExceptionType.NO_AGENT_IN_RANGE)).one()


def test_pickup_failure_reoffers_to_different_agent(auth_headers, client, monkeypatch):
    auth = auth_headers(agent_count=2)
    shipment_id = register(client, "test-api-key").json()["shipment_id"]
    create_offer(shipment_id, auth["agent_ids"][0])
    assert client.post(f"/shipments/{shipment_id}/accept", headers=auth["agents"][0]).status_code == 200
    failed = client.post(f"/shipments/{shipment_id}/pickup-failed", headers=auth["agents"][0],
                         json={"reason": "vehicle_issue"})
    assert failed.status_code == 200
    with Session(engine) as session:
        on_offer_closed(EventEnvelope(event_id=uuid4(), event_type=EventType.PICKUP_FAILED,
                                      shipment_id=shipment_id), session)
        session.commit()
        offered = session.exec(select(ShipmentAssignment).where(
            ShipmentAssignment.shipment_id == shipment_id,
            ShipmentAssignment.status == AssignmentStatus.OFFERED)).one()
        assert offered.agent_id == auth["agent_ids"][1]


def test_delivery_failure_retry_then_return(auth_headers, client):
    auth = auth_headers()
    shipment_id = register(client, "test-api-key").json()["shipment_id"]
    agent_id = auth["agent_ids"][0]
    create_offer(shipment_id, agent_id, DeliveryStatus.OUT_FOR_DELIVERY)
    with Session(engine) as session:
        shipment = session.get(Shipment, shipment_id)
        shipment.delivery_code_expires_at = utc_now() + timedelta(minutes=10)
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == agent_id)).one()
        availability.status = AgentStatus.ON_DELIVERY
        session.commit()
    for expected in (DeliveryStatus.DELIVERY_FAILED, DeliveryStatus.DELIVERY_FAILED,
                     DeliveryStatus.RETURN_INITIATED):
        failed = client.post(f"/shipments/{shipment_id}/delivery-failed",
                             headers=auth["agents"][0], json={"reason": "customer_unavailable"})
        assert failed.status_code == 200
        with Session(engine) as session:
            assert session.get(Shipment, shipment_id).status == expected
        if expected != DeliveryStatus.RETURN_INITIATED:
            with Session(engine) as session:
                session.get(Shipment, shipment_id).delivery_code_expires_at = utc_now() + timedelta(minutes=10)
                session.commit()
            assert client.post(f"/shipments/{shipment_id}/out-for-delivery",
                               headers=auth["agents"][0]).status_code == 200
    returned = client.post(f"/shipments/{shipment_id}/return", headers=auth["agents"][0])
    assert returned.status_code == 200
    with Session(engine) as session:
        assert session.get(Shipment, shipment_id).status == DeliveryStatus.RETURNED


def test_cancel_before_pickup_succeeds_after_pickup_conflicts(auth_headers, client):
    auth_headers()
    first = register(client, "test-api-key", "cancel-before").json()["shipment_id"]
    response = client.post(f"/shipments/{first}/cancel", headers={"X-API-Key": "test-api-key"})
    assert response.status_code == 200
    second = register(client, "test-api-key", "cancel-after").json()["shipment_id"]
    with Session(engine) as session:
        shipment = session.get(Shipment, second)
        shipment.status = DeliveryStatus.PICKED_UP
        session.commit()
    response = client.post(f"/shipments/{second}/cancel", headers={"X-API-Key": "test-api-key"})
    assert response.status_code == 409
    assert "return flow" in response.json()["message"]


def test_relay_survives_kafka_down_and_catches_up(auth_headers, client, monkeypatch):
    auth_headers()
    assert register(client, "test-api-key").status_code == 201
    import workers.outbox_relay as relay
    monkeypatch.setattr(relay, "publish_event", lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
    relay.relay_once()
    with Session(engine) as session:
        row = session.exec(select(OutboxEvent).where(OutboxEvent.published_at.is_(None))).first()
        assert row and row.attempts == 1
        row.next_attempt_at = utc_now()
        session.commit()
    published = []
    monkeypatch.setattr(relay, "publish_event", lambda *a, **k: published.append((a, k)))
    relay.relay_once()
    assert published
    with Session(engine) as session:
        assert session.exec(select(OutboxEvent).where(OutboxEvent.published_at.is_not(None))).first()


def test_consumer_dedupe_and_invalid_envelope_dlq(monkeypatch, clean_services):
    from types import SimpleNamespace

    from workers import base
    calls = []
    event = EventEnvelope(event_id=uuid4(), event_type=EventType.DELIVERED, shipment_id=uuid4())
    message = SimpleNamespace(value=event.model_dump_json().encode(), key=b"shipment")
    base._process("test-consumer", "shipment-events", {EventType.DELIVERED: lambda e, s: calls.append(e)}, message)
    base._process("test-consumer", "shipment-events", {EventType.DELIVERED: lambda e, s: calls.append(e)}, message)
    assert len(calls) == 1
    dlq = []
    monkeypatch.setattr(base, "publish_event", lambda *a, **k: dlq.append((a, k)))
    invalid = SimpleNamespace(value=b"not-json", key=b"bad")
    base._process("test-consumer", "shipment-events", {}, invalid)
    assert dlq and dlq[0][0][0] == "shipment-events.dlq"
    assert dlq[0][1]["value"]["attempt_count"] == 0


def test_client_cannot_call_admin_and_agent_cannot_act_for_other_agent(auth_headers, client):
    auth = auth_headers(agent_count=2)
    denied = client.get("/ships/clients", headers={"X-API-Key": "test-api-key"})
    assert denied.status_code == 401
    shipment_id = register(client, "test-api-key").json()["shipment_id"]
    create_offer(shipment_id, auth["agent_ids"][1])
    response = client.post(f"/shipments/{shipment_id}/pickup", headers=auth["agents"][0])
    assert response.status_code == 403


def test_login_rate_limit(auth_headers, client, monkeypatch):
    auth_headers()
    monkeypatch.setenv("RATE_LIMIT_LOGIN", "1/minute")
    first = client.post("/auth/login", json={"email": "nobody@example.test", "password": "wrong"})
    second = client.post("/auth/login", json={"email": "nobody@example.test", "password": "wrong"})
    assert first.status_code == 401
    assert second.status_code == 429


def test_agent_ping_returns_503_when_redis_is_down(auth_headers, client, monkeypatch):
    auth = auth_headers()
    from redis.exceptions import RedisError

    import app.api.agents as agents_api
    def fail_ping():
        raise RedisError("unavailable")
    monkeypatch.setattr(agents_api.redis, "ping", fail_ping)
    response = client.post("/agents/ping", headers=auth["agents"][0],
                           json={"lat": 37.7749, "lng": -122.4194})
    assert response.status_code == 503


def test_available_agent_ping_restores_redis_geoset(auth_headers, client):
    auth = auth_headers()
    agent_id = auth["agent_ids"][0]
    with Session(engine) as session:
        availability = session.exec(select(AgentAvailability).where(
            AgentAvailability.agent_id == agent_id)).one()
        availability.status = AgentStatus.OFFLINE
        session.commit()
    from services.redis_client import redis_client
    redis_client.zrem("agents:available", str(agent_id))
    response = client.post("/agents/ping", headers=auth["agents"][0],
                           json={"lat": 37.7749, "lng": -122.4194})
    assert response.status_code == 200
    assert redis_client.zscore("agents:available", str(agent_id)) is not None
