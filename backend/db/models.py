import os
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Optional
from uuid import UUID, uuid4

from sqlalchemy import Column, DateTime, Index, UniqueConstraint, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, Relationship, SQLModel


class DeliveryStatus(str, Enum):
    ORDER_RECEIVED = "order_received"
    BOOKED = "booked"
    PICKUP_SCHEDULED = "pickup_scheduled"
    PICKED_UP = "picked_up"
    IN_TRANSIT = "in_transit" #On the way 
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    DELIVERY_FAILED = "delivery_failed"
    RETURNED = "returned"
    CANCELLED = "cancelled" 
    PICKUP_FAILED = "pickup_failed"
    PICKUP_PENDING = "pickup_pending"
    AGENT_ASSIGNED = "agent_assigned"
    RETURNING = "returning"
    RETURN_INITIATED = "return_initiated"
    ON_HOLD = "on_hold"


class CarrierType(str, Enum):
    IN_HOUSE = "in_house"
    OUTSOURCED = "outsourced"

class Role(str, Enum):
    ADMIN = "admin"
    DELIVERY_AGENT = "delivery_agent"



class AgentStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    ASSIGNED = "ASSIGNED"
    ON_DELIVERY = "ON_DELIVERY"
    OFFLINE = "OFFLINE"
    BUSY = "BUSY"


def utc_now() -> datetime:
    return datetime.now(UTC)

def ts_field():
    return Field(default_factory=utc_now, sa_type=DateTime(timezone=True))

class AssignmentStatus(str, Enum):
    OFFERED = "offered"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    TIMED_OUT = "timed_out"
    EXPIRED = "expired"
    RELEASED = "released"
    COMPLETED = "completed"


class ExceptionType(str, Enum):
    PICKUP_FAILURE = "PICKUP_FAILURE"
    DELIVERY_FAILURE = "DELIVERY_FAILURE"
    NO_AGENT_IN_RANGE = "NO_AGENT_IN_RANGE"
    STALLED = "STALLED"
    AGENT_UNREACHABLE = "AGENT_UNREACHABLE"


class ExceptionSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ExceptionStatus(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"


class FailureReason(str, Enum):
    CUSTOMER_UNAVAILABLE = "customer_unavailable"
    ADDRESS_ISSUE = "address_issue"
    VEHICLE_ISSUE = "vehicle_issue"
    PARCEL_DAMAGED = "parcel_damaged"
    OTHER = "other"


class ShipmentAssignment(SQLModel, table=True):
    __table_args__ = (
        Index("uq_one_open_offer", "shipment_id", unique=True,
              postgresql_where=text("status IN ('offered','accepted')")),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    shipment_id: UUID = Field(foreign_key="shipment.id", index=True)
    agent_id: UUID = Field(foreign_key="deliveryagent.id", index=True)
    status: AssignmentStatus = Field(
        default=AssignmentStatus.OFFERED,
        sa_column=Column(
            SAEnum(AssignmentStatus, native_enum=False, length=20,
                   values_callable=lambda e: [m.value for m in e]),
            nullable=False,
        ),
    )
    offered_at: datetime = ts_field()
    expires_at: datetime = Field(
        default_factory=lambda: utc_now() + timedelta(seconds=int(os.getenv("OFFER_TIMEOUT_SECONDS", "60"))),
        sa_type=DateTime(timezone=True),
    )
    responded_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))

class Client(SQLModel, table=True):
    id: UUID = Field(
        default_factory=uuid4,
        primary_key=True
    )

    client_name: str = Field(
        unique=True,
        index=True
    )

    api_key_hash: str = Field(unique=True, index=True)

    api_key_prefix: str
    webhook_url: str | None = None
    webhook_secret: str | None = None

    is_active: bool = Field(default=True)


    orders: list["Order"] = Relationship(
        back_populates="client"
    )

    created_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True)
    )


class User(SQLModel, table = True):
    id:UUID  = Field(default_factory = uuid4 , primary_key =  True)
    name:str
    email:str = Field(unique=True)
    password:str
    is_active: bool = Field(default=True)
    role: Role = Field(
            default=Role.ADMIN,
            sa_column=Column(
                SAEnum(
                    Role,
                    native_enum=False,
                    length=20,
                    values_callable=lambda e: [m.value for m in e],
                ),
                nullable=False,
            ),
        )

    created_at: datetime = ts_field()
    


class Order(SQLModel, table = True):
    id:UUID = Field(default_factory = uuid4 , primary_key=True)
    external_order_id: str = Field(index=True)
    order_name:str
    price: float
    quantity: int
    client_id: UUID = Field(
    foreign_key="client.id",
    index=True
)
    has_cancelled:bool = Field(default=False)
  
    client: "Client" = Relationship(
            back_populates="orders"
        )
    shipment: Optional["Shipment"] = Relationship(
        back_populates="order",
        sa_relationship_kwargs={"uselist": False}
    )
    created_at: datetime = ts_field()

    __table_args__ = (
        UniqueConstraint("client_id", "external_order_id", name="uq_order_client_external"),
    )


