import logging
import os
from datetime import timedelta
from uuid import UUID

from sqlalchemy import update
from sqlmodel import Session, select

from db.models import (
    AgentAvailability,
    AgentStatus,
    DeliveryStatus,
    ExceptionType,
    Shipment,
    ShipmentAssignment,
    Track,
    utc_now,
)
from db.schema import NearbyAgent
from services.events import EventEnvelope, EventType, add_outbox
from services.exceptions import add_open_exception
from services.metrics import OFFERS
from services.redis_client import redis_client as redis
from services.state_machine import can_transition
from workers.base import run_consumer

logger = logging.getLogger(__name__)


def find_nearby_agents(lat, lng, radius_km=3, exclude=None, limit=10) -> list[NearbyAgent]:
    exclude = exclude or set()
    raw = redis.geosearch("agents:available", longitude=lng, latitude=lat,
                          radius=radius_km, unit="km", sort="ASC",
                          count=limit + len(exclude), withdist=True)
    agents = [NearbyAgent(agent_id=UUID(name), distance_km=dist) for name, dist in raw]
    return [a for a in agents if a.agent_id not in exclude][:limit]


def claim_agent(session: Session, agent_id: UUID, shipment_id: UUID) -> bool:
    res = session.execute(
        update(AgentAvailability)
        .where(AgentAvailability.agent_id == agent_id,
               AgentAvailability.status == AgentStatus.AVAILABLE)
        .values(status=AgentStatus.ASSIGNED,
                current_shipment_id=shipment_id, updated_at=utc_now())
    )
    return res.rowcount == 1


def on_shipment_created(env: EventEnvelope, session: Session) -> None:
    if not can_transition(DeliveryStatus.ORDER_RECEIVED, DeliveryStatus.PICKUP_PENDING):
        return
    res = session.execute(
        update(Shipment)
        .where(Shipment.id == env.shipment_id,
               Shipment.status == DeliveryStatus.ORDER_RECEIVED)
        .values(status=DeliveryStatus.PICKUP_PENDING, updated_at=utc_now())
    )
    if res.rowcount == 0:
        return                                   # already handled or cancelled
    session.add(Track(shipment_id=env.shipment_id,
                      status=DeliveryStatus.PICKUP_PENDING,
                      note="shipment entered dispatch"))
    offer_to_next_agent(session, session.get(Shipment, env.shipment_id))

def offer_to_next_agent(session: Session, shipment: Shipment) -> None:
    tried = set(session.exec(
        select(ShipmentAssignment.agent_id)
        .where(ShipmentAssignment.shipment_id == shipment.id)
    ).all())

    radii = [float(x) for x in os.getenv("DISPATCH_RADII_KM", "3,5,10").split(",")]
    radius = radii[min(max(shipment.dispatch_attempts, 0), len(radii) - 1)]
    for cand in find_nearby_agents(shipment.pickup_lat, shipment.pickup_lng,
                                   radius_km=radius, exclude=tried):
        if claim_agent(session, cand.agent_id, shipment.id):
            session.add(ShipmentAssignment(shipment_id=shipment.id, agent_id=cand.agent_id))
            session.add(Track(shipment_id=shipment.id, status=shipment.status,
                              agent_id=cand.agent_id, note="agent offer sent"))
            OFFERS.labels(outcome="sent").inc()
            add_outbox(session, shipment.id, EventType.AGENT_OFFERED,
                       {"agent_id": str(cand.agent_id)})
            redis.zrem("agents:available", str(cand.agent_id))   # hide from other searches
            return

    add_outbox(session, shipment.id, EventType.NO_AGENT_AVAILABLE)


def on_offer_closed(env: EventEnvelope, session: Session) -> None:
    shipment = session.get(Shipment, env.shipment_id)
    if not shipment or shipment.status != DeliveryStatus.PICKUP_PENDING:
        return                                   # moved on, nothing to re-offer
    offer_to_next_agent(session, shipment)


def on_no_agent_available(env: EventEnvelope, session: Session) -> None:
    shipment = session.get(Shipment, env.shipment_id)
    if not shipment or shipment.status != DeliveryStatus.PICKUP_PENDING:
        return
    max_attempts = int(os.getenv("MAX_DISPATCH_ATTEMPTS", "5"))
    attempt = shipment.dispatch_attempts + 1
    result = session.execute(update(Shipment).where(
        Shipment.id == shipment.id,
        Shipment.status == DeliveryStatus.PICKUP_PENDING,
        Shipment.dispatch_attempts == shipment.dispatch_attempts,
    ).values(dispatch_attempts=attempt, updated_at=utc_now())).rowcount
    if result != 1:
        return
    if attempt >= max_attempts:
        if can_transition(DeliveryStatus.PICKUP_PENDING, DeliveryStatus.ON_HOLD):
            changed = session.execute(update(Shipment).where(
                Shipment.id == shipment.id,
                Shipment.status == DeliveryStatus.PICKUP_PENDING,
            ).values(status=DeliveryStatus.ON_HOLD, hold_reason="NO_AGENT_IN_RANGE",
                     next_dispatch_at=None, updated_at=utc_now())).rowcount
            if changed:
                session.add(Track(shipment_id=shipment.id, status=DeliveryStatus.ON_HOLD,
                                  note="No agent in dispatch range"))
                add_outbox(session, shipment.id, EventType.SHIPMENT_ON_HOLD,
                           {"reason": "NO_AGENT_IN_RANGE", "dispatch_attempts": attempt})
                add_open_exception(session, shipment.id, ExceptionType.NO_AGENT_IN_RANGE,
                                   {"dispatch_attempts": attempt})
        return
    delays = [int(x) for x in os.getenv("DISPATCH_BACKOFF_SECONDS", "30,60,120,300,600").split(",")]
    delay = delays[min(attempt - 1, len(delays) - 1)]
    session.execute(update(Shipment).where(
        Shipment.id == shipment.id,
        Shipment.status == DeliveryStatus.PICKUP_PENDING,
        Shipment.dispatch_attempts == attempt,
    ).values(next_dispatch_at=utc_now() + timedelta(seconds=delay)))


def on_dispatch_retry(env: EventEnvelope, session: Session) -> None:
    shipment = session.get(Shipment, env.shipment_id)
    if shipment and shipment.status == DeliveryStatus.PICKUP_PENDING:
        offer_to_next_agent(session, shipment)


HANDLERS = {
    EventType.SHIPMENT_CREATED: on_shipment_created,
    EventType.OFFER_DECLINED: on_offer_closed,
    EventType.OFFER_EXPIRED: on_offer_closed,
    EventType.PICKUP_FAILED: on_offer_closed,
    EventType.NO_AGENT_AVAILABLE: on_no_agent_available,
    EventType.DISPATCH_RETRY: on_dispatch_retry,
}

def main():
    run_consumer("dispatcher", "shipment-events", HANDLERS)


if __name__ == "__main__":
    from services.worker_heartbeat import worker_heartbeat

    logging.basicConfig(level=logging.INFO)
    with worker_heartbeat("dispatcher"):
        main()
