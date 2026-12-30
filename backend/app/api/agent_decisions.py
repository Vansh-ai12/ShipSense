from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from AI_agent.tools import has_active_assignment, has_nearby_agent
from db.engine import get_session
from db.models import (
    AgentInvestigation,
    DeliveryStatus,
    ExceptionStatus,
    ExceptionType,
    Role,
    Shipment,
    ShipmentException,
    User,
    utc_now,
)
from services.auth import require_roles
from services.dispatch_control import queue_held_dispatch

router = APIRouter()


def _view(job: AgentInvestigation) -> dict:
    return {
        "id": job.id, "event_id": job.event_id, "shipment_id": job.shipment_id,
        "exception_id": job.exception_id, "event_type": job.event_type,
        "status": job.status, "action": job.action, "reason": job.reason,
        "evidence": job.evidence, "attempts": job.attempts,
        "reviewed_by": job.reviewed_by, "reviewed_at": job.reviewed_at,
        "created_at": job.created_at, "updated_at": job.updated_at,
    }


@router.get("/agent-investigations")
def list_investigations(status: str | None = None, limit: int = 50,
                        admin: User = Depends(require_roles(Role.ADMIN)),
                        session: Session = Depends(get_session)):
    query = select(AgentInvestigation)
    if status:
        query = query.where(AgentInvestigation.status == status)
    jobs = session.exec(query.order_by(AgentInvestigation.created_at.desc())
                        .limit(min(max(limit, 1), 200))).all()
    return [_view(job) for job in jobs]


@router.get("/agent-investigations/{investigation_id}")
def get_investigation(investigation_id: UUID, admin: User = Depends(require_roles(Role.ADMIN)),
                      session: Session = Depends(get_session)):
    job = session.get(AgentInvestigation, investigation_id)
    if not job:
        raise HTTPException(404, "Investigation not found")
    return _view(job)


def _locked_job(session: Session, investigation_id: UUID) -> AgentInvestigation:
    job = session.exec(select(AgentInvestigation).where(
        AgentInvestigation.id == investigation_id,
    ).with_for_update()).first()
    if not job:
        raise HTTPException(404, "Investigation not found")
    return job


@router.post("/agent-investigations/{investigation_id}/approve")
def approve_investigation(investigation_id: UUID,
                          admin: User = Depends(require_roles(Role.ADMIN)),
                          session: Session = Depends(get_session)):
    job = _locked_job(session, investigation_id)
    if job.status == "executed":
        return _view(job)
    if job.status != "awaiting_approval" or job.action != "retry_dispatch":
        raise HTTPException(409, "Investigation has no action awaiting approval")
    shipment = session.exec(select(Shipment).where(Shipment.id == job.shipment_id)
                            .with_for_update()).first()
    exception = session.get(ShipmentException, UUID(job.exception_id)) if job.exception_id else None
    if (not shipment or shipment.status != DeliveryStatus.ON_HOLD
            or shipment.hold_reason != "NO_AGENT_IN_RANGE"
            or not exception or exception.shipment_id != job.shipment_id
            or exception.type != ExceptionType.NO_AGENT_IN_RANGE
            or exception.status != ExceptionStatus.OPEN
            or has_active_assignment(session, job.shipment_id)
            or not has_nearby_agent(session, shipment)):
        raise HTTPException(409, "Shipment conditions changed; review the current shipment")
    queue_held_dispatch(session, job.shipment_id, admin.id, exception.id)
    job.status = "executed"
    job.reviewed_by = admin.id
    job.reviewed_at = job.updated_at = utc_now()
    session.commit()
    return _view(job)


@router.post("/agent-investigations/{investigation_id}/reject")
def reject_investigation(investigation_id: UUID,
                         admin: User = Depends(require_roles(Role.ADMIN)),
                         session: Session = Depends(get_session)):
    job = _locked_job(session, investigation_id)
    if job.status == "rejected":
        return _view(job)
    if job.status != "awaiting_approval":
        raise HTTPException(409, "Investigation is not awaiting approval")
    job.status = "rejected"
    job.reviewed_by = admin.id
    job.reviewed_at = job.updated_at = utc_now()
    session.commit()
    return _view(job)
