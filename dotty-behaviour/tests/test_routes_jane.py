"""TestClient coverage for /api/jane/* routes.

All routes are tested against the live FastAPI app with a fake
XiaozhiAdminClient. PerceptionState is set up inside the TestClient
context because the lifespan creates a fresh instance on enter.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from main import app


def _make_fake_xiaozhi() -> AsyncMock:
    f = AsyncMock()
    f.list_devices = AsyncMock(return_value=["dev-1"])
    f.say = AsyncMock(return_value=True)
    f.abort = AsyncMock(return_value=True)
    f.take_photo = AsyncMock(return_value=True)
    f.set_head_angles = AsyncMock(return_value=True)
    f.set_state = AsyncMock(return_value=True)
    f.play_asset = AsyncMock(return_value=True)
    return f


def _fresh_state() -> object:
    """Return the lifespan-created PerceptionState (TestClient overwrites
    app.state.perception on enter)."""
    return app.state.perception


# ── POST /api/jane/control ──────────────────────────────────────


def test_control_say() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "say", "text": "Hello"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Hello"}
    fake.say.assert_awaited_once_with("dev-1", "Hello")


def test_control_say_no_text() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "say"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "data": "No text provided for say action."}
    fake.say.assert_not_awaited()


def test_control_take_photo() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            state = _fresh_state()
            state.vision_cache["dev-1"] = {"ts_wall": 100.0, "description": "I see a desk with a laptop"}
            resp = client.post("/api/jane/control", json={"action": "take_photo", "fresh": True})

    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert "laptop" in data["data"]
    fake.take_photo.assert_awaited_once_with("dev-1", "Look around")


def test_control_take_photo_no_cache() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "take_photo"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Dotty's camera is not available right now."}


def test_control_abort() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "abort"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Aborted"}
    fake.abort.assert_awaited_once_with("dev-1")


def test_control_aim() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "aim", "yaw_deg": 30, "pitch_deg": -10})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Aimed at yaw=30, pitch=-10"}
    fake.set_head_angles.assert_awaited_once_with("dev-1", 30, -10, speed=30)


def test_control_get_state() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            state = _fresh_state()
            state.vision_cache["dev-1"] = {"ts_wall": 100.0, "description": "A quiet room"}
            resp = client.post("/api/jane/control", json={"action": "get_state"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert "quiet" in data["data"]


def test_control_dance() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "dance"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Dotty started dancing."}
    fake.set_state.assert_awaited_once_with("dev-1", "dance")


def test_control_play_asset() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "play_asset", "asset": "/test.wav"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Playing asset /test.wav."}
    fake.play_asset.assert_awaited_once_with("dev-1", "/test.wav")


def test_control_play_asset_missing_path() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "play_asset"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "data": "No asset path provided."}


def test_control_unknown_action() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "fly"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "data": "Unknown action: fly"}


def test_control_no_device() -> None:
    fake = _make_fake_xiaozhi()
    fake.list_devices = AsyncMock(return_value=[])
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/control", json={"action": "say", "text": "Hi"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "data": "Dotty is not configured."}


# ── Kid mode gate ────────────────────────────────────────────────


def test_control_kid_mode_blocks_say() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            app.state.kid_mode = True
            resp = client.post("/api/jane/control", json={"action": "say", "text": "Sing a song"})
            app.state.kid_mode = False

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "data": "Kid mode is active — Dotty can't say right now."}
    fake.say.assert_not_awaited()


def test_control_kid_mode_allows_get_state() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            app.state.kid_mode = True
            state = _fresh_state()
            state.vision_cache["dev-1"] = {"ts_wall": 100.0, "description": "A quiet room"}
            resp = client.post("/api/jane/control", json={"action": "get_state"})
            app.state.kid_mode = False

    assert resp.status_code == 200
    assert resp.json()["ok"] is True


# ── POST /api/jane/thinking ─────────────────────────────────────


def test_thinking_on() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/thinking", json={"active": True})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Thinking=on"}
    fake.set_state.assert_awaited_once_with("dev-1", "story_time")


def test_thinking_off() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/thinking", json={"active": False})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Thinking=off"}
    fake.set_state.assert_awaited_once_with("dev-1", "idle")


def test_thinking_no_device() -> None:
    fake = _make_fake_xiaozhi()
    fake.list_devices = AsyncMock(return_value=[])
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.post("/api/jane/thinking", json={"active": True})

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "data": "Dotty is not configured."}


# ── GET /api/jane/state ─────────────────────────────────────────


def test_state_with_data() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            state = _fresh_state()
            state.vision_cache["dev-1"] = {"ts_wall": 200.0, "description": "I see a sunny window"}
            state.audio_cache["dev-1"] = {"ts_wall": 200.0, "text": "Birds chirping"}
            resp = client.get("/api/jane/state")

    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert "sunny" in data["data"]
    assert "birds" in data["data"].lower()


def test_state_no_data() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            resp = client.get("/api/jane/state")

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "No perception data available."}


def test_state_fresh_triggers_photo() -> None:
    fake = _make_fake_xiaozhi()
    with patch("routes.jane.XiaozhiAdminClient", return_value=fake):
        with TestClient(app) as client:
            state = _fresh_state()
            state.vision_cache["dev-1"] = {"ts_wall": 200.0, "description": "Refreshed view"}
            resp = client.get("/api/jane/state", params={"fresh": "true"})

    assert resp.status_code == 200
    fake.take_photo.assert_awaited_once_with("dev-1", "Look around")


# ── GET /api/jane/touch ─────────────────────────────────────────


def test_touch_get_when_set() -> None:
    with TestClient(app) as client:
        state = _fresh_state()
        state.touch_percept = "Someone stroked my head"
        resp = client.get("/api/jane/touch")

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "Someone stroked my head"}


def test_touch_get_when_empty() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/jane/touch")

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": None}


# ── POST /api/jane/touch ────────────────────────────────────────


def test_touch_post_stores_percept() -> None:
    with TestClient(app) as client:
        state = _fresh_state()
        resp = client.post("/api/jane/touch", json={"text": "A gentle tap"})

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "data": "A gentle tap"}
    assert state.touch_percept == "A gentle tap"


# ── GET/POST /api/jane/touch round-trip ─────────────────────────


def test_touch_roundtrip() -> None:
    with TestClient(app) as client:
        state = _fresh_state()
        resp = client.post("/api/jane/touch", json={"text": "petted"})
        assert resp.status_code == 200
        resp = client.get("/api/jane/touch")

    assert resp.json() == {"ok": True, "data": "petted"}
