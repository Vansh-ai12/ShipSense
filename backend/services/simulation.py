import hashlib
import hmac
import os
from uuid import UUID

from sqlmodel import Session

from db.models import Client, Order, Shipment
from services.generator import hash_api_key

SIM_CLIENT_NAME = "ShipSense Simulation"
CONTROL_KEY = "shipsense:simulation:control"
QUEUE_KEY = "shipsense:simulation:batches"
PROCESSING_KEY = "shipsense:simulation:processing"
HEARTBEAT_KEY = "shipsense:simulation:heartbeat"


def simulation_enabled() -> bool:
    secret = os.getenv("SIMULATION_SECRET", "")
    return (os.getenv("APP_ENV", "development").lower() in {"development", "test"}
            and os.getenv("SIMULATION_ENABLED", "false").lower() == "true"
            and len(secret) >= 24 and not secret.startswith("replace-"))


def simulation_secret(label: str) -> str:
    secret = os.getenv("SIMULATION_SECRET", "")
    if not simulation_enabled():
        raise RuntimeError("Simulation is disabled or its secret is not configured")
    return hmac.new(secret.encode(), label.encode(), hashlib.sha256).hexdigest()


def simulation_client_key() -> str:
    return "ss_sim_" + simulation_secret("client")


def is_simulation_shipment(session: Session, shipment_id: UUID) -> bool:
    if not simulation_enabled():
        return False
    shipment = session.get(Shipment, shipment_id)
    order = session.get(Order, shipment.order_id) if shipment else None
    client = session.get(Client, order.client_id) if order else None
    return bool(client and client.client_name == SIM_CLIENT_NAME
                and hmac.compare_digest(client.api_key_hash, hash_api_key(simulation_client_key())))


def otp_key(shipment_id: str) -> str:
    return f"shipsense:simulation:otp:{UUID(shipment_id)}"