class OutboxEvent(SQLModel, table=True):
    __table_args__ = (
        Index("ix_outbox_pending", "next_attempt_at", postgresql_where=text("published_at IS NULL")),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    topic: str
    key: str
    payload: dict = Field(sa_column=Column(JSONB, nullable=False))
    attempts: int = Field(default=0)
    last_error: str | None = None
    next_attempt_at: datetime = ts_field()
    published_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    dead_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    created_at: datetime = ts_field()


class Track(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    shipment_id: UUID = Field(
        foreign_key="shipment.id",
        index=True
    )

    shipment: "Shipment" = Relationship(
        back_populates="tracks"
    )
    status: DeliveryStatus = Field(
        sa_column=Column(
            SAEnum(DeliveryStatus, native_enum=False, length=30,
                   values_callable=lambda e: [m.value for m in e]),
            nullable=False,
        )
    )
    location: str | None = None
    note: str | None = None
    agent_id: UUID | None = Field(default=None, foreign_key="deliveryagent.id")
    created_at: datetime = ts_field()


class DeliveryAgent(SQLModel, table = True):
    id:UUID = Field(default_factory = uuid4 , primary_key=True)
    carrier_type: CarrierType = Field(
        default=CarrierType.OUTSOURCED,
        sa_column=Column(
            SAEnum(
                CarrierType,
                native_enum=False,
                length=20,
                values_callable=lambda e: [m.value for m in e],
            ),
            nullable=False,
        ),
    )
    name:str
    phone: str
    password_hash: str = Field(default="")
    is_active: bool = Field(default=True)
    availability: Optional["AgentAvailability"] = Relationship(
        back_populates="agent",
    )
    created_at: datetime = ts_field()


class Shipment(SQLModel, table=True):

    id: UUID = Field(
        default_factory=uuid4,
        primary_key=True
    )

    order_id: UUID = Field(
        foreign_key="order.id",
        unique=True,
        index=True
    )

    
    pickup_address: str

    pickup_lat : float

    pickup_lng : float

    delivery_address: str

    delivery_lat : float

    delivery_lng : float

    status: DeliveryStatus = Field(
        default=DeliveryStatus.ORDER_RECEIVED,
        sa_column=Column(
            SAEnum(
                DeliveryStatus,
                native_enum=False,
                length=30,
                values_callable=lambda e: [m.value for m in e]
            ),
            nullable=False,
            index=True
        )
    )

    estimated_delivery: datetime | None = None

    order: "Order" = Relationship(
        back_populates="shipment"
    )

    tracks: list["Track"] = Relationship(
        back_populates="shipment"
    )

    recipient_name: str | None = None
    recipient_phone: str | None = None

    delivery_code_hash: str | None = None
    code_attempts: int = Field(default=3)
    delivery_attempts: int = Field(default=0)
    pickup_attempts: int = Field(default=0)
    dispatch_attempts: int = Field(default=0)
    next_dispatch_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    hold_reason: str | None = None
    delivery_code_expires_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))

    created_at: datetime = ts_field()
    updated_at: datetime = ts_field()


class AgentAvailability(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid4, primary_key=True)

    agent_id: UUID = Field(
        foreign_key="deliveryagent.id",
        unique=True
    )

    status: AgentStatus = Field(
        default=AgentStatus.OFFLINE
    )

    current_shipment_id: UUID | None = Field(
        default=None,
        foreign_key="shipment.id"
    )
    latitude: float | None = None
    longitude: float | None = None

    agent: DeliveryAgent = Relationship(
        back_populates="availability"
    )

    last_seen_at: datetime = Field(sa_type=DateTime(timezone=True))
    updated_at: datetime = ts_field()


class ProcessedEvent(SQLModel, table=True):
    event_id: UUID = Field(primary_key=True)
    consumer: str = Field(primary_key=True)
    created_at: datetime = ts_field()


class ShipmentException(SQLModel, table=True):
    __tablename__ = "shipment_exceptions"
    __table_args__ = (
        Index("uq_open_shipment_exception_type", "shipment_id", "type", unique=True,
              postgresql_where=text("status = 'open'")),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    shipment_id: UUID = Field(foreign_key="shipment.id", index=True)
    type: ExceptionType = Field(sa_column=Column(SAEnum(ExceptionType, native_enum=False, length=40,
        values_callable=lambda e: [m.value for m in e]), nullable=False))
    severity: ExceptionSeverity = Field(default=ExceptionSeverity.MEDIUM,
        sa_column=Column(SAEnum(ExceptionSeverity, native_enum=False, length=10,
        values_callable=lambda e: [m.value for m in e]), nullable=False))
    status: ExceptionStatus = Field(default=ExceptionStatus.OPEN,
        sa_column=Column(SAEnum(ExceptionStatus, native_enum=False, length=10,
        values_callable=lambda e: [m.value for m in e]), nullable=False))
    detected_at: datetime = ts_field()
    details: dict = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False))


class Notification(SQLModel, table=True):
    __tablename__ = "notifications"
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    event_id: UUID = Field(index=True)
    channel: str
    status: str = Field(default="pending", index=True)
    attempts: int = Field(default=0)
    last_error: str | None = None
    payload: dict = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False))
    next_attempt_at: datetime = ts_field()
    created_at: datetime = ts_field()
    sent_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("event_id", "channel", name="uq_notification_event_channel"),)


class AgentInvestigation(SQLModel, table=True):
    __tablename__ = "agent_investigations"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    event_id: UUID = Field(unique=True, index=True)
    shipment_id: UUID = Field(foreign_key="shipment.id", index=True)
    event_type: str
    exception_id: str | None = None
    status: str = Field(default="pending", index=True)
    action: str | None = None
    reason: str | None = None
    evidence: dict = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False))
    attempts: int = Field(default=0)
    next_attempt_at: datetime = ts_field()
    last_error: str | None = None
    reviewed_by: UUID | None = Field(default=None, foreign_key="user.id")
    reviewed_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    created_at: datetime = ts_field()
    updated_at: datetime = ts_field()
