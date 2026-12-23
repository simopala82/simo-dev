"""Tests for lib/forge_config.py (global host -> forge config)."""
import importlib.util
import json
from pathlib import Path

import pytest

LIB = Path(__file__).parent.parent / "forge_config.py"

spec = importlib.util.spec_from_file_location("forge_config", LIB)
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "sub" / "forge.json"
    monkeypatch.setenv("SIMO_DEV_FORGE_CONFIG", str(path))
    return path


def test_set_then_get(cfg, capsys):
    assert fc.main(["set", "Git.Example.com", "type", "gitlab"]) == 0
    assert json.loads(cfg.read_text()) == {"git.example.com": {"type": "gitlab"}}
    assert fc.main(["get", "GIT.example.com", "type"]) == 0
    assert capsys.readouterr().out == "gitlab"


def test_set_keeps_the_other_hosts(cfg):
    fc.main(["set", "git.example.com", "type", "gitlab"])
    fc.main(["set", "github.example.com", "type", "github"])
    assert fc.forge_type("git.example.com") == "gitlab"
    assert fc.forge_type("github.example.com") == "github"


def test_unconfigured_host_is_empty(cfg, capsys):
    assert fc.main(["get", "git.example.com", "type"]) == 0
    assert capsys.readouterr().out == ""


def test_set_refuses_an_unknown_type(cfg, capsys):
    assert fc.main(["set", "git.example.com", "type", "bitbucket"]) == 2
    assert "github, gitlab" in capsys.readouterr().err
    assert not cfg.exists()


@pytest.mark.parametrize("host", ["https://git.example.com", "git.example.com/team", "git@git.example.com",
                                  "git.example.com:8443", ""])
def test_set_refuses_what_is_not_a_bare_hostname(cfg, capsys, host):
    assert fc.main(["set", host, "type", "gitlab"]) == 2
    assert "bare hostname" in capsys.readouterr().err
    assert not cfg.exists()


@pytest.mark.parametrize("text", ["{nope", "[]", '{"git.example.com": "gitlab"}',
                                  '{"git.example.com": {"type": "gitlb"}}', '{"git.example.com": {"type": ["gitlab"]}}'])
def test_a_broken_file_is_an_error_not_an_unconfigured_host(cfg, capsys, text):
    cfg.parent.mkdir()
    cfg.write_text(text)
    assert fc.main(["get", "git.example.com", "type"]) == 1
    assert str(cfg) in capsys.readouterr().err
    assert fc.main(["set", "other.example.com", "type", "gitlab"]) == 1
    assert cfg.read_text() == text


def test_a_hand_written_host_matches_in_any_case(cfg):
    cfg.parent.mkdir()
    cfg.write_text('{"Git.Example.com": {"type": "gitlab"}}')
    assert fc.forge_type("git.example.com") == "gitlab"


def test_a_forge_that_is_never_self_hosted_is_not_a_type(tmp_path, monkeypatch, capsys):
    """Its token would go to whatever host the entry names."""
    monkeypatch.setenv("SIMO_DEV_FORGE_CONFIG", str(tmp_path / "forge.json"))
    assert "azure-devops" not in fc.FORGE_TYPES
    assert fc.main(["set", "git.example.com", "type", "azure-devops"]) == 2
