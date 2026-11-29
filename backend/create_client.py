from dotenv import load_dotenv
load_dotenv()

from sqlmodel import Session
from db.engine import engine
from db.models import Client
from services.generator import hash_api_key, generate_api_key

key = generate_api_key()
with Session(engine) as session:
    session.add(Client(client_name="TestShop", api_key_hash=hash_api_key(key),
                       api_key_prefix=key[:8]))
    session.commit()
print("API key (shown once):", key)