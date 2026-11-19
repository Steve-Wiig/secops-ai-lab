"""Authentication tests for tools/web_ui/server.py state-mutating routes.

These tests exercise FastAPI's TestClient against the real app object.
SOC_WEBUI_TOKEN must be set before the server module is imported because
WEBUI_TOKEN is read at import time.

Note: on the Windows host the FastAPI/httpx test-client dependencies are not
installed, so this file can be compiled but not executed here. Runtime
verification is deferred to the Linux VM.
"""

import importlib
import os

os.environ["SOC_WEBUI_TOKEN"] = "testtoken-123"
os.environ.setdefault("OPENROUTER_API_KEY", "test-key-12345")

from fastapi.testclient import TestClient  # noqa: E402
import tools.web_ui.server as server  # noqa: E402

client = TestClient(server.app)

TOKEN = "testtoken-123"
AUTH_HEADERS = {"Authorization": f"Bearer {TOKEN}"}
WRONG_HEADERS = {"Authorization": "Bearer wrongtoken"}

# (method, path, optional json body) for every state-mutating route.
MUTATING_ROUTES = [
    ("POST", "/api/pause", None),
    ("POST", "/api/backlog", {"file": "x.py", "task": "t"}),
    ("DELETE", "/api/backlog", None),
    ("POST", "/api/chat", {"message": "hi"}),
    ("POST", "/api/settings", {"fixes_per_pass": 1}),
    ("GET", "/api/logs/download", None),
]


def _request(method, path, headers=None, json_body=None):
    if method == "GET":
        return client.get(path, headers=headers)
    if method == "DELETE":
        return client.delete(path, headers=headers)
    return client.post(path, json=json_body, headers=headers)


class TestAuthWithTokenSet:
    def test_mutating_route_401_without_token(self):
        for method, path, body in MUTATING_ROUTES:
            r = _request(method, path, json_body=body)
            assert r.status_code == 401, f"{method} {path}: got {r.status_code}"

    def test_mutating_route_401_with_wrong_token(self):
        for method, path, body in MUTATING_ROUTES:
            r = _request(method, path, headers=WRONG_HEADERS, json_body=body)
            assert r.status_code == 401, f"{method} {path}: got {r.status_code}"

    def test_mutating_route_not_401_with_correct_token(self):
        for method, path, body in MUTATING_ROUTES:
            r = _request(method, path, headers=AUTH_HEADERS, json_body=body)
            assert r.status_code not in (401, 503), (
                f"{method} {path}: got {r.status_code} (body={r.text})"
            )

    def test_pause_toggle_with_correct_token(self):
        r = client.post("/api/pause", headers=AUTH_HEADERS)
        assert r.status_code not in (401, 503)
        assert r.json().get("paused") in (True, False)

    def test_backlog_write_with_correct_token(self):
        r = client.post("/api/backlog", headers=AUTH_HEADERS, json={"file": "x.py", "task": "t"})
        assert r.status_code not in (401, 503)
        assert r.json().get("status") == "success"

    def test_backlog_delete_with_correct_token(self):
        r = client.delete("/api/backlog", headers=AUTH_HEADERS)
        assert r.status_code not in (401, 503)

    def test_logs_download_with_correct_token(self):
        r = client.get("/api/logs/download", headers=AUTH_HEADERS)
        assert r.status_code not in (401, 503)


class TestFailClosedWhenTokenUnset:
    def test_mutating_routes_return_503_and_log_error(self, monkeypatch, caplog):
        monkeypatch.delenv("SOC_WEBUI_TOKEN", raising=False)
        importlib.reload(server)
        try:
            unauthed_client = TestClient(server.app)
            with caplog.at_level("ERROR", logger="web_ui.server"):
                for method, path, body in MUTATING_ROUTES:
                    r = _request_client(unauthed_client, method, path, json_body=body)
                    assert r.status_code == 503, f"{method} {path}: got {r.status_code}"
            assert any("SOC_WEBUI_TOKEN" in rec.getMessage() for rec in caplog.records)
        finally:
            os.environ["SOC_WEBUI_TOKEN"] = TOKEN
            importlib.reload(server)


def _request_client(client, method, path, headers=None, json_body=None):
    if method == "GET":
        return client.get(path, headers=headers)
    if method == "DELETE":
        return client.delete(path, headers=headers)
    return client.post(path, json=json_body, headers=headers)
