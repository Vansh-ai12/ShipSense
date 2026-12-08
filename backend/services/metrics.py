from prometheus_client import Counter, Gauge

OUTBOX_EVENTS = Counter("shipsense_outbox_events_total", "Outbox event relay outcomes", ["outcome"])
OUTBOX_OLDEST_AGE = Gauge("shipsense_outbox_oldest_unpublished_age_seconds",
                          "Age of the oldest unpublished outbox event")
CONSUMER_EVENTS = Counter("shipsense_consumer_events_total", "Kafka consumer outcomes",
                          ["consumer", "outcome"])
OFFERS = Counter("shipsense_offers_total", "Agent offer outcomes", ["outcome"])
SHIPMENTS_BY_STATUS = Gauge("shipsense_shipments_by_status", "Shipments by lifecycle status", ["status"])
OTP_FAILURES = Counter("shipsense_otp_failures_total", "Rejected delivery OTP attempts")
