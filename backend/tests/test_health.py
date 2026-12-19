"""Day 1 & Day 3 基础质检员：确认门卫室欢迎页和心跳接口都能正常返回（使用隔离临时库）。"""

from pathlib import Path

from fastapi.testclient import TestClient

from harnessray.config import Settings
from harnessray.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(
        _env_file=None,
        db_path=str(tmp_path / "health_test.db"),
        allow_env_hot_reload=False,
    )
    return TestClient(create_app(settings))


def test_health_endpoint_returns_ok(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["service"] == "HarnessRay"
        assert data["mode"] == "xray-readonly"
        assert data["upstream_base_url"] == "https://api.deepseek.com"
        assert data["db_schema_version"] == 1
        assert data["db_journal_mode"] == "wal"


def test_home_page_renders_status_card(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "HarnessRay 门卫室已上岗" in response.text
        assert "https://api.deepseek.com" in response.text
