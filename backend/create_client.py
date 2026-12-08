import os

from dotenv import load_dotenv
from sqlmodel import Session, select

from db.engine import engine
from db.models import Client
from services.generator import hash_api_key

load_dotenv()

name = os.getenv("CLIENT_NAME")
api_key = os.getenv("CLIENT_API_KEY")
if not name or not api_key:
    raise RuntimeError("Set CLIENT_NAME and CLIENT_API_KEY in the environment before seeding")

with Session(engine) as session:
    client = session.exec(select(Client).where(Client.client_name == name)).first()
    if client is None:
        session.add(Client(client_name=name, api_key_hash=hash_api_key(api_key),
                           api_key_prefix=api_key[:8], is_active=True))
        session.commit()
        print("client created; API key remains in the configured secret source")
    else:
        print("client already exists")
