import re

from fastapi import HTTPException, Request
from redis.exceptions import RedisError

from services.redis_client import redis_client


def parse_limit(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d+)\s*/\s*(second|minute|hour)s?\s*", value, re.IGNORECASE)
    if not match:
        raise ValueError("Rate limit must be formatted like 10/minute")
    amount = int(match.group(1))
    window = {"second": 1, "minute": 60, "hour": 3600}[match.group(2).lower()]
    return amount, window


def rate_limit(setting: str):
    def check(request: Request) -> None:
        import os
        amount, window = parse_limit(os.getenv(setting, "60/minute"))
        ip = request.client.host if request.client else "unknown"
        key = f"rate:{setting}:{ip}"
        try:
            count = int(redis_client.eval(
                "local count = redis.call('INCR', KEYS[1]); "
                "if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]); end; "
                "return count",
                1,
                key,
                window,
            ))
        except RedisError as exc:
            raise HTTPException(503, "Rate-limit service unavailable") from exc
        if count > amount:
            raise HTTPException(429, "Rate limit exceeded",
                                headers={"Retry-After": str(window)})
    return check
