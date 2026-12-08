from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session, select

from db.engine import get_session
from db.models import Role, User
from db.schema import UserLogin
from services.auth import DUMMY_HASH, create_access_token, verify_password
from services.rate_limit import rate_limit

router = APIRouter()


@router.post("/login")
def login(
    data: UserLogin,
    _rate_limit: None = Depends(rate_limit("RATE_LIMIT_LOGIN")),
    session: Session = Depends(get_session),
):
    email = data.email.strip().lower()

    user = session.exec(
        select(User).where(User.email == email)
    ).first()

    password_ok = verify_password(
        data.password,
        user.password if user else DUMMY_HASH,
    )

    if user is None or not password_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )

    if user.role != Role.ADMIN or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )

    access_token = create_access_token(
        str(user.id),
        user.role.value,
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
    }
