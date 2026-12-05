"""Schema and structure validation tests for Home Assistant App manifests & workflows."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
HAOS_DIR = REPO_ROOT / "hassio" / "dotty"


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


def test_build_yaml_matches_config_arches():
    cfg = yaml.safe_load((HAOS_DIR / "config.yaml").read_text(encoding="utf-8"))
    build = yaml.safe_load((HAOS_DIR / "build.yaml").read_text(encoding="utf-8"))

    assert set(build["build_from"].keys()) == set(cfg["arch"])
    for arch, image in build["build_from"].items():
        assert image == f"ghcr.io/jcdietrich/dotty-base:{arch}"


def test_base_image_workflow_targets_both_arches():
    wf_path = REPO_ROOT / ".github" / "workflows" / "build-dotty-base.yml"
    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))

    includes = wf["jobs"]["build-base"]["strategy"]["matrix"]["include"]
    arches = {item["arch"] for item in includes}
    platforms = {item["platform"] for item in includes}
    assert arches == {"amd64", "aarch64"}
    assert platforms == {"linux/amd64", "linux/arm64"}
