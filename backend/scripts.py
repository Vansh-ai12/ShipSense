from dotenv import load_dotenv
load_dotenv()

from sqlmodel import Session, select
from db.engine import engine
from db.models import User, Role
from services.auth import hash_password

with Session(engine) as session:
    email = "admin@shipsense.com"
    if session.exec(select(User).where(User.email == email)).first():
        print("admin already exists")
    else:
        session.add(User(name="ShipSense Admin", email=email,
                         password=hash_password("choose-a-password"),
                         role=Role.ADMIN, is_active=True))
        session.commit()
        print("admin created")