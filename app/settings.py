import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    jwt_secret: str
    origin: str
    log_path: str
    session_seconds: int = 1800
    training_mode: bool = False
    training_database_url: str = ""

    @classmethod
    def from_env(cls):
        s = cls(
            os.getenv("DATABASE_URL", ""),
            os.getenv("JWT_SECRET", ""),
            os.getenv("APP_ORIGIN", "https://web-server.lab.test"),
            os.getenv("APP_LOG_PATH", "/var/log/lab-app/auth.json"),
            training_mode=os.getenv("LAB_VULNERABILITIES", "0") == "1",
            training_database_url=os.getenv("TRAINING_DATABASE_URL", ""),
        )
        if len(s.jwt_secret) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters")
        if not s.origin.startswith("https://") or s.origin.endswith("/"):
            raise ValueError(
                "APP_ORIGIN must be an HTTPS origin, without trailing slash"
            )
        if s.training_mode and (
            not s.training_database_url or s.training_database_url == s.database_url
        ):
            raise ValueError(
                "Training mode requires a separate restricted database connection"
            )
        return s
