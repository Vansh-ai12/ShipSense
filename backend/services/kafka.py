import json
import os

from kafka import KafkaProducer

_producer: KafkaProducer | None = None


def _get_producer() -> KafkaProducer:
    global _producer
    if _producer is None:
        _producer = KafkaProducer(
        bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP", "localhost:9094"),
        acks="all",
        retries=3,
        max_in_flight_requests_per_connection=1,   
        request_timeout_ms=int(os.getenv("KAFKA_REQUEST_TIMEOUT_MS", "5000")),
        api_version_auto_timeout_ms=int(os.getenv("KAFKA_CONNECT_TIMEOUT_MS", "5000")),
        max_block_ms=int(os.getenv("KAFKA_SEND_BLOCK_TIMEOUT_MS", "5000")),
        key_serializer=lambda k: k.encode("utf-8"),
        value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),  
    )
    return _producer


def publish_event(topic: str, key: str, value: dict, timeout: int = 10) -> None:
    # .get() waits for the broker's acknowledgement and raises if the send failed
    _get_producer().send(topic, key=key, value=value).get(timeout=timeout)
