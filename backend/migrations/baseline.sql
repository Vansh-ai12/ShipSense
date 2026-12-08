CREATE TYPE agentstatus AS ENUM ('AVAILABLE', 'ASSIGNED', 'ON_DELIVERY', 'OFFLINE', 'BUSY');

CREATE TABLE client (
	id UUID NOT NULL, 
	client_name VARCHAR NOT NULL, 
	api_key_hash VARCHAR NOT NULL, 
	api_key_prefix VARCHAR NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE UNIQUE INDEX ix_client_api_key_hash ON client (api_key_hash);
CREATE UNIQUE INDEX ix_client_client_name ON client (client_name);

CREATE TABLE "user" (
	id UUID NOT NULL, 
	name VARCHAR NOT NULL, 
	email VARCHAR NOT NULL, 
	password VARCHAR NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (email)
)

;

CREATE TABLE outboxevent (
	id UUID NOT NULL, 
	topic VARCHAR NOT NULL, 
	key VARCHAR NOT NULL, 
	payload JSONB NOT NULL, 
	attempts INTEGER NOT NULL, 
	last_error VARCHAR, 
	next_attempt_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE INDEX ix_outbox_pending ON outboxevent (next_attempt_at) WHERE published_at IS NULL;

CREATE TABLE deliveryagent (
	id UUID NOT NULL, 
	carrier_type VARCHAR(20) NOT NULL, 
	name VARCHAR NOT NULL, 
	phone VARCHAR NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
)

;

CREATE TABLE processedevent (
	event_id UUID NOT NULL, 
	consumer VARCHAR NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (event_id, consumer)
)

;

CREATE TABLE "order" (
	id UUID NOT NULL, 
	external_order_id VARCHAR NOT NULL, 
	order_name VARCHAR NOT NULL, 
	price FLOAT NOT NULL, 
	quantity INTEGER NOT NULL, 
	client_id UUID NOT NULL, 
	has_cancelled BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_order_client_external UNIQUE (client_id, external_order_id), 
	FOREIGN KEY(client_id) REFERENCES client (id)
)

;
CREATE INDEX ix_order_client_id ON "order" (client_id);
CREATE INDEX ix_order_external_order_id ON "order" (external_order_id);

CREATE TABLE shipment (
	id UUID NOT NULL, 
	order_id UUID NOT NULL, 
	pickup_address VARCHAR NOT NULL, 
	pickup_lat FLOAT NOT NULL, 
	pickup_lng FLOAT NOT NULL, 
	delivery_address VARCHAR NOT NULL, 
	delivery_lat FLOAT NOT NULL, 
	delivery_lng FLOAT NOT NULL, 
	status VARCHAR(30) NOT NULL, 
	estimated_delivery TIMESTAMP WITH TIME ZONE, 
	recipient_name VARCHAR, 
	recipient_phone VARCHAR, 
	delivery_code_hash VARCHAR, 
	code_attempts INTEGER NOT NULL, 
	delivery_attempts INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(order_id) REFERENCES "order" (id)
)

;
CREATE INDEX ix_shipment_status ON shipment (status);
CREATE UNIQUE INDEX ix_shipment_order_id ON shipment (order_id);

CREATE TABLE shipmentassignment (
	id UUID NOT NULL, 
	shipment_id UUID NOT NULL, 
	agent_id UUID NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	offered_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	responded_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(shipment_id) REFERENCES shipment (id), 
	FOREIGN KEY(agent_id) REFERENCES deliveryagent (id)
)

;
CREATE INDEX ix_shipmentassignment_agent_id ON shipmentassignment (agent_id);
CREATE INDEX ix_shipmentassignment_shipment_id ON shipmentassignment (shipment_id);
CREATE UNIQUE INDEX uq_one_open_offer ON shipmentassignment (shipment_id) WHERE status IN ('offered','accepted');

CREATE TABLE track (
	id UUID NOT NULL, 
	shipment_id UUID NOT NULL, 
	status VARCHAR(30) NOT NULL, 
	location VARCHAR, 
	note VARCHAR, 
	agent_id UUID, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(shipment_id) REFERENCES shipment (id), 
	FOREIGN KEY(agent_id) REFERENCES deliveryagent (id)
)

;
CREATE INDEX ix_track_shipment_id ON track (shipment_id);

CREATE TABLE agentavailability (
	id UUID NOT NULL, 
	agent_id UUID NOT NULL, 
	status agentstatus NOT NULL, 
	current_shipment_id UUID, 
	last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (agent_id), 
	FOREIGN KEY(agent_id) REFERENCES deliveryagent (id), 
	FOREIGN KEY(current_shipment_id) REFERENCES shipment (id)
)

;
