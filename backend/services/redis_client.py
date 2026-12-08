import os

import redis

redis_client = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    decode_responses=True,   # agent ids come back as str, not bytes
    socket_connect_timeout=float(os.getenv("REDIS_CONNECT_TIMEOUT", "2")),
    socket_timeout=float(os.getenv("REDIS_TIMEOUT", "3")),
    health_check_interval=30,
)
