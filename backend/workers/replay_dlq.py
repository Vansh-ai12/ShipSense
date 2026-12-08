import argparse
import json
import os

from kafka import KafkaConsumer

from services.kafka import publish_event


def replay(topic: str, limit: int = 100) -> int:
    consumer = KafkaConsumer(
        topic,
        bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP", "localhost:9094"),
        group_id=f"dlq-replay-{topic}", enable_auto_commit=False,
        auto_offset_reset="earliest", consumer_timeout_ms=1000,
        request_timeout_ms=5000, api_version_auto_timeout_ms=5000,
    )
    count = 0
    try:
        for message in consumer:
            envelope = json.loads(message.value)
            original_topic = envelope["original_topic"]
            original_value = json.loads(envelope["original"])
            key = message.key.decode() if message.key else "unknown"
            publish_event(original_topic, key=key, value=original_value, timeout=5)
            consumer.commit()
            count += 1
            if count >= limit:
                break
    finally:
        consumer.close()
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay DLQ messages to their original topic")
    parser.add_argument("topic", help="Dead-letter topic, such as shipment-events.dlq")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    print(f"Replayed {replay(args.topic, args.limit)} messages")


if __name__ == "__main__":
    main()
