import os

from dotenv import load_dotenv
from sqlmodel import Session, select

from db.engine import engine
from db.models import DeliveryAgent, Role, User
from services.auth import hash_password

load_dotenv()

with Session(engine) as session:
    email = os.getenv("ADMIN_EMAIL")
    password = os.getenv("ADMIN_PASSWORD")
    if email and password:
        email = email.strip().lower()
        user = session.exec(select(User).where(User.email == email)).first()
        if user is None:
            session.add(User(name=os.getenv("ADMIN_NAME", "ShipSense Admin"), email=email,
                             password=hash_password(password), role=Role.ADMIN, is_active=True))
            session.commit()
            print("admin created")
        else:
            print("admin already exists")

    agent_phone = os.getenv("AGENT_PHONE")
    agent_password = os.getenv("AGENT_PASSWORD")
    agent_name = os.getenv("AGENT_NAME")
    if agent_phone and agent_password and agent_name:
        agent = session.exec(select(DeliveryAgent).where(
            DeliveryAgent.phone == agent_phone)).first()
        if agent is None:
            session.add(DeliveryAgent(name=agent_name, phone=agent_phone,
                                      password_hash=hash_password(agent_password), is_active=True))
            session.commit()
            print("agent created")
        else:
            if not agent.password_hash:
                agent.password_hash = hash_password(agent_password)
                agent.is_active = True
                session.commit()
                print("existing agent credentials initialized")
            else:
                print("agent already exists")
