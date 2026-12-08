"""Unit tests for hassio/dotty/rootfs/usr/bin/options_to_config.py."""

import importlib.util
import json
import stat
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "hassio" / "dotty" / "rootfs" / "usr" / "bin" / "options_to_config.py"


def _load_mod():
    spec = importlib.util.spec_from_file_location("dotty_options_to_config", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k] = v
    return out


def test_default_options_generate_valid_env_and_config(tmp_path):
    mod = _load_mod()
    opts = tmp_path / "options.json"
    opts.write_text(
        json.dumps(
            {
                "host_ip": "192.168.86.199",
                "timezone": "America/Toronto",
                "asr_module": "FunASR",
                "tts_module": "LocalPiper",
                "piper_voice": "en_US-bobby-medium",
                "llm_url": "http://192.168.86.199:11434/v1",
                "llm_model": "sweetheart-core:latest",
                "persona": "dotty_voice.md",
                "narrative_llm_url": "http://192.168.86.199:11434/v1/narrative",
                "repo_url": "https://github.com/jcdietrich/dotty-stackchan",
            }
        ),
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    share_dir = tmp_path / "share"

    env_path, cfg_path = mod.convert_options(opts, data_dir, share_dir)

    assert stat.S_IMODE(env_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600

    env = _parse_env(env_path)
    assert env["XIAOZHI_HOST"] == "127.0.0.1"
    assert env["VISION_BRIDGE_URL"] == "http://127.0.0.1:8090"
    assert env["DOTTY_BEHAVIOUR_URL"] == "http://127.0.0.1:8090"
    assert env["DOTTY_PUBLIC_HOST"] == "192.168.86.199"
    assert env["DOTTY_ASR_MODULE"] == "FunASR"
    assert env["DOTTY_TTS_MODULE"] == "LocalPiper"
    assert env["DOTTY_PIPER_VOICE"] == "en_US-bobby-medium"
    assert "/app/songs" in env["DOTTY_PLAY_ASSET_ROOTS"]
    assert env["DOTTY_REPO_URL"] == "https://github.com/jcdietrich/dotty-stackchan"
    assert env["NARRATIVE_MODEL"] == "sweetheart-core:latest"
    # KTD9: vision key unset -> idle photographer off; narrative set -> dreamer/dance on
    assert env["IDLE_PHOTOGRAPHER_ENABLED"] == "0"
    assert env["DREAMER_ENABLED"] == "1"
    assert env["DANCE_REFLECTOR_ENABLED"] == "1"

    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    assert cfg["selected_module"]["LLM"] == "OpenAICompat"
    assert cfg["selected_module"]["ASR"] == "FunASR"
    assert cfg["selected_module"]["TTS"] == "LocalPiper"
    assert cfg["server"]["websocket"] == "ws://192.168.86.199:8000/xiaozhi/v1/"
    assert cfg["server"]["vision_explain"] == "http://192.168.86.199:8090/api/vision/explain"
    assert cfg["TTS"]["LocalPiper"]["voice"] == "en_US-bobby-medium"
    assert cfg["LLM"]["OpenAICompat"]["persona_file"] == "personas/dotty_voice.md"


def test_secrets_persist_across_runs_and_explicit_admin_token_wins(tmp_path):
    mod = _load_mod()
    opts = tmp_path / "options.json"
    opts.write_text(json.dumps({"host_ip": "10.0.0.10"}), encoding="utf-8")
    data_dir = tmp_path / "data"
    share_dir = tmp_path / "share"

    env1, _ = mod.convert_options(opts, data_dir, share_dir)
    first = _parse_env(env1)
    assert first["DOTTY_ADMIN_TOKEN"]
    assert first["DOTTY_CSRF_SECRET"]

    env2, _ = mod.convert_options(opts, data_dir, share_dir)
    second = _parse_env(env2)
    assert second["DOTTY_ADMIN_TOKEN"] == first["DOTTY_ADMIN_TOKEN"]
    assert second["DOTTY_CSRF_SECRET"] == first["DOTTY_CSRF_SECRET"]

    # Explicit admin_token in options overrides persisted token
    opts.write_text(
        json.dumps({"host_ip": "10.0.0.10", "admin_token": "custom-secret-123"}),
        encoding="utf-8",
    )
    env3, _ = mod.convert_options(opts, data_dir, share_dir)
    third = _parse_env(env3)
    assert third["DOTTY_ADMIN_TOKEN"] == "custom-secret-123"


def test_supervisor_lan_ip_fallback_and_quiet_narrative_defaults(tmp_path, monkeypatch):
    mod = _load_mod()
    monkeypatch.setattr(mod, "_fetch_supervisor_lan_ip", lambda token: "192.168.1.42")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup-tok")
    opts = tmp_path / "options.json"
    opts.write_text(
        json.dumps(
            {
                "host_ip": "",
                "asr_module": "WhisperLocal",
                "tts_module": "OpenaiCompatTTS",
                "tts_openai_url": "http://192.168.1.42:8002/v1/audio/speech",
                "narrative_llm_url": "",
            }
        ),
        encoding="utf-8",
    )
    env_path, cfg_path = mod.convert_options(opts, tmp_path / "data", tmp_path / "share")
    env = _parse_env(env_path)
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    assert env["DOTTY_PUBLIC_HOST"] == "192.168.1.42"
    assert env["DREAMER_ENABLED"] == "0"
    assert env["DANCE_REFLECTOR_ENABLED"] == "0"
    assert cfg["selected_module"]["ASR"] == "WhisperLocal"
    assert cfg["selected_module"]["TTS"] == "OpenaiCompatTTS"
    assert cfg["server"]["websocket"] == "ws://192.168.1.42:8000/xiaozhi/v1/"
    assert cfg["LLM"]["OpenAICompat"]["url"] == "http://192.168.1.42:11434/v1"
    assert cfg["LLM"]["OpenAICompat"]["model"] == "dotty"


def test_llm_api_key_forwards_to_narrative_and_openai_compat(tmp_path):
    mod = _load_mod()
    opts = tmp_path / "options.json"
    opts.write_text(
        json.dumps(
            {
                "host_ip": "192.168.86.29",
                "llm_api_key": "sweetheart-secret",
                "narrative_llm_url": "http://192.168.86.29:11434/v1/narrative",
            }
        ),
        encoding="utf-8",
    )
    env_path, cfg_path = mod.convert_options(opts, tmp_path / "data", tmp_path / "share")
    env = _parse_env(env_path)
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    assert env["NARRATIVE_API_KEY"] == "sweetheart-secret"
    assert cfg["LLM"]["OpenAICompat"]["url"] == "http://192.168.86.29:11434/v1"
    assert cfg["LLM"]["OpenAICompat"]["api_key"] == "sweetheart-secret"
    assert cfg["LLM"]["OpenAICompat"]["model"] == "dotty"


def test_share_override_safe_yaml_and_shell_quoting(tmp_path):
    mod = _load_mod()
    data_dir = tmp_path / "data"
    share_dir = tmp_path / "share"
    share_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    # Extra .env overrides appended
    (data_dir / ".env.extra").write_text("CUSTOM_FLAG=42\n", encoding="utf-8")

    # Options with shell metacharacters must be shlex.quoted in .env
    opts = tmp_path / "options.json"
    opts.write_text(
        json.dumps({"host_ip": "10.0.0.1", "admin_token": "$(id); `whoami`"}),
        encoding="utf-8",
    )

    # Unsafe YAML tag in /share/dotty/.config.yaml must be rejected cleanly
    (share_dir / ".config.yaml").write_text("bad: !!python/object/apply:os.system ['id']\n", encoding="utf-8")
    env_path, cfg_path = mod.convert_options(opts, data_dir, share_dir)
    env_text = env_path.read_text(encoding="utf-8")
    assert "CUSTOM_FLAG=42" in env_text
    assert "DOTTY_ADMIN_TOKEN='$(id); `whoami`'" in env_text
    # Generated config used as fallback
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    assert cfg["selected_module"]["LLM"] == "OpenAICompat"

    # Valid /share/dotty/.config.yaml overrides generated config
    (share_dir / ".config.yaml").write_text("custom_override: true\n", encoding="utf-8")
    _, cfg_path2 = mod.convert_options(opts, data_dir, share_dir)
    cfg2 = yaml.safe_load(cfg_path2.read_text(encoding="utf-8"))
    assert cfg2 == {"custom_override": True}
    assert stat.S_IMODE(cfg_path2.stat().st_mode) == 0o600
