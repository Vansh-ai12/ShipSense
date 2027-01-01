from typing import TypedDict


class InvestigationState(TypedDict, total=False):
    event_id: str
    event_type: str
    shipment_id: str
    exception_id: str
    exception_type: str
    shipment_status: str
    hold_reason: str
    dispatch_attempts: int
    nearby_available: bool
    active_assignment: bool
    evidence: list[str]
    action: str
    reason: str
    workflow_steps: list[dict[str, str]]
