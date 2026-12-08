import logging
import os
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from redis.exceptions import RedisError
from sqlalchemy import update
from sqlmodel import Session, select

from db.engine import get_session
from db.models import AgentAvailability, AgentStatus, DeliveryAgent, Role, utc_now
from db.schema import AgentLogin, AgentPing
from services.auth import (
    DUMMY_HASH,
    create_access_token,
    get_current_agent,
    verify_password,
)
from services.rate_limit import rate_limit
from services.redis_client import redis_client as redis

router = APIRouter()
logger = logging.getLogger(__name__)



@router.post("/agents/login")
def agent_login(data: AgentLogin, _rate_limit: None = Depends(rate_limit("RATE_LIMIT_LOGIN")),
                session: Session = Depends(get_session)):
    agent = session.exec(select(DeliveryAgent).where(DeliveryAgent.phone == data.phone)).first()
    if not agent or not agent.is_active or not verify_password(
        data.password, agent.password_hash or DUMMY_HASH
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Incorrect phone or password")
    return {"access_token": create_access_token(
                str(agent.id), Role.DELIVERY_AGENT.value,
                timedelta(minutes=int(os.getenv("AGENT_TOKEN_MINUTES", "1440")))),
            "token_type": "bearer"}


@router.post("/agents/ping")
def ping(data: AgentPing, agent: DeliveryAgent = Depends(get_current_agent),
         session: Session = Depends(get_session)):
    try:
        redis.ping()
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Location service unavailable") from exc

    avail = session.exec(
        select(AgentAvailability).where(AgentAvailability.agent_id == agent.id)
    ).first()
    if not avail:
        avail = AgentAvailability(agent_id=agent.id, status=AgentStatus.AVAILABLE,
                                  last_seen_at=utc_now())
        session.add(avail)
    elif avail.status == AgentStatus.OFFLINE and avail.current_shipment_id is None:
        session.execute(update(AgentAvailability).where(
            AgentAvailability.agent_id == agent.id,
            AgentAvailability.status == AgentStatus.OFFLINE,
        ).values(status=AgentStatus.AVAILABLE, updated_at=utc_now()))
        session.refresh(avail)

    avail.last_seen_at = utc_now()
    avail.updated_at = utc_now()
    avail.latitude, avail.longitude = data.lat, data.lng
    session.commit()

    # only free agents are searchable; a busy agent's ping must not put them back
    if avail.status == AgentStatus.AVAILABLE and avail.current_shipment_id is None:
        try:
            redis.geoadd("agents:available", (data.lng, data.lat, str(agent.id)))
        except RedisError as exc:
            logger.warning("Redis unavailable while recording agent location")
            raise HTTPException(status_code=503, detail="Location service unavailable") from exc
    return {"status": avail.status}
