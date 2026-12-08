from fastapi import HTTPException, status

from db.models import DeliveryStatus

ALLOWED_TRANSITIONS: dict[DeliveryStatus, set[DeliveryStatus]] = {
    DeliveryStatus.ORDER_RECEIVED: {
        DeliveryStatus.BOOKED,
        DeliveryStatus.PICKUP_PENDING,
        DeliveryStatus.CANCELLED,
    },
    DeliveryStatus.BOOKED: {
        DeliveryStatus.PICKUP_PENDING,
        DeliveryStatus.CANCELLED,
    },
    DeliveryStatus.PICKUP_PENDING: {
        DeliveryStatus.AGENT_ASSIGNED,
        DeliveryStatus.ON_HOLD,
        DeliveryStatus.CANCELLED,
    },
    DeliveryStatus.AGENT_ASSIGNED: {
        DeliveryStatus.PICKED_UP,
        DeliveryStatus.PICKUP_FAILED,
        DeliveryStatus.PICKUP_PENDING,
        DeliveryStatus.ON_HOLD,
        DeliveryStatus.CANCELLED,
    },
    DeliveryStatus.PICKUP_FAILED: {
        DeliveryStatus.PICKUP_PENDING,
        DeliveryStatus.ON_HOLD,
        DeliveryStatus.CANCELLED,
    },
    DeliveryStatus.ON_HOLD: {
        DeliveryStatus.PICKUP_PENDING,
        DeliveryStatus.CANCELLED,
    },
    DeliveryStatus.PICKUP_SCHEDULED: {
        DeliveryStatus.PICKUP_PENDING,
        DeliveryStatus.AGENT_ASSIGNED,
        DeliveryStatus.CANCELLED,
    },
    DeliveryStatus.PICKED_UP: {
        DeliveryStatus.IN_TRANSIT,
    },
    DeliveryStatus.IN_TRANSIT: {
        DeliveryStatus.OUT_FOR_DELIVERY,
    },
    DeliveryStatus.OUT_FOR_DELIVERY: {
        DeliveryStatus.DELIVERED,
        DeliveryStatus.DELIVERY_FAILED,
        DeliveryStatus.RETURN_INITIATED,
    },
    DeliveryStatus.DELIVERY_FAILED: {
        DeliveryStatus.OUT_FOR_DELIVERY,
        DeliveryStatus.RETURN_INITIATED,
        DeliveryStatus.RETURNING,
        DeliveryStatus.RETURNED,
    },
    DeliveryStatus.RETURNING: {
        DeliveryStatus.RETURNED,
    },
    DeliveryStatus.RETURN_INITIATED: {
        DeliveryStatus.RETURNING,
        DeliveryStatus.RETURNED,
    },
    DeliveryStatus.DELIVERED: set(),
    DeliveryStatus.RETURNED: set(),
    DeliveryStatus.CANCELLED: set(),
}

FINAL_STATUSES: set[DeliveryStatus] = {
    DeliveryStatus.DELIVERED,
    DeliveryStatus.RETURNED,
    DeliveryStatus.CANCELLED,
}

PRE_PICKUP_STATUSES: set[DeliveryStatus] = {
    DeliveryStatus.ORDER_RECEIVED,
    DeliveryStatus.BOOKED,
    DeliveryStatus.PICKUP_SCHEDULED,
    DeliveryStatus.PICKUP_PENDING,
    DeliveryStatus.AGENT_ASSIGNED,
    DeliveryStatus.PICKUP_FAILED,
    DeliveryStatus.ON_HOLD,
}


def can_transition(from_status: DeliveryStatus, to_status: DeliveryStatus) -> bool:
    return to_status in ALLOWED_TRANSITIONS.get(from_status, set())


def require_transition(from_status: DeliveryStatus, to_status: DeliveryStatus) -> None:
    if not can_transition(from_status, to_status):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition shipment from {from_status.value} to {to_status.value}",
        )
