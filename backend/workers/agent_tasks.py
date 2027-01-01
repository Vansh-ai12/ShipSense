import logging
import os
from datetime import timedelta
from uuid import UUID

from sqlmodel import Session, select

from AI_agent.graph import build_graph
from db.engine import engine
from db.models import AgentInvestigation, utc_now
from workers.celery_app import app

logger = logging.getLogger(__name__)


def run_investigation(investigation_id: UUID) -> None:
    with Session(engine) as session:
        job = session.exec(select(AgentInvestigation).where(
            AgentInvestigation.id == investigation_id,
        ).with_for_update(skip_locked=True)).first()
        if not job or job.status not in {"pending", "waiting"} or job.next_attempt_at > utc_now():
            return
        requested_type = job.evidence.get("requested_exception_type")
        job.attempts += 1
        try:
            with session.begin_nested():
                result = build_graph(session).invoke({
                    "event_id": str(job.event_id),
                    "event_type": job.event_type,
                    "shipment_id": str(job.shipment_id),
                    **({"exception_id": job.exception_id} if job.exception_id else {}),
                    **({"exception_type": requested_type} if requested_type else {}),
                })
            job.action = result["action"]
            job.reason = result["reason"]
            job.exception_id = result.get("exception_id") or None
            job.evidence = {"requested_exception_type": requested_type,
                            "facts": result.get("evidence", []),
                            "workflow_steps": result.get("workflow_steps", [])}
            job.last_error = None
            if job.action == "retry_dispatch":
                job.status = "awaiting_approval"
            elif job.action == "wait":
                if job.attempts >= int(os.getenv("EXCEPTION_AGENT_MAX_CHECKS", "5")):
                    job.status = "completed"
                    job.action = "escalate"
                    job.reason = "No nearby agent found after repeated checks."
                else:
                    job.status = "waiting"
                    job.next_attempt_at = utc_now() + timedelta(
                        seconds=int(os.getenv("EXCEPTION_AGENT_RECHECK_SECONDS", "60")))
            else:
                job.status = "completed"
        except Exception as exc:
            job.last_error = type(exc).__name__
            logger.error("Investigation %s failed (%s)", job.id, type(exc).__name__)
            if job.attempts >= int(os.getenv("EXCEPTION_AGENT_MAX_ATTEMPTS", "5")):
                job.status = "failed"
            else:
                job.status = "pending"
                job.next_attempt_at = utc_now() + timedelta(seconds=min(2 ** job.attempts, 300))
        job.updated_at = utc_now()
        session.commit()


@app.task(name="workers.agent_tasks.process_investigations")
def process_investigations() -> int:
    with Session(engine) as session:
        ids = session.exec(select(AgentInvestigation.id).where(
            AgentInvestigation.status.in_(["pending", "waiting"]),
            AgentInvestigation.next_attempt_at <= utc_now(),
        ).order_by(AgentInvestigation.next_attempt_at).limit(50)).all()
    for investigation_id in ids:
        run_investigation(investigation_id)
    return len(ids)
