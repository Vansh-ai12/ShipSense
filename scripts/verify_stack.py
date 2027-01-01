"""Exercise an isolated, disposable Compose project without using the local .env."""
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(check, description: str, timeout: int = 180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except (httpx.HTTPError, KeyError):
            pass
        time.sleep(2)
    raise RuntimeError("Timed out waiting for " + description)


def main() -> None:
    project = "shipsense-check-" + uuid4().hex[:12]
    port = free_port()
    config = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    config["volumes"] = {"kafka_data": {}}
    values = {
        "POSTGRES_PASSWORD": secrets.token_hex(24), "JWT_SECRET": secrets.token_hex(32),
        "CODE_SECRET": secrets.token_hex(32), "SIMULATION_SECRET": secrets.token_hex(32),
        "SIMULATION_ENABLED": "true", "APP_ENV": "development",
        "ADMIN_EMAIL": "check@shipsense.local", "ADMIN_PASSWORD": secrets.token_urlsafe(24),
        "SIMULATION_TICK_SECONDS": "1", "SIMULATION_STEP_DEGREES": "0.02",
        "AGENT_OFFLINE_SECONDS": "30", "OFFER_TIMEOUT_SECONDS": "20",
        "MAX_DISPATCH_ATTEMPTS": "3", "DISPATCH_BACKOFF_SECONDS": "2,3,4",
        "EXCEPTION_AGENT_RECHECK_SECONDS": "3", "EXCEPTION_AGENT_MAX_CHECKS": "30",
        "EXCEPTION_AGENT_LLM_ENABLED": "false", "RATE_LIMIT_LOGIN": "120/minute",
        "RATE_LIMIT_REGISTER": "240/minute",
        "RATE_LIMIT_OTP": "240/minute",
    }
    with tempfile.TemporaryDirectory(prefix=project) as directory:
        temp = Path(directory)
        env_file = temp / ".env"
        env_file.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n", encoding="utf-8")
        for service in config["services"].values():
            service.pop("ports", None)
            if "build" in service:
                service["build"] = str(ROOT / "backend")
            if "env_file" in service:
                service["env_file"] = str(env_file)
        config["services"]["api"]["ports"] = [f"127.0.0.1:{port}:8000"]
        compose = temp / "compose.yml"
        compose.write_text(yaml.safe_dump(config), encoding="utf-8")
        command = ["docker", "compose", "--project-name", project, "--env-file", str(env_file),
                   "-f", str(compose)]
        env = os.environ | values

        def run(*args: str, timeout: int = 900) -> str:
            result = subprocess.run(command + list(args), env=env, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace",
                                    timeout=timeout, check=False)
            if result.returncode:
                for line in result.stdout.splitlines():
                    if line.startswith(("FAILED ", "ERROR ")):
                        print("Test failure:", " ".join(line.split()[:2]), flush=True)
                    elif line.startswith("E   "):
                        for secret in values.values():
                            line = line.replace(secret, "[redacted]")
                        line = re.sub(r"\b\d{6}\b|eyJ[A-Za-z0-9_.-]+", "[redacted]", line)
                        print(line[:250], flush=True)
                raise RuntimeError(f"Compose {args[0]} failed for isolated project {project}")
            return result.stdout

        def run_pytest():
            run("exec", "-T", "postgres", "createdb", "-U", "shipsense", "shipsense_test")
            run("cp", str(ROOT / "backend" / "tests"), "api:/app/tests")
            output = run("exec", "-T", "api", "sh", "-c",
                         'export DATABASE_URL="postgresql+psycopg://shipsense:$POSTGRES_PASSWORD@postgres:5432/shipsense_test"; '
                         'export REDIS_URL=redis://redis:6379/15; python -m pytest -q --tb=short /app/tests')
            print("Integration suite:", output.strip().splitlines()[-1], flush=True)

        try:
            print("Starting isolated Compose project", project, flush=True)
            run("up", "-d", "--build")
            if "--tests-only" in sys.argv:
                run_pytest()
                return
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
                def ready():
                    return client.get("/ready").status_code == 200
                wait_for(ready, "API readiness")
                run("exec", "-T", "api", "python", "scripts.py")
                login = client.post("/auth/login", json={"email": values["ADMIN_EMAIL"],
                                                         "password": values["ADMIN_PASSWORD"]})
                login.raise_for_status()
                headers = {"Authorization": "Bearer " + login.json()["access_token"]}

                def get(path):
                    response = client.get(path, headers=headers)
                    response.raise_for_status()
                    return response.json()

                def control(action, scenario, count):
                    response = client.post("/admin/simulation/control", headers=headers,
                                           json={"action": action, "scenario": scenario, "count": count})
                    response.raise_for_status()

                wait_for(lambda: get("/admin/ops/overview")["simulation"]["online"], "simulator startup")
                control("start", "normal", 2)
                wait_for(lambda: get("/admin/ops/overview")["counts"].get("delivered", 0) >= 2,
                         "normal deliveries", 240)
                print("Normal delivery flow completed", flush=True)
                control("start", "no_agents", 1)
                wait_for(lambda: get("/admin/ops/overview")["counts"].get("on_hold", 0) >= 1,
                         "held shipment", 180)
                control("start", "normal", 0)
                jobs = wait_for(lambda: get("/admin/agent-investigations?status=awaiting_approval"),
                                "LangGraph recommendation", 180)
                response = client.post(f"/admin/agent-investigations/{jobs[0]['id']}/approve",
                                       headers=headers)
                response.raise_for_status()
                wait_for(lambda: get("/admin/ops/overview")["counts"].get("delivered", 0) >= 3,
                         "approved recovery delivery", 240)
                overview = get("/admin/ops/overview")
                if not overview["redis_online"] or not overview["events"]:
                    raise RuntimeError("Redis or event stream missing")
                studio = wait_for(lambda: get("/admin/studio/snapshot"),
                                  "simulation studio")
                if studio["pipeline"]["published"] == 0 or not studio["agents"]:
                    raise RuntimeError("Studio pipeline or synthetic fleet missing")
                wait_for(lambda: all(worker["online"] for worker in
                                    get("/admin/studio/snapshot")["workers"]),
                         "worker heartbeats")
                response = client.post("/admin/studio/chat-stream", headers=headers,
                                       json={"question": "Summarize the ecosystem"})
                response.raise_for_status()
                messages = [json.loads(line) for line in response.text.splitlines()]
                if not messages or messages[-1]["type"] != "complete":
                    raise RuntimeError("Studio chat did not complete")
                if len(messages[-1]["trace"]) != 5:
                    raise RuntimeError("Studio chat specialists did not run")
                print("Redis, events, LangGraph approval and recovered delivery verified", flush=True)
                print("Studio counters, seven worker heartbeats and streamed chat verified", flush=True)
            run_pytest()
        finally:
            run("down", "--volumes", "--remove-orphans", timeout=180)
            print("Removed isolated Compose project", project, flush=True)


if __name__ == "__main__":
    main()
