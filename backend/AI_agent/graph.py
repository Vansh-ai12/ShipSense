from langgraph.graph import END, START, StateGraph
from sqlmodel import Session

from AI_agent.node import choose_action, explain_decision, make_load_node
from AI_agent.state import InvestigationState


def tracked(name, handler, summary):
    def run(state: InvestigationState) -> dict:
        result = handler(state)
        return {**result, "workflow_steps": [
            *state.get("workflow_steps", []), {"node": name, "summary": summary},
        ]}
    return run


def route_decision(state: InvestigationState) -> str:
    return "explain" if state.get("action") in {"retry_dispatch", "escalate"} else "finish"


def build_graph(session: Session):
    builder = StateGraph(InvestigationState)
    builder.add_node("load_shipment", tracked("load_shipment", make_load_node(session),
                                            "Read shipment, exception and nearby-agent data."))
    builder.add_node("choose_action", tracked("choose_action", choose_action,
                                            "Applied the dispatch recovery policy."))
    builder.add_node("explain_decision", tracked("explain_decision", explain_decision,
                                               "Prepared the recommendation explanation."))
    builder.add_edge(START, "load_shipment")
    builder.add_edge("load_shipment", "choose_action")
    builder.add_conditional_edges("choose_action", route_decision,
                                  {"explain": "explain_decision", "finish": END})
    builder.add_edge("explain_decision", END)
    return builder.compile()
