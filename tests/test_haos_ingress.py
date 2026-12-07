"""Tests for Home Assistant Ingress middleware and /ui/perception/feed proxy."""

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_state_dir = Path(tempfile.mkdtemp(prefix="dotty-ingress-test-state-"))
os.environ.setdefault("DOTTY_KID_MODE_STATE", str(_state_dir / "kid-mode"))
os.environ.setdefault("DOTTY_SMART_MODE_STATE", str(_state_dir / "smart-mode"))

_spec = importlib.util.spec_from_file_location("bridge_ingress_test_app", _REPO_ROOT / "bridge.py")
assert _spec is not None and _spec.loader is not None
_bridge_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_bridge_mod)

client = TestClient(_bridge_mod.app, raise_server_exceptions=True)


def test_root_redirects_to_ui_standalone():
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/ui"


def test_root_redirect_rewritten_under_ingress():
    r = client.get(
        "/",
        headers={"X-Ingress-Path": "/api/hassio_ingress/abc123"},
        follow_redirects=False,
    )
    assert r.status_code == 307
    assert r.headers["location"] == "/api/hassio_ingress/abc123/ui"


def test_dashboard_html_rewritten_under_ingress():
    prefix = "/api/hassio_ingress/tok_42"
    r = client.get("/ui", headers={"X-Ingress-Path": prefix})
    assert r.status_code == 200
    body = r.text
    assert f'src="{prefix}/ui/static/htmx.min.js"' in body
    assert f'href="{prefix}/ui/static/tailwind.min.css"' in body
    assert f'hx-get="{prefix}/ui/perception"' in body
    assert f"new EventSource('{prefix}/ui/perception/feed')" in body
    assert "new EventSource('/api/perception/feed')" not in body


def test_dashboard_trailing_slash_returns_200_without_redirect():
    prefix = "/api/hassio_ingress/tok_slash"
    r = client.get("/ui/", headers={"X-Ingress-Path": prefix}, follow_redirects=False)
    assert r.status_code == 200
    assert f'src="{prefix}/ui/static/htmx.min.js"' in r.text


def test_double_leading_slash_normalized():
    import asyncio

    sent = []
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "//ui",
        "raw_path": b"//ui",
        "query_string": b"",
        "headers": [(b"host", b"127.0.0.1:8081"), (b"x-ingress-path", b"/api/hassio_ingress/abc")],
        "client": ("172.30.32.2", 12345),
        "server": ("127.0.0.1", 8081),
    }

    async def recv():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        sent.append(msg)

    asyncio.run(_bridge_mod.app(scope, recv, send))
    assert sent[0]["status"] == 200


def test_dashboard_html_untouched_without_ingress():
    r = client.get("/ui")
    assert r.status_code == 200
    body = r.text
    assert 'src="/ui/static/htmx.min.js"' in body
    assert "new EventSource('/ui/perception/feed')" in body


def test_manifest_json_rewrites_start_url_scope_and_icons():
    prefix = "/api/hassio_ingress/tok_99"
    r = client.get("/ui/manifest.json", headers={"X-Ingress-Path": prefix})
    assert r.status_code == 200
    data = r.json()
    assert data["start_url"] == f"{prefix}/ui"
    assert data["scope"] == f"{prefix}/ui"
    assert all(icon["src"].startswith(f"{prefix}/ui/") for icon in data["icons"])


def test_malicious_ingress_paths_rejected():
    for bad in ("//evil.com", "//evil-host", "///evil", '/ui" onclick="x', "/a/../b"):
        r = client.get("/", headers={"X-Ingress-Path": bad}, follow_redirects=False)
        assert r.status_code == 307
        assert r.headers["location"] == "/ui", f"failed to reject {bad!r}"


def test_trusted_ingress_proxy_enforced_when_configured(monkeypatch):
    monkeypatch.setenv("DOTTY_TRUSTED_INGRESS_PROXY", "172.30.32.2")
    # TestClient uses 'testclient' as client host, which is not 172.30.32.2
    r = client.get(
        "/",
        headers={"X-Ingress-Path": "/api/hassio_ingress/abc123"},
        follow_redirects=False,
    )
    assert r.status_code == 307
    assert r.headers["location"] == "/ui"

    # Allowing testclient enables rewriting
    monkeypatch.setenv("DOTTY_TRUSTED_INGRESS_PROXY", "172.30.32.2,testclient")
    r2 = client.get(
        "/",
        headers={"X-Ingress-Path": "/api/hassio_ingress/abc123"},
        follow_redirects=False,
    )
    assert r2.status_code == 307
    assert r2.headers["location"] == "/api/hassio_ingress/abc123/ui"


def test_csrf_post_succeeds_under_ingress():
    fresh = TestClient(_bridge_mod.app, raise_server_exceptions=True)
    prefix = "/api/hassio_ingress/tok_csrf"
    get_resp = fresh.get("/ui", headers={"X-Ingress-Path": prefix})
    assert get_resp.status_code == 200
    csrf_cookie = get_resp.cookies.get("dotty_csrf")
    assert csrf_cookie
    raw_token = csrf_cookie.split(".", 1)[0]

    post_resp = fresh.post(
        "/ui/actions/mood",
        headers={
            "X-Ingress-Path": prefix,
            "X-CSRF-Token": raw_token,
        },
        data={"mood": "happy"},
    )
    assert post_resp.status_code != 403
