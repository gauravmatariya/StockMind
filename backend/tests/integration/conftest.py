"""Isolated integration test fixtures (never touches production stockmind-db)."""

from __future__ import annotations

import os
import sys
import time
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

_BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.auth.jwt import TokenClaims, verify_bearer_token  # noqa: E402
from app.core.config import clear_settings_cache  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_engine, get_session_factory, reset_db_engine  # noqa: E402
from app.main import create_app  # noqa: E402


class ActorHeaderAuth:
    """Test helper mapping `X-Test-User` header into verified `TokenClaims`."""

    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {}

    def register(
        self,
        key: str,
        *,
        email: str,
        full_name: str = "Test User",
        iat: int | None = None,
    ) -> uuid.UUID:
        issued_at = iat if iat is not None else int(time.time()) - 60
        uid = uuid.uuid5(uuid.NAMESPACE_DNS, f"stockmind-test-{key}")
        self.users[key] = {
            "sub": uid,
            "email": email,
            "full_name": full_name,
            "iat": issued_at,
            "exp": issued_at + 3600,
        }
        return uid

    def dependency(self):
        from fastapi import Header

        def _override(
            x_test_user: str | None = Header(default=None, alias="X-Test-User"),
            x_test_iat: int | None = Header(default=None, alias="X-Test-Iat"),
        ) -> TokenClaims:
            from app.core.errors import AppError

            if not x_test_user or x_test_user not in self.users:
                raise AppError(401, "UNAUTHORIZED", "Missing or invalid test auth header.")
            info = self.users[x_test_user]
            iat = x_test_iat if x_test_iat is not None else info["iat"]
            return TokenClaims(
                sub=info["sub"],
                email=info["email"],
                full_name=info["full_name"],
                iat=iat,
                exp=iat + 3600,
            )

        return _override


@pytest.fixture()
def isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[dict[str, Any], None, None]:
    """Provide an isolated FastAPI TestClient backed by a fresh per-test SQLite DB."""
    db_file = tmp_path / "integration_test.db"
    export_dir = tmp_path / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("TEST_DATABASE_URL", f"sqlite+pysqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("EXPORT_LOCAL_DIR", str(export_dir))
    monkeypatch.delenv("SHOPIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SHOPIFY_CLIENT_SECRET", raising=False)
    clear_settings_cache()
    reset_db_engine()

    engine = get_engine()
    Base.metadata.create_all(engine)

    auth_helper = ActorHeaderAuth()
    auth_helper.register("owner", email="owner@kaveri.in", full_name="Aarav Owner")
    auth_helper.register("planner", email="planner@kaveri.in", full_name="Diya Planner")
    auth_helper.register("approver", email="approver@kaveri.in", full_name="Kabir Approver")
    auth_helper.register("viewer", email="viewer@kaveri.in", full_name="Meera Viewer")
    auth_helper.register("outsider", email="outsider@other.in", full_name="Rohan Outsider")

    app = create_app()
    app.dependency_overrides[verify_bearer_token] = auth_helper.dependency()

    with TestClient(app) as client:
        yield {
            "app": app,
            "client": client,
            "auth": auth_helper,
            "session_factory": get_session_factory(),
            "db_file": db_file,
            "tmp_path": tmp_path,
        }

    app.dependency_overrides.clear()
    reset_db_engine()
    clear_settings_cache()
    os.environ.pop("TEST_DATABASE_URL", None)
