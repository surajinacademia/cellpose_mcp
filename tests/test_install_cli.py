"""Claude Code installer checks using isolated project configuration files."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from cellpose_mcp.cli import install


@pytest.fixture
def project(tmp_path, monkeypatch):
    path = tmp_path / "project with spaces"
    path.mkdir()
    monkeypatch.chdir(path)
    monkeypatch.setattr(install, "find_conda_env", lambda _name: None)
    monkeypatch.setattr(
        install.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, "", ""),
    )
    return path


def invoke(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["cellpose-mcp-install", *args])
    with pytest.raises(SystemExit) as exc:
        install.main()
    return exc.value.code


def test_claude_code_installs_current_project(project, monkeypatch):
    assert invoke(monkeypatch, "claude-code") == 0
    config = json.loads((project / ".mcp.json").read_text())
    server = config["mcpServers"]["cellpose"]
    assert server == {
        "type": "stdio",
        "command": str(Path(sys.executable).absolute()),
        "args": ["-m", "cellpose_mcp"],
        "env": {"KMP_DUPLICATE_LIB_OK": "TRUE", "OMP_NUM_THREADS": "1"},
    }


def test_claude_code_merges_and_can_be_reinstalled(project, monkeypatch):
    path = project / ".mcp.json"
    original = {"mcpServers": {"other": {"command": "other-server"}}, "extra": {"keep": True}}
    path.write_text(json.dumps(original))
    for _ in range(2):
        assert invoke(monkeypatch, "claude-code") == 0
    config = json.loads(path.read_text())
    assert set(config["mcpServers"]) == {"other", "cellpose"}
    assert config["mcpServers"]["other"] == original["mcpServers"]["other"]
    assert config["extra"] == original["extra"]


def test_claude_code_targets_selected_project(project, tmp_path, monkeypatch):
    target = tmp_path / "another project"
    target.mkdir()
    assert invoke(monkeypatch, "claude-code", "--project-dir", str(target)) == 0
    assert (target / ".mcp.json").is_file()
    assert not (project / ".mcp.json").exists()


def test_claude_code_preserves_venv_symlink_path(project, monkeypatch):
    executable = project / ".venv" / "bin" / "python"
    executable.parent.mkdir(parents=True)
    executable.symlink_to(sys.executable)
    assert invoke(monkeypatch, "claude-code", "--python-path", ".venv/bin/python") == 0
    config = json.loads((project / ".mcp.json").read_text())
    assert config["mcpServers"]["cellpose"]["command"] == str(executable)


@pytest.mark.parametrize("name", ["python", "python-custom"])
def test_claude_code_preserves_explicit_current_directory_python(project, monkeypatch, name):
    executable = project / name
    executable.symlink_to(sys.executable)
    assert invoke(monkeypatch, "claude-code", "--python-path", f"./{name}") == 0
    config = json.loads((project / ".mcp.json").read_text())
    assert config["mcpServers"]["cellpose"]["command"] == str(executable)


@pytest.mark.parametrize("contents", ["not JSON", "[]", '{"mcpServers": []}', '{"mcpServers": null}'])
def test_claude_code_preserves_invalid_existing_config(project, monkeypatch, contents):
    path = project / ".mcp.json"
    path.write_text(contents)
    assert invoke(monkeypatch, "claude-code") == 1
    assert path.read_text() == contents


def test_claude_code_rejects_unavailable_python(project, monkeypatch):
    assert invoke(monkeypatch, "claude-code", "--python-path", "missing-python") == 1
    assert not (project / ".mcp.json").exists()


def test_claude_code_rejects_missing_package(project, monkeypatch, capsys):
    monkeypatch.setattr(
        install.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 1, "", "No module named cellpose_mcp"),
    )
    assert invoke(monkeypatch, "claude-code") == 1
    assert not (project / ".mcp.json").exists()
    assert "No module named cellpose_mcp" in capsys.readouterr().out


def test_claude_code_verification_timeout_leaves_config_intact(project, monkeypatch):
    path = project / ".mcp.json"
    contents = '{"mcpServers":{"other":{"command":"keep"}}}'
    path.write_text(contents)

    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(install.subprocess, "run", timed_out)
    assert invoke(monkeypatch, "claude-code") == 1
    assert path.read_text() == contents


def test_project_dir_option_rejects_other_applications(project, monkeypatch):
    assert invoke(monkeypatch, "cursor", "--project-dir", str(project)) == 2


def test_claude_code_failed_write_preserves_existing_config(project, monkeypatch):
    path = project / ".mcp.json"
    contents = '{"mcpServers":{"other":{"command":"keep"}}}'
    path.write_text(contents)

    def fail_replace(*args, **kwargs):
        raise OSError("write denied")

    monkeypatch.setattr(install.os, "replace", fail_replace)
    assert invoke(monkeypatch, "claude-code") == 1
    assert path.read_text() == contents
    assert list(project.iterdir()) == [path]


def test_claude_desktop_and_cowork_install_merges_config(project, tmp_path, monkeypatch, capsys):
    config_path = tmp_path / "Claude" / "claude_desktop_config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text('{"mcpServers": {"other": {"command": "keep"}}, "theme": "dark"}')
    monkeypatch.setattr(install, "get_claude_desktop_config_path", lambda: config_path)

    assert invoke(monkeypatch, "claude-desktop") == 0
    data = json.loads(config_path.read_text())
    assert data["theme"] == "dark"
    assert set(data["mcpServers"]) == {"other", "cellpose"}
    assert data["mcpServers"]["cellpose"] == {
        "command": str(Path(sys.executable).absolute()),
        "args": ["-m", "cellpose_mcp"],
        "env": {"KMP_DUPLICATE_LIB_OK": "TRUE", "OMP_NUM_THREADS": "1"},
    }

    assert invoke(monkeypatch, "claude-cowork") == 0
    out = capsys.readouterr().out
    assert "streamable-http" in out


def test_antigravity_uses_global_gemini_config_path(project, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert install.get_antigravity_config_path() == tmp_path / ".gemini" / "config" / "mcp_config.json"

    assert invoke(monkeypatch, "antigravity") == 0
    config_path = tmp_path / ".gemini" / "config" / "mcp_config.json"
    data = json.loads(config_path.read_text())
    assert data["mcpServers"]["cellpose"]["args"] == ["-m", "cellpose_mcp"]


def test_codex_install_preserves_comments_and_other_servers(project, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    config_path = tmp_path / ".codex" / "config.toml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        '# Keep my comment\nmodel = "o3"\n\n[mcp_servers.other]\ncommand = "other"\n',
        encoding="utf-8",
    )

    assert invoke(monkeypatch, "codex") == 0
    # Reinstalling replaces [mcp_servers.cellpose] cleanly without duplicating it.
    assert invoke(monkeypatch, "codex") == 0
    text = config_path.read_text(encoding="utf-8")
    assert "# Keep my comment" in text
    assert text.count("[mcp_servers.cellpose]") == 1
    assert text.count("[mcp_servers.cellpose.env]") == 1

    try:
        import tomllib
    except ImportError:
        pass
    else:
        parsed = tomllib.loads(text)
        assert parsed["model"] == "o3"
        assert parsed["mcp_servers"]["other"]["command"] == "other"
        assert parsed["mcp_servers"]["cellpose"]["command"] == str(Path(sys.executable).absolute())
        assert parsed["mcp_servers"]["cellpose"]["args"] == ["-m", "cellpose_mcp"]
        assert parsed["mcp_servers"]["cellpose"]["env"] == {
            "KMP_DUPLICATE_LIB_OK": "TRUE",
            "OMP_NUM_THREADS": "1",
        }


def test_codex_project_dir_writes_workspace_toml(project, tmp_path, monkeypatch):
    target = tmp_path / "repo"
    target.mkdir()
    assert invoke(monkeypatch, "codex", "--project-dir", str(target)) == 0
    assert (target / ".codex" / "config.toml").is_file()


def test_codex_rejects_malformed_existing_toml(project, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    config_path = tmp_path / ".codex" / "config.toml"
    config_path.parent.mkdir(parents=True)
    bad = "[broken toml\n"
    config_path.write_text(bad, encoding="utf-8")
    try:
        import tomllib  # noqa: F401
    except ImportError:
        pytest.skip("tomllib requires Python 3.11+")
    assert invoke(monkeypatch, "codex") == 1
    assert config_path.read_text(encoding="utf-8") == bad


def test_vscode_install_writes_native_servers_schema_user_and_workspace(project, tmp_path, monkeypatch):
    user_mcp = tmp_path / "Code" / "User" / "mcp.json"
    monkeypatch.setattr(
        install,
        "get_vscode_native_config_path",
        lambda project_dir=None: (
            Path(project_dir) / ".vscode" / "mcp.json" if project_dir else user_mcp
        ),
    )

    assert invoke(monkeypatch, "vscode") == 0
    data = json.loads(user_mcp.read_text())
    assert data["servers"]["cellpose"] == {
        "type": "stdio",
        "command": str(Path(sys.executable).absolute()),
        "args": ["-m", "cellpose_mcp"],
        "env": {"KMP_DUPLICATE_LIB_OK": "TRUE", "OMP_NUM_THREADS": "1"},
    }

    workspace = tmp_path / "ws"
    workspace.mkdir()
    assert invoke(monkeypatch, "vscode", "--project-dir", str(workspace)) == 0
    ws_data = json.loads((workspace / ".vscode" / "mcp.json").read_text())
    assert "cellpose" in ws_data["servers"]


def test_cline_install_uses_mcp_servers_key(project, tmp_path, monkeypatch):
    cline_cfg = tmp_path / "cline_mcp_settings.json"
    monkeypatch.setattr(install, "get_vscode_config_path", lambda: cline_cfg)
    assert invoke(monkeypatch, "cline") == 0
    data = json.loads(cline_cfg.read_text())
    assert "cellpose" in data["mcpServers"]


def test_chatgpt_setup_verifies_python_and_prints_http_command(project, monkeypatch, capsys):
    assert invoke(monkeypatch, "chatgpt") == 0
    out = capsys.readouterr().out
    assert "--transport streamable-http" in out
    assert "--stateless" in out
    assert "/mcp" in out
    assert "cellpose-mcp-install codex" in out
