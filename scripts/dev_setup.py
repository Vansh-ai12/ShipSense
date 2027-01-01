"""Create a local development environment without overwriting existing secrets."""
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    destination = ROOT / ".env"
    if destination.exists():
        raise SystemExit(".env already exists. Keep it and configure the simulation variables manually.")
    values = {
        "POSTGRES_PASSWORD": secrets.token_hex(24),
        "JWT_SECRET": secrets.token_hex(32),
        "CODE_SECRET": secrets.token_hex(32),
        "SIMULATION_SECRET": secrets.token_hex(32),
        "ADMIN_EMAIL": "admin@shipsense.local",
        "ADMIN_PASSWORD": secrets.token_urlsafe(24),
        "SIMULATION_ENABLED": "true",
        "APP_ENV": "development",
        "OFFER_TIMEOUT_SECONDS": "20",
        "MAX_DISPATCH_ATTEMPTS": "3",
        "DISPATCH_BACKOFF_SECONDS": "5,10,15",
        "AGENT_OFFLINE_SECONDS": "30",
        "EXCEPTION_AGENT_RECHECK_SECONDS": "10",
        "RATE_LIMIT_LOGIN": "120/minute",
        "RATE_LIMIT_REGISTER": "240/minute",
        "RATE_LIMIT_OTP": "240/minute",
    }
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    result = []
    for line in lines:
        key = line.split("=", 1)[0]
        if key == "DATABASE_URL":
            line = ("DATABASE_URL=postgresql+psycopg://shipsense:"
                    + values["POSTGRES_PASSWORD"] + "@localhost:5432/shipsense")
        elif key in values:
            line = key + "=" + values.pop(key)
        result.append(line)
    result.extend(key + "=" + value for key, value in values.items())
    with destination.open("x", encoding="utf-8") as file:
        file.write("\n".join(result) + "\n")
    print("Created .env with random development secrets.")
    print("Admin email and password are stored in .env. Keep that file private.")


if __name__ == "__main__":
    main()
