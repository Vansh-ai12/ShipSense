import hashlib
import hmac
import os
import secrets

from dotenv import load_dotenv

load_dotenv()


def _get_code_secret() -> str:
    secret = os.getenv("CODE_SECRET")
    if not secret:
        raise RuntimeError("CODE_SECRET environment variable is not set")
    return secret


def new_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def hash_code(code: str, shipment_id: str) -> str:
    return hmac.new(
        _get_code_secret().encode(),
        f"{shipment_id}:{code}".encode(),
        hashlib.sha256,
    ).hexdigest()


def verify_code(code: str, shipment_id: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_code(code, shipment_id), stored_hash)


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()


def generate_api_key() -> str:
    return "ss_" + secrets.token_urlsafe(32)
