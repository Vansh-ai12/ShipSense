import hashlib
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from dotenv import load_dotenv
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session, select

from db.engine import get_session
from db.models import Client, DeliveryAgent, Role, User
from services.generator import hash_api_key

load_dotenv()

ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "1440"))
REFRESH_TOKEN_DAYS = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
_ph = PasswordHasher()

# Pre-computed Argon2 hash used to equalize login timing when a user is not found.
DUMMY_HASH = _ph.hash("shipsense-dummy-password-timing-pad")


def _get_secret_key() -> str:
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise RuntimeError("JWT_SECRET environment variable is not set")
    return secret


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(plain: str) -> str:
    return _ph.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, plain)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(
    subject: str,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=ACCESS_TOKEN_MINUTES))
    payload = {
        "sub": subject,
        "role": role,
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, _get_secret_key(), algorithm=ALGORITHM)


def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: Session = Depends(get_session),
) -> User:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            _get_secret_key(),
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
        user_id = UUID(str(payload["sub"]))
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise credentials_exc

    user = session.get(User, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return user


def require_roles(*allowed: Role):
    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not enough permissions",
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is disabled",
            )
        return user

    return checker


agent_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/agents/login")


def get_current_agent(
    token: str = Depends(agent_oauth2_scheme),
    session: Session = Depends(get_session),
) -> DeliveryAgent:
    try:
        payload = jwt.decode(token, _get_secret_key(), algorithms=[ALGORITHM],
                             options={"require": ["exp", "sub", "role"]})
        if payload["role"] != Role.DELIVERY_AGENT.value:
            raise ValueError("wrong token role")
        agent_id = UUID(str(payload["sub"]))
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid or expired agent token",
                            headers={"WWW-Authenticate": "Bearer"})
    agent = session.get(DeliveryAgent, agent_id)
    if not agent or not agent.is_active:
        raise HTTPException(status_code=401, detail="Agent account is unavailable",
                            headers={"WWW-Authenticate": "Bearer"})
    return agent


def get_current_client(
    api_key: str = Header(..., alias="X-API-Key"),
    session: Session = Depends(get_session),
) -> Client:
    key_hash = hash_api_key(api_key)
    client = session.exec(
        select(Client).where(Client.api_key_hash == key_hash)
    ).first()

    if not client:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )
    if not client.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Client account is inactive",
        )
    return client


def get_client_or_admin(
    api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    session: Session = Depends(get_session),
) -> tuple[Client | None, User | None]:
    if api_key:
        client = session.exec(select(Client).where(Client.api_key_hash == hash_api_key(api_key))).first()
        if client and client.is_active:
            return client, None
        raise HTTPException(401, "Invalid API key")
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        try:
            payload = jwt.decode(token, _get_secret_key(), algorithms=[ALGORITHM],
                                 options={"require": ["exp", "sub"]})
            user_id = UUID(str(payload["sub"]))
        except (jwt.InvalidTokenError, ValueError, TypeError):
            raise HTTPException(401, "Invalid or expired token")
        user = session.get(User, user_id)
        if user and user.is_active and user.role == Role.ADMIN:
            return None, user
        raise HTTPException(403, "Admin access required")
    raise HTTPException(401, "Client API key or admin bearer token required")
