"""Schema and structure validation tests for Home Assistant App manifests & workflows."""

import subprocess
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
HAOS_DIR = REPO_ROOT / "hassio" / "dotty"
S6_DIR = HAOS_DIR / "rootfs" / "etc" / "s6-overlay" / "s6-rc.d"


def test_config_yaml_contract():
    cfg = yaml.safe_load((HAOS_DIR / "config.yaml").read_text(encoding="utf-8"))

    assert cfg["slug"] == "dotty"
    assert set(cfg["arch"]) == {"aarch64", "amd64"}
    assert cfg["init"] is False
    assert cfg["ingress"] is True
    assert cfg["ingress_port"] == 8081
    assert cfg["ingress_entry"] == "/ui"
    assert cfg["hassio_api"] is True
    assert cfg["hassio_role"] == "default"
    assert "homeassistant_api" not in cfg
    assert cfg["map"] == ["share:ro"]

    # Dashboard port is opt-in (null) by default so LAN cannot bypass Ingress auth
    assert cfg["ports"]["8000/tcp"] == 8000
    assert cfg["ports"]["8003/tcp"] == 8003
    assert cfg["ports"]["8081/tcp"] is None
    assert cfg["ports"]["8090/tcp"] == 8090

    # Every option has a matching schema entry; secret options use password?
    options = cfg["options"]
    schema = cfg["schema"]
    assert set(options.keys()) == set(schema.keys())
    for secret_key in ("admin_token", "llm_api_key", "vision_api_key", "openrouter_api_key"):
        assert schema[secret_key] == "password?"
    # HA Supervisor rejects empty string "" for `url` / `url?` schema types
    for key, typ in schema.items():
        if str(typ).startswith("url"):
            assert options[key], f"option {key!r} with schema {typ!r} cannot default to empty string"


def test_dockerfile_uses_build_arch_without_deprecated_build_yaml():
    assert not (HAOS_DIR / "build.yaml").exists()
    dockerfile = (HAOS_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG BUILD_ARCH=amd64" in dockerfile
    assert "FROM ghcr.io/jcdietrich/dotty-base:${BUILD_ARCH}" in dockerfile


def test_base_image_workflow_targets_both_arches():
    wf_path = REPO_ROOT / ".github" / "workflows" / "build-dotty-base.yml"
    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))

    includes = wf["jobs"]["build-base"]["strategy"]["matrix"]["include"]
    arches = {item["arch"] for item in includes}
    platforms = {item["platform"] for item in includes}
    assert arches == {"amd64", "aarch64"}
    assert platforms == {"linux/amd64", "linux/arm64"}


def test_s6_overlay_service_tree_and_scripts():
    expected = {"01-init", "xiaozhi-server", "dotty-behaviour", "dotty-bridge"}
    contents_dir = S6_DIR / "user" / "contents.d"
    registered = {p.name for p in contents_dir.iterdir() if p.is_file()}
    assert registered == expected

    assert (S6_DIR / "01-init" / "type").read_text(encoding="utf-8").strip() == "oneshot"
    assert "/command/with-contenv" in (S6_DIR / "01-init" / "up").read_text(encoding="utf-8")

    for svc in ("xiaozhi-server", "dotty-behaviour", "dotty-bridge"):
        svc_dir = S6_DIR / svc
        assert (svc_dir / "type").read_text(encoding="utf-8").strip() == "longrun"
        deps = (svc_dir / "dependencies").read_text(encoding="utf-8").splitlines()
        assert "01-init" in deps
        run_script = svc_dir / "run"
        assert run_script.is_file()
        assert run_script.read_text(encoding="utf-8").startswith("#!/command/with-contenv bash")

    # Syntax-check all shell scripts with bash -n
    scripts = [
        REPO_ROOT / "scripts" / "sync-haos.sh",
        HAOS_DIR / "rootfs" / "usr" / "bin" / "dotty-init.sh",
        HAOS_DIR / "rootfs" / "usr" / "bin" / "fetch_models.sh",
        S6_DIR / "xiaozhi-server" / "run",
        S6_DIR / "dotty-behaviour" / "run",
        S6_DIR / "dotty-bridge" / "run",
    ]
    for script in scripts:
        res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"bash -n failed for {script}: {res.stderr}"

