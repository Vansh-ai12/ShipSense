import base64
import hashlib
import hmac
import json
import logging
import os
from datetime import timedelta
from typing import Any, Protocol
from uuid import UUID

import httpx
from sqlalchemy import and_, or_
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select

from db.engine import engine
from db.models import Client, DeliveryStatus, Notification, Order, Shipment, utc_now
from services.generator import verify_code
from workers.celery_app import app

logger = logging.getLogger(__name__)
MAX_SEND_ATTEMPTS = int(os.getenv("NOTIFICATION_MAX_ATTEMPTS", "5"))


class NotificationProvider(Protocol):
    def send(self, destination: str, payload: dict[str, Any], secret: str | None = None) -> None: ...


class ConsoleProvider:
    def send(self, destination: str, payload: dict[str, Any], secret: str | None = None) -> None:
        # This provider is deliberately the only code path permitted to display OTPs.
        logger.info("Development notification destination=%s payload=%s", destination,
                    json.dumps(payload, sort_keys=True))


class WebhookProvider:
    def send(self, destination: str, payload: dict[str, Any], secret: str | None = None) -> None:
        if not secret:
            raise RuntimeError("Client webhook secret is not configured")
        timestamp = str(int(utc_now().timestamp()))
        body = json.dumps(payload, separators=(",", ":")).encode()
        signature = hmac.new(secret.encode(), timestamp.encode() + b"." + body,
                             hashlib.sha256).hexdigest()
        with httpx.Client(timeout=float(os.getenv("WEBHOOK_TIMEOUT_SECONDS", "5"))) as client:
            response = client.post(destination, content=body, headers={
                "Content-Type": "application/json",
                "X-ShipSense-Timestamp": timestamp,
                "X-ShipSense-Signature": f"sha256={signature}",
            })
            response.raise_for_status()


class SmsStubProvider:
    def send(self, destination: str, payload: dict[str, Any], secret: str | None = None) -> None:
        endpoint = os.getenv("SMS_PROVIDER_URL")
        token = os.getenv("SMS_PROVIDER_TOKEN")
        if not endpoint or not token:
            raise RuntimeError("SMS provider is not configured")
        with httpx.Client(timeout=float(os.getenv("SMS_TIMEOUT_SECONDS", "5"))) as client:
            response = client.post(endpoint, json={"to": destination, **payload},
                                   headers={"Authorization": f"Bearer {token}"})
            response.raise_for_status()


def _otp_key() -> bytes:
    secret = os.getenv("CODE_SECRET")
    if not secret:
        raise RuntimeError("CODE_SECRET is not configured")
    return base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())


def encrypt_otp(code: str) -> str:
    from cryptography.fernet import Fernet
    return Fernet(_otp_key()).encrypt(code.encode()).decode()


def _decrypt_otp(value: str) -> str:
    from cryptography.fernet import Fernet
    return Fernet(_otp_key()).decrypt(value.encode()).decode()


def record_notification(session: Session, event_id: UUID, channel: str, payload: dict) -> None:
    session.execute(insert(Notification).values(event_id=event_id, channel=channel,
        status="pending", payload=payload, next_attempt_at=utc_now())
        .on_conflict_do_nothing(index_elements=[Notification.event_id, Notification.channel]))


@app.task(name="services.notifications.enqueue_otp")
def enqueue_otp(shipment_id: str, encrypted_code: str, event_id: str) -> None:
    # The task receives ciphertext; the clear code is never stored in the broker payload.
    with Session(engine) as session:
        shipment = session.get(Shipment, UUID(shipment_id))
        if not shipment or not shipment.recipient_phone:
            raise RuntimeError("Shipment has no recipient phone")
        record_notification(session, UUID(event_id), "sms", {
            "shipment_id": shipment_id, "recipient_phone": shipment.recipient_phone,
            "encrypted_code": encrypted_code,
        })
        session.commit()
    drain_notifications.delay()


@app.task(name="services.notifications.drain_notifications")
def drain_notifications() -> int:
    sent = 0
    with Session(engine) as session:
        rows = session.exec(select(Notification).where(
            or_(and_(Notification.status == "pending", Notification.next_attempt_at <= utc_now()),
                and_(Notification.status == "sending",
                     Notification.created_at <= utc_now() - timedelta(minutes=2)))
        ).order_by(Notification.created_at).limit(50).with_for_update(skip_locked=True)).all()
        for row in rows:
            row.status = "sending"
        session.commit()
        ids = [row.id for row in rows]
    for notification_id in ids:
        with Session(engine) as session:
            row = session.get(Notification, notification_id)
            if not row or row.status != "sending":
                continue
            try:
                if row.channel == "sms":
                    from services.redis_client import redis_client
                    from services.simulation import (
                        is_simulation_shipment,
                        otp_key,
                    )
                    provider: NotificationProvider
                    shipment_id = row.payload["shipment_id"]
                    if is_simulation_shipment(session, UUID(shipment_id)):
                        code = _decrypt_otp(row.payload["encrypted_code"])
                        shipment = session.exec(select(Shipment).where(
                            Shipment.id == UUID(shipment_id)).with_for_update()
                            .execution_options(populate_existing=True)).first()
                        if (not shipment or shipment.status != DeliveryStatus.OUT_FOR_DELIVERY
                                or not shipment.delivery_code_hash
                                or not shipment.delivery_code_expires_at
                                or shipment.delivery_code_expires_at <= utc_now()
                                or not verify_code(code, shipment_id, shipment.delivery_code_hash)):
                            row.status = "superseded"
                            session.commit()
                            continue
                        redis_client.set(otp_key(shipment_id), code,
                                         ex=int(os.getenv("OTP_EXPIRY_SECONDS", "600")))
                    else:
                        if os.getenv("APP_ENV", "development") == "development":
                            provider = ConsoleProvider()
                        else:
                            provider = SmsStubProvider()
                        code = _decrypt_otp(row.payload["encrypted_code"])
                        provider.send(row.payload["recipient_phone"],
                                      {"shipment_id": shipment_id, "code": code})
                else:
                    shipment = session.get(Shipment, UUID(row.payload["shipment_id"]))
                    order = session.get(Order, shipment.order_id) if shipment else None
                    client = session.get(Client, order.client_id) if order else None
                    if client and client.webhook_url:
                        WebhookProvider().send(client.webhook_url, row.payload, client.webhook_secret)
                row.status = "sent"
                row.sent_at = utc_now()
                row.last_error = None
                session.commit()
                sent += 1
            except Exception as exc:
                row.attempts += 1
                row.last_error = type(exc).__name__
                if row.attempts >= MAX_SEND_ATTEMPTS:
                    row.status = "failed"
                else:
                    row.status = "pending"
                    row.next_attempt_at = utc_now() + timedelta(seconds=min(2 ** row.attempts, 300))
                logger.error("Notification %s failed on attempt %s (%s)",
                             row.id, row.attempts, type(exc).__name__)
                session.commit()
    return sent
