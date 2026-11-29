import os
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Header, status
from fastapi.security import OAuth2PasswordBearer
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from services.generator import hash_api_key
from db.models import Client,   User
from db.engine import get_session
from dotenv import load_dotenv
from db.models import Role

import hashlib

from sqlmodel import Session , select

load_dotenv()   
SECRET_KEY = os.getenv("JWT_SECRET")
ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = 1440 
REFRESH_TOKEN_DAYS = 7

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def hash_password(plain: str) -> str:
    _ph = PasswordHasher()
    return _ph.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    _ph = PasswordHasher()
    try:
        return _ph.verify(hashed, plain)
    except (VerifyMismatchError, InvalidHashError):
        return False




def get_current_user(token: str = Depends(oauth2_scheme) , session:Session = Depends(get_session)) -> User:
    try:
        payload = jwt.decode(
            token, SECRET_KEY, algorithms=[ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.InvalidTokenError:             
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user= session.get(User, payload["sub"])
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return user


def require_roles(*allowed: Role):
    def checker(
        user: User = Depends(get_current_user)
    ) -> User:

        if user.role not in allowed:
            raise HTTPException(
                status_code=403,
                detail="Not enough permissions"
            )

        if not user.is_active:
            raise HTTPException(
                status_code=403,
                detail="Account is disabled"
            )

        return user

    return checker



def get_current_client(
    api_key: str = Header(..., alias="X-API-Key"),
    session: Session = Depends(get_session)
):
    key_hash = hash_api_key(api_key)

    client = session.exec(
        select(Client).where(
            Client.api_key_hash == key_hash
        )
    ).first()

    if not client:
        raise HTTPException(
            status_code=401,
            detail="Invalid API key"
        )

    if not client.is_active:
        raise HTTPException(
            status_code=403,
            detail="Client account is inactive"
        )

    return client