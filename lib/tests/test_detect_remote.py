#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Direct unit tests for detect_remote.py -- Python port of detect_remote.sh (OSS
migration step 7c), imported directly.
Ported from the bash predecessor's own hand-rolled suite,
skills/mr-followup/lib/test_detect_remote.sh (never wired to pytest)."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "detect_remote.py"
spec = importlib.util.spec_from_file_location("detect_remote", MODULE)
detect_remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(detect_remote)


@pytest.fixture(autouse=True)
def forge_json(tmp_path, monkeypatch):
    """Never the user's own forge.json. Returns a writer for the test's."""
    path = tmp_path / "forge.json"
    monkeypatch.setenv("SIMO_DEV_FORGE_CONFIG", str(path))
    return lambda data: path.write_text(data if isinstance(data, str) else json.dumps(data))


@pytest.fixture
def ssh_alias(tmp_path, monkeypatch):
    """A fake `ssh` whose -G resolves `alias` to `hostname`, and any other host to itself."""
    def install(alias, hostname):
        ssh = tmp_path / "bin" / "ssh"
        ssh.parent.mkdir()
        ssh.write_text(f'#!/bin/sh\n[ "$2" = "{alias}" ] && echo "hostname {hostname}" || echo "hostname $2"\n')
        ssh.chmod(0o755)
        monkeypatch.setenv("PATH", str(ssh.parent), prepend=":")
    return install


@pytest.mark.parametrize("url,forge,slug", [
    ("git@github.com:owner/repo.git", "github", "owner/repo"),
    ("https://github.com/owner/repo", "github", "owner/repo"),
    ("git@gitlab.example.com:group/sub/repo.git", "gitlab", "group/sub/repo"),
    ("https://gitlab.example.com/group/repo.git", "gitlab", "group/repo"),
    ("ssh://git@gitlab.example.com/group/repo.git", "gitlab", "group/repo"),
    ("git@gitlab.example.com:group/repo.git", "gitlab", "group/repo"),
])
def test_known_hosts_classify_and_slug_correctly(monkeypatch, url, forge, slug):
    monkeypatch.setenv("DETECT_REMOTE_URL", url)
    result = detect_remote.detect(None)
    assert result is not None
    assert result[0] == forge and result[1] == slug


@pytest.mark.parametrize("url", [
    "git@bitbucket.org:owner/repo.git",
    "git@no-such-alias-xyz:owner/repo.git",
])
def test_unknown_host_is_rejected(monkeypatch, url):
    monkeypatch.setenv("DETECT_REMOTE_URL", url)
    assert detect_remote.detect(None) is None


def test_alias_containing_gitlab_is_not_shortcircuited(monkeypatch):
    """An SSH alias containing 'gitlab' in its raw name, but unresolved by
    ~/.ssh/config in this environment, must NOT match the anchored gitlab.* pattern
    on the raw alias -- it must fall through to ssh -G resolution and fail as
    unknown, not silently succeed with api_host=<the alias itself>."""
    monkeypatch.setenv("DETECT_REMOTE_URL", "git@gitlab-personal-test-alias:owner/repo.git")
    result = detect_remote.detect(None)
    if result is not None:
        assert result[2] != "gitlab-personal-test-alias"


def test_api_host_is_the_classified_hostname(monkeypatch):
    monkeypatch.setenv("DETECT_REMOTE_URL", "git@gitlab.example.com:group/sub/repo.git")
    result = detect_remote.detect(None)
    assert result == ("gitlab", "group/sub/repo", "gitlab.example.com")


def test_repo_arg_is_read_from_the_passed_path_not_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("DETECT_REMOTE_URL", raising=False)
    cwd_repo = tmp_path / "cwd_repo"
    target_repo = tmp_path / "target_repo"
    cwd_repo.mkdir()
    target_repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=cwd_repo, check=True)
    subprocess.run(["git", "remote", "add", "origin", "git@bitbucket.org:owner/wrong.git"],
                   cwd=cwd_repo, check=True)
    subprocess.run(["git", "init", "-q"], cwd=target_repo, check=True)
    subprocess.run(["git", "remote", "add", "origin", "git@github.com:owner/right.git"],
                   cwd=target_repo, check=True)
    monkeypatch.chdir(cwd_repo)
    result = detect_remote.detect(str(target_repo))
    assert result == ("github", "owner/right", "github.com")


def test_missing_repo_arg_and_no_override_is_rejected(monkeypatch):
    monkeypatch.delenv("DETECT_REMOTE_URL", raising=False)
    assert detect_remote.detect(None) is None


