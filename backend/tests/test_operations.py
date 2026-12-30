
from fastapi.testclient import TestClient

from AI_agent import graph as graph_module
from AI_agent.node import choose_action
from app.main import app
from services.simulation import simulation_enabled
from workers.simulator import SimAgent, move


def test_simulation_requires_explicit_development_configuration(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SIMULATION_ENABLED", "true")
    monkeypatch.setenv("SIMULATION_SECRET", "a" * 32)
    assert not simulation_enabled()
    monkeypatch.setenv("APP_ENV", "development")
    assert simulation_enabled()
    monkeypatch.setenv("SIMULATION_SECRET", "")
    assert not simulation_enabled()


def test_simulator_moves_toward_target(monkeypatch):
    monkeypatch.setenv("SIMULATION_STEP_DEGREES", "0.004")
    agent = SimAgent(0, "+19990000001", "unused", 37.77, -122.42)
    target = {"lat": 37.78, "lng": -122.42}
    assert not move(agent, target)
    assert 37.77 < agent.lat < 37.78
    assert not move(agent, target)
    assert move(agent, target)
    assert agent.lat == target["lat"]


def test_exception_policy_requires_current_availability():
    state = {"shipment_status": "on_hold", "exception_type": "NO_AGENT_IN_RANGE",
             "hold_reason": "NO_AGENT_IN_RANGE", "active_assignment": False}
    assert choose_action({**state, "nearby_available": False})["action"] == "wait"
    assert choose_action({**state, "nearby_available": True})["action"] == "retry_dispatch"
    assert choose_action({**state, "nearby_available": True,
                          "active_assignment": True})["action"] == "escalate"


def test_langgraph_routes_loaded_evidence(monkeypatch):
    monkeypatch.setenv("EXCEPTION_AGENT_LLM_ENABLED", "false")
    monkeypatch.setattr(graph_module, "make_load_node", lambda _: lambda state: {
        "shipment_status": "on_hold", "hold_reason": "NO_AGENT_IN_RANGE",
        "exception_type": "NO_AGENT_IN_RANGE", "nearby_available": True,
        "active_assignment": False, "evidence": ["Agent available"],
    })
    graph = graph_module.build_graph(None)
    result = graph.invoke({"shipment_id": "example"})
    assert result["action"] == "retry_dispatch"
    assert result["evidence"] == ["Agent available"]


def test_dashboard_data_and_ai_routes_require_admin():
    client = TestClient(app)
    for path in ("/admin/ops/overview", "/admin/agent-investigations"):
        assert client.get(path).status_code == 401
    assert client.post("/admin/simulation/control", json={"action": "pause"}).status_code == 401
    assert client.get("/dashboard").status_code == 200
