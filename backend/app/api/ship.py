import logging
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from db.engine import get_session
from db.models import Client, DeliveryStatus, Order, OutboxEvent, Role, Shipment, Track, User
from db.schema import ClientOut, OrderOut, ShipmentEventIn, ShipmentOut
from services.auth import get_current_client, require_roles
from services.events import EventEnvelope, EventType
from services.rate_limit import rate_limit

logger = logging.getLogger(__name__)
router = APIRouter()

SHIPMENT_TOPIC = "shipment-events"


def _find_existing(session: Session, client_id, external_order_id):
    order = session.exec(
        select(Order).where(
            Order.client_id == client_id,
            Order.external_order_id == external_order_id,
        )
    ).first()
    if not order:
        return None, None
    shipment = session.exec(select(Shipment).where(Shipment.order_id == order.id)).first()
    return order, shipment


def _body(order: Order, shipment: Shipment, message: str) -> dict:
    return {
        "message": message,
        "order_id": str(order.id),
        "shipment_id": str(shipment.id),
        "status": shipment.status,
    }


@router.post("/register_event")
def register_event(
    data: ShipmentEventIn,
    response: Response,
    _rate_limit: None = Depends(rate_limit("RATE_LIMIT_REGISTER")),
    client: Client = Depends(get_current_client),
    session: Session = Depends(get_session),
):
    # a repeated request returns the same shipment, so a client retry is safe
    order, shipment = _find_existing(session, client.id, data.external_order_id)
    if order and shipment:
        return _body(order, shipment, "Shipment already registered")

    try:
        order = Order(
            client_id=client.id,
            external_order_id=data.external_order_id,
            order_name=data.external_order_id,
            price=data.order_price,
            quantity=data.order_quantity,
        )
        session.add(order)
        session.flush()

        shipment = Shipment(
            order_id=order.id,
            pickup_address=data.pickup_address.address,
            pickup_lat=data.pickup_address.lat,
            pickup_lng=data.pickup_address.lng,
            delivery_address=data.delivery_address.address,
            delivery_lat=data.delivery_address.lat,
            delivery_lng=data.delivery_address.lng,
            recipient_name=data.recipient_name,
            recipient_phone=data.recipient_phone,
        )
        session.add(shipment)
        session.flush()
        session.add(Track(shipment_id=shipment.id, status=DeliveryStatus.ORDER_RECEIVED,
                          note="shipment registered"))

        event_id = uuid4()

        env = EventEnvelope(
            event_id=event_id,
            event_type=EventType.SHIPMENT_CREATED,
            shipment_id=shipment.id,
        )
        session.add(OutboxEvent(
            id=event_id,
            topic=SHIPMENT_TOPIC,
            key=str(shipment.id),
            payload=env.model_dump(mode="json"),
        ))
        session.commit()          # order, shipment, and outbox row, all or nothing

    except IntegrityError:        # two requests raced, and the other one won
        session.rollback()
        order, shipment = _find_existing(session, client.id, data.external_order_id)
        if order and shipment:
            return _body(order, shipment, "Shipment already registered")
        logger.exception("Integrity error while registering shipment")
        raise HTTPException(status_code=409, detail="Conflict while registering shipment")

    except Exception:
        session.rollback()
        logger.exception("Failed to register shipment")
        raise HTTPException(status_code=500, detail="Failed to register shipment")

    session.refresh(order)
    session.refresh(shipment)
    response.status_code = status.HTTP_201_CREATED
    return _body(order, shipment, "Shipment registered successfully")


@router.get("/shipments/{shipment_id}", response_model=ShipmentOut)
def get_shipment(
    shipment_id: UUID,
    user: User = Depends(require_roles(Role.ADMIN)),
    session: Session = Depends(get_session),
):
    shipment = session.get(Shipment, shipment_id)
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found")
    return shipment

@router.get("/clients/{client_id}" , response_model=ClientOut)
def get_client(
    client_id: UUID,
    user: User = Depends(require_roles(Role.ADMIN)),
    session: Session = Depends(get_session),
):
    client = session.get(Client,client_id)
    if not client:
        raise HTTPException(status_code=404 , detail = "Client not found")
    
    return client


@router.get("/orders/{order_id}" , response_model=OrderOut)
def get_order(
    order_id: UUID,
    user: User = Depends(require_roles(Role.ADMIN)),
    session: Session = Depends(get_session),
):
    order = session.get(Order,order_id)
    if not order:
        raise HTTPException(status_code=404 , detail = "Order not found")
    
    return order


# all clients
@router.get("/clients", response_model=list[ClientOut])
def list_clients(
    limit: int = Query(20, le=100),
    offset: int = 0,
    admin: User = Depends(require_roles(Role.ADMIN)),
    session: Session = Depends(get_session),
):
    return session.exec(select(Client).offset(offset).limit(limit)).all()


# all orders, optionally filtered (covers "orders of a client")
@router.get("/orders", response_model=list[OrderOut])
def list_orders(
    client_id: UUID | None = None,
    status: DeliveryStatus | None = None,
    limit: int = Query(20, le=100),
    offset: int = 0,
    admin: User = Depends(require_roles(Role.ADMIN)),
    session: Session = Depends(get_session),
):
    q = select(Order)
    if client_id:
        q = q.where(Order.client_id == client_id)
    if status:
        q = q.join(Shipment, Shipment.order_id == Order.id).where(Shipment.status == status)
    return session.exec(q.order_by(Order.created_at.desc()).offset(offset).limit(limit)).all()


# all shipments of a client: join through Order
@router.get("/shipments", response_model=list[ShipmentOut])
def list_shipments(
    client_id: UUID | None = None,
    limit: int = Query(20, le=100),
    offset: int = 0,
    admin: User = Depends(require_roles(Role.ADMIN)),
    session: Session = Depends(get_session),
):
    q = select(Shipment)
    if client_id:
        q = q.join(Order, Order.id == Shipment.order_id).where(Order.client_id == client_id)
    return session.exec(q.order_by(Shipment.created_at.desc()).offset(offset).limit(limit)).all()