def test_main_prints_the_key_value_line_and_exits_zero(monkeypatch, capsys):
    monkeypatch.setenv("DETECT_REMOTE_URL", "git@github.com:owner/repo.git")
    rc = detect_remote.main(["/some/path"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "FORGE=github" in out and "SLUG=owner/repo" in out and "API_HOST=github.com" in out


def test_main_exits_one_on_unknown_forge(monkeypatch):
    monkeypatch.setenv("DETECT_REMOTE_URL", "git@bitbucket.org:owner/repo.git")
    assert detect_remote.main(["/some/path"]) == 1


@pytest.mark.parametrize("url", ["https://git.example.com/team/sub/app.git", "https://user@git.example.com/team/sub/app",
                                 "https://user:secret@git.example.com/team/sub/app.git",
                                 "git@git.example.com:team/sub/app.git", "ssh://git@Git.Example.com:2222/team/sub/app.git"])
@pytest.mark.parametrize("forge", ["gitlab", "github"])
def test_a_configured_host_is_its_forge(monkeypatch, forge_json, url, forge):
    forge_json({"git.example.com": {"type": forge}})
    monkeypatch.setenv("DETECT_REMOTE_URL", url)
    found = detect_remote.detect(None)
    assert found[:2] == (forge, "team/sub/app") and found[2].lower() == "git.example.com"


def test_the_config_wins_over_the_built_in_rules(monkeypatch, forge_json):
    forge_json({"gitlab.example.com": {"type": "github"}})
    monkeypatch.setenv("DETECT_REMOTE_URL", "https://gitlab.example.com/o/r")
    assert detect_remote.detect(None) == ("github", "o/r", "gitlab.example.com")


@pytest.mark.parametrize("name", ["work", "github.com-work", "gitlab-work"])
@pytest.mark.parametrize("real,forge,api_host", [
    ("github.com", "github", "github.com"),
    ("ssh.github.com", "github", "github.com"),
    ("gitlab.example.com", "gitlab", "gitlab.example.com"),
    ("github.company.com", "github", "github.company.com"),
    ("code.example.com", "gitlab", "code.example.com"),  # configured
])
def test_an_ssh_alias_is_the_host_it_points_to_whatever_its_name(monkeypatch, forge_json, ssh_alias, name, real, forge, api_host):
    forge_json({"code.example.com": {"type": "gitlab"}})
    ssh_alias(name, real)
    monkeypatch.setenv("DETECT_REMOTE_URL", f"git@{name}:o/r.git")
    assert detect_remote.detect(None) == (forge, "o/r", api_host)


@pytest.mark.parametrize("forge,host", [("gitlab", "gitlab.example.com"), ("github", "github.company.com"), ("github", "github.com")])
def test_a_known_host_whose_ssh_config_points_elsewhere_keeps_its_name(monkeypatch, ssh_alias, forge, host):
    ssh_alias(host, "10.0.0.7")
    monkeypatch.setenv("DETECT_REMOTE_URL", f"git@{host}:o/r.git")
    assert detect_remote.detect(None) == (forge, "o/r", host)


@pytest.mark.parametrize("url,api_host", [
    ("git@github.com:o/r.git", "github.com"),
    ("ssh://git@ssh.github.com:443/o/r.git", "github.com"),
    ("https://user@github.com/o/r.git", "github.com"),
    ("https://github.company.com/o/r.git", "github.company.com"),  # holds the text "github.com", is not github.com
])
def test_api_host_of_a_github_url(monkeypatch, url, api_host):
    monkeypatch.setenv("DETECT_REMOTE_URL", url)
    assert detect_remote.detect(None) == ("github", "o/r", api_host)


def test_unknown_forge_prints_the_command_that_configures_the_host(monkeypatch, capsys, ssh_alias):
    ssh_alias("work", "git.example.com")
    monkeypatch.setenv("DETECT_REMOTE_URL", "git@work:team/app.git")
    assert detect_remote.detect(None) is None
    err = capsys.readouterr().err
    assert f'python3 "{MODULE.with_name("forge_config.py")}" set git.example.com type <github|gitlab>' in err


@pytest.mark.parametrize("password", ["s3cret", "p@s3cret", "s3cret@"])
def test_unknown_forge_never_prints_a_password_from_the_url(monkeypatch, capsys, password):
    monkeypatch.setenv("DETECT_REMOTE_URL", f"https://user:{password}@git.example.com/team/app.git")
    assert detect_remote.detect(None) is None
    err = capsys.readouterr().err
    assert "s3cret" not in err and "set git.example.com type" in err


def test_unknown_forge_names_the_url_host_too_when_ssh_config_changes_it(monkeypatch, capsys, ssh_alias):
    ssh_alias("git.example.com", "10.0.0.7")  # the entry to add is git.example.com's, the web address
    monkeypatch.setenv("DETECT_REMOTE_URL", "git@git.example.com:team/app.git")
    assert detect_remote.detect(None) is None
    err = capsys.readouterr().err
    assert "set 10.0.0.7 type" in err and "or 'git.example.com'" in err


@pytest.mark.parametrize("url", ["", "/srv/git/app.git", "ssh://alice@git.example.com/o/r.git", "alice@git.example.com:o/r.git"])
def test_an_origin_it_cannot_parse_gets_no_command(monkeypatch, capsys, tmp_path, url):
    monkeypatch.delenv("DETECT_REMOTE_URL", raising=False)
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    if url:
        subprocess.run(["git", "-C", str(tmp_path / "r"), "remote", "add", "origin", url], check=True)
    assert detect_remote.detect(str(tmp_path / "r")) is None
    err = capsys.readouterr().err
    assert "forge_config.py" not in err and "git@<host>:" in err


def test_a_broken_config_is_reported_not_ignored(monkeypatch, capsys, forge_json):
    forge_json("{nope")
    monkeypatch.setenv("DETECT_REMOTE_URL", "git@github.com:o/r.git")
    assert detect_remote.detect(None) is None
    assert "forge.json" in capsys.readouterr().err


AZURE_SPELLINGS = [
    "https://dev.azure.com/acme/My%20Shop/_git/web",
    "https://acme@dev.azure.com/acme/My%20Shop/_git/web",
    "https://acme.visualstudio.com/My%20Shop/_git/web",
    "https://acme.visualstudio.com/DefaultCollection/My%20Shop/_git/web",
    "git@ssh.dev.azure.com:v3/acme/My%20Shop/web",
    "ssh://git@ssh.dev.azure.com/v3/acme/My%20Shop/web",
    "acme@vs-ssh.visualstudio.com:v3/acme/My%20Shop/web",
]


@pytest.mark.parametrize("url", AZURE_SPELLINGS)
def test_every_azure_address_is_the_same_repo(monkeypatch, url):
    monkeypatch.setenv("DETECT_REMOTE_URL", url)
    assert detect_remote.detect(None) == ("azure-devops", "acme/My Shop/web", "dev.azure.com")


def test_azure_short_address_is_a_repo_named_like_its_project(monkeypatch):
    monkeypatch.setenv("DETECT_REMOTE_URL", "https://dev.azure.com/acme/_git/web")
    assert detect_remote.detect(None)[1] == "acme/web/web"


def test_azure_through_an_ssh_alias(monkeypatch, ssh_alias):
    ssh_alias("work-azure", "ssh.dev.azure.com")
    monkeypatch.setenv("DETECT_REMOTE_URL", "git@work-azure:v3/acme/shop/web")
    assert detect_remote.detect(None) == ("azure-devops", "acme/shop/web", "dev.azure.com")


@pytest.mark.parametrize("url", ["https://dev.azure.com/acme/shop", "git@ssh.dev.azure.com:acme/shop/web", "https://dev.azure.com/acme/shop/_git/",
                                 "https://dev.azure.com/acme/shop/_git/a%2Fb"])
def test_an_azure_address_that_names_no_repo_stops(monkeypatch, capsys, url):
    monkeypatch.setenv("DETECT_REMOTE_URL", url)
    assert detect_remote.detect(None) is None
    assert "repo" in capsys.readouterr().err


def test_an_unreadable_azure_address_never_prints_its_password(monkeypatch, capsys):
    monkeypatch.setenv("DETECT_REMOTE_URL", "https://me:s3cret@dev.azure.com/acme/shop")
    assert detect_remote.detect(None) is None
    assert "s3cret" not in capsys.readouterr().err


@pytest.mark.parametrize("host", ["azure.com", "dev.azure.com.evil.example", "visualstudio.com", "evilvisualstudio.com"])
def test_lookalike_hosts_are_not_azure(monkeypatch, host):
    monkeypatch.setenv("DETECT_REMOTE_URL", f"https://{host}/acme/shop/_git/web")
    assert detect_remote.detect(None) is None
