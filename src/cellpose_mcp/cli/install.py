"""Auto-installer for cellpose-mcp across AI applications."""

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

_DEFAULT_ENV: dict[str, str] = {
    "KMP_DUPLICATE_LIB_OK": "TRUE",
    "OMP_NUM_THREADS": "1",
}
_CODEX_CELLPOSE_HEADER_RE = re.compile(
    r"^\s*\[\s*mcp_servers\.cellpose(?:\.[^\]]+)?\s*\](?:\s*#.*)?$"
)
_TOML_HEADER_RE = re.compile(r"^\s*\[")


def find_conda_env(env_name: str = "Cellpose_mcp") -> str | None:
    """Find the path to a conda environment.

    Args:
        env_name: Name of the conda environment (default: Cellpose_mcp)

    Returns:
        Path to the environment's Python executable, or None if not found
    """
    if os.environ.get("CONDA_DEFAULT_ENV") == env_name:
        detected = shutil.which("python")
        if detected:
            return detected

    home = Path.home()
    conda_paths = [
        home / "anaconda3" / "envs" / env_name / "bin" / "python",
        home / "miniconda3" / "envs" / env_name / "bin" / "python",
        home / "opt" / "anaconda3" / "envs" / env_name / "bin" / "python",
        home / ".conda" / "envs" / env_name / "bin" / "python",
    ]

    for candidate in conda_paths:
        if candidate.exists():
            return str(candidate)

    try:
        result = subprocess.run(
            ["conda", "env", "list", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            envs_data = json.loads(result.stdout)
            envs = envs_data.get("envs", [])
            for env_path in envs:
                if Path(env_path).name == env_name or env_name in env_path:
                    candidate = Path(env_path) / "bin" / "python"
                    if candidate.exists():
                        return str(candidate)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, FileNotFoundError):
        pass

    return None


def resolve_python_path(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
) -> str | None:
    """Resolve the Python executable to use for running cellpose_mcp.

    Precedence: explicit python_path > conda env named env_name > current interpreter.

    Args:
        python_path: Explicit path to Python (if provided, used as-is).
        env_name: Conda environment name to try when python_path is None.

    Returns:
        Path to Python executable, or None only if explicit python_path was invalid.
    """
    if python_path is not None:
        if os.path.isfile(python_path) or shutil.which(python_path):
            return python_path
        return None
    conda_python = find_conda_env(env_name)
    if conda_python is not None:
        return conda_python
    return sys.executable


def _resolve_verified_python(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
    cwd: Path | None = None,
) -> str | None:
    """Resolve a Python executable, preserve venv symlinks, and verify cellpose_mcp."""
    explicit = os.path.expanduser(python_path) if python_path else python_path
    if explicit and os.path.dirname(explicit):
        explicit = os.path.abspath(explicit)
    resolved = resolve_python_path(explicit, env_name)
    executable = shutil.which(resolved) if resolved else None
    if executable is None:
        print(f"❌ Invalid Python executable: {python_path or resolved}")
        return None
    # Resolving symlinks would bypass a venv's pyvenv.cfg and select its base Python.
    executable = str(Path(executable).absolute())
    try:
        verified = subprocess.run(
            [executable, "-c", "import cellpose_mcp"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=cwd,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"❌ Could not verify cellpose_mcp with {executable}: {exc}")
        return None
    if verified.returncode != 0:
        print(f"❌ Python cannot import cellpose_mcp: {executable}")
        print(verified.stderr.strip() or verified.stdout.strip())
        print("   Install it with this interpreter: python -m pip install cellpose-mcp")
        return None
    if verified.stderr.strip():
        print(f"Python import diagnostics:\n{verified.stderr.strip()}")
    return executable


def _atomic_write_text(target: Path, content: str, prefix: str = ".mcp-") -> bool:
    """Atomically write UTF-8 text to ``target`` without corrupting existing files."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=prefix,
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        os.replace(temporary, target)
        return True
    except OSError as exc:
        print(f"❌ Error writing config {target}: {exc}")
        return False
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _load_json_config(config_path: Path, container_key: str) -> dict[str, Any] | None:
    """Load an existing JSON MCP config and verify its top-level container."""
    try:
        config: Any = (
            json.loads(config_path.read_text(encoding="utf-8"))
            if config_path.exists()
            else {}
        )
        if not isinstance(config, dict) or not isinstance(
            config.get(container_key, {}), dict
        ):
            raise ValueError(
                f"Expected a JSON object with a {container_key} object"
            )
    except (OSError, ValueError) as exc:
        print(f"❌ Cannot read existing config {config_path}: {exc}")
        return None
    return config


def _stdio_entry(executable: str, include_type: bool = False) -> dict[str, Any]:
    """Build the standard stdio MCP server entry for cellpose-mcp."""
    entry: dict[str, Any] = {}
    if include_type:
        entry["type"] = "stdio"
    entry["command"] = executable
    entry["args"] = ["-m", "cellpose_mcp"]
    entry["env"] = dict(_DEFAULT_ENV)
    return entry


def _windows_roaming_appdata() -> Path:
    """Return the Windows Roaming AppData directory."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata)
    return Path.home() / "AppData" / "Roaming"


def get_cursor_config_path() -> Path | None:
    """Get the path to Cursor MCP configuration file."""
    system = platform.system()

    if system == "Darwin":
        config_paths = [
            Path.home() / ".cursor" / "mcp.json",
            Path.home()
            / "Library"
            / "Application Support"
            / "Cursor"
            / "User"
            / "globalStorage"
            / "rooveterinaryinc.roo-cline"
            / "settings"
            / "cline_mcp_settings.json",
            Path.home() / ".cursor" / "mcp_settings.json",
        ]
    elif system == "Linux":
        config_paths = [
            Path.home() / ".cursor" / "mcp.json",
            Path.home()
            / ".config"
            / "Cursor"
            / "User"
            / "globalStorage"
            / "rooveterinaryinc.roo-cline"
            / "settings"
            / "cline_mcp_settings.json",
            Path.home() / ".cursor" / "mcp_settings.json",
        ]
    elif system == "Windows":
        config_paths = [
            Path.home() / ".cursor" / "mcp.json",
            _windows_roaming_appdata()
            / "Cursor"
            / "User"
            / "globalStorage"
            / "rooveterinaryinc.roo-cline"
            / "settings"
            / "cline_mcp_settings.json",
            Path.home() / ".cursor" / "mcp_settings.json",
        ]
    else:
        config_paths = [Path.home() / ".cursor" / "mcp.json"]

    for config_path in config_paths:
        if config_path.exists() or config_path.parent.exists():
            return config_path
    return config_paths[0]


def get_claude_desktop_config_path() -> Path | None:
    """Get the path to Claude Desktop / local Claude Cowork MCP configuration file."""
    system = platform.system()

    if system == "Darwin":
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "Claude"
            / "claude_desktop_config.json"
        )
    if system == "Windows":
        return _windows_roaming_appdata() / "Claude" / "claude_desktop_config.json"
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def get_antigravity_config_path() -> Path | None:
    """Get the path to Antigravity's global MCP configuration file."""
    return Path.home() / ".gemini" / "config" / "mcp_config.json"


def get_codex_config_path(project_dir: str | None = None) -> Path:
    """Get the path to Codex's user or project TOML configuration file."""
    if project_dir is not None:
        return Path(project_dir).expanduser().absolute() / ".codex" / "config.toml"
    return Path.home() / ".codex" / "config.toml"


def get_vscode_native_config_path(project_dir: str | None = None) -> Path:
    """Get the path to native VS Code MCP configuration (User or workspace)."""
    if project_dir is not None:
        return Path(project_dir).expanduser().absolute() / ".vscode" / "mcp.json"

    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Code" / "User" / "mcp.json"
    if system == "Windows":
        return _windows_roaming_appdata() / "Code" / "User" / "mcp.json"
    return Path.home() / ".config" / "Code" / "User" / "mcp.json"


def get_vscode_config_path() -> Path | None:
    """Get the path to VS Code Cline/Roo Cline MCP configuration file."""
    system = platform.system()

    if system == "Darwin":
        base = Path.home() / "Library" / "Application Support" / "Code" / "User" / "globalStorage"
    elif system == "Windows":
        base = _windows_roaming_appdata() / "Code" / "User" / "globalStorage"
    else:
        base = Path.home() / ".config" / "Code" / "User" / "globalStorage"

    config_paths = [
        base / "rooveterinaryinc.roo-cline" / "settings" / "cline_mcp_settings.json",
        base / "saoudrizwan.claude-dev" / "settings" / "cline_mcp_settings.json",
    ]
    for config_path in config_paths:
        if config_path.exists() or config_path.parent.exists():
            return config_path
    return config_paths[0]


def _validate_toml(text: str) -> None:
    """Validate TOML syntax when ``tomllib`` is available (Python 3.11+)."""
    try:
        import tomllib
    except ImportError:
        return
    tomllib.loads(text)


def _upsert_codex_toml(existing_text: str, executable: str) -> str:
    """Insert or replace ``[mcp_servers.cellpose]`` in a Codex ``config.toml``."""
    if existing_text.strip():
        _validate_toml(existing_text)

    kept_lines: list[str] = []
    skipping = False
    for line in existing_text.splitlines(keepends=True):
        if _CODEX_CELLPOSE_HEADER_RE.match(line):
            skipping = True
            continue
        if skipping and _TOML_HEADER_RE.match(line):
            skipping = False
        if not skipping:
            kept_lines.append(line)

    prefix = "".join(kept_lines).rstrip()
    block = (
        "[mcp_servers.cellpose]\n"
        f"command = {json.dumps(executable)}\n"
        'args = ["-m", "cellpose_mcp"]\n'
        "startup_timeout_sec = 30\n"
        "tool_timeout_sec = 600\n"
        "\n"
        "[mcp_servers.cellpose.env]\n"
        'KMP_DUPLICATE_LIB_OK = "TRUE"\n'
        'OMP_NUM_THREADS = "1"\n'
    )
    updated = f"{prefix}\n\n{block}" if prefix else block
    _validate_toml(updated)
    return updated


def install_for_claude_desktop(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
    cowork: bool = False,
) -> bool:
    """Install cellpose-mcp for Claude Desktop and local Claude Cowork sessions."""
    config_path = get_claude_desktop_config_path()
    if config_path is None:
        print("❌ Could not determine Claude Desktop config file location.")
        return False

    config = _load_json_config(config_path, "mcpServers")
    if config is None:
        return False

    executable = _resolve_verified_python(python_path, env_name)
    if executable is None:
        return False

    config.setdefault("mcpServers", {})["cellpose"] = _stdio_entry(executable)
    if not _atomic_write_text(config_path, json.dumps(config, indent=2) + "\n"):
        return False

    label = "Claude Cowork / Claude Desktop" if cowork else "Claude Desktop"
    print(f"✅ Configured cellpose-mcp for {label}: {config_path}")
    print(f"   Python: {executable}")
    print("   Restart Claude Desktop completely, then ask: 'List available Cellpose models'")
    if cowork:
        print(
            "   Note: Cloud-hosted Cowork sessions require a remote HTTPS Custom Connector; "
            f"run `{executable} -m cellpose_mcp --transport streamable-http --stateless` "
            "behind an authenticated HTTPS tunnel to expose `/mcp`."
        )
    return True


def install_for_cursor(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
) -> bool:
    """Install cellpose-mcp configuration for Cursor."""
    config_path = get_cursor_config_path()
    if config_path is None:
        print("❌ Could not determine Cursor config file location.")
        return False

    config = _load_json_config(config_path, "mcpServers")
    if config is None:
        return False

    executable = _resolve_verified_python(python_path, env_name)
    if executable is None:
        return False

    config.setdefault("mcpServers", {})["cellpose"] = _stdio_entry(executable)
    if not _atomic_write_text(config_path, json.dumps(config, indent=2) + "\n"):
        return False

    print(f"✅ Configured cellpose-mcp for Cursor: {config_path}")
    print(f"   Python: {executable}")
    print("   Restart Cursor IDE, then ask: 'List available Cellpose models'")
    return True


def install_for_antigravity(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
) -> bool:
    """Install cellpose-mcp configuration for Antigravity."""
    config_path = get_antigravity_config_path()
    if config_path is None:
        print("❌ Could not determine Antigravity config file location.")
        return False

    config = _load_json_config(config_path, "mcpServers")
    if config is None:
        return False

    executable = _resolve_verified_python(python_path, env_name)
    if executable is None:
        return False

    config.setdefault("mcpServers", {})["cellpose"] = _stdio_entry(executable)
    if not _atomic_write_text(config_path, json.dumps(config, indent=2) + "\n"):
        return False

    print(f"✅ Configured cellpose-mcp for Antigravity: {config_path}")
    print(f"   Python: {executable}")
    print("   Reload MCP servers in Antigravity, then ask: 'List available Cellpose models'")
    return True


def install_for_codex(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
    project_dir: str | None = None,
) -> bool:
    """Install cellpose-mcp for Codex (CLI, IDE extension, and Desktop app)."""
    if project_dir is not None:
        project = Path(project_dir).expanduser().absolute()
        if not project.is_dir():
            print(f"❌ Project directory does not exist: {project}")
            return False

    config_path = get_codex_config_path(project_dir)
    try:
        existing_text = (
            config_path.read_text(encoding="utf-8") if config_path.exists() else ""
        )
        if existing_text.strip():
            _validate_toml(existing_text)
    except (OSError, ValueError) as exc:
        print(f"❌ Cannot read existing Codex config {config_path}: {exc}")
        return False

    executable = _resolve_verified_python(python_path, env_name)
    if executable is None:
        return False

    try:
        updated = _upsert_codex_toml(existing_text, executable)
    except ValueError as exc:
        print(f"❌ Cannot update Codex config {config_path}: {exc}")
        return False

    if not _atomic_write_text(config_path, updated, prefix=".config-"):
        return False

    scope = "project scope" if project_dir is not None else "user scope"
    print(f"✅ Configured cellpose-mcp for Codex ({scope}): {config_path}")
    print(f"   Python: {executable}")
    print("   Run `codex mcp list` or `/mcp` in Codex to verify the connection.")
    return True


def install_for_vscode(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
    project_dir: str | None = None,
) -> bool:
    """Install cellpose-mcp for native VS Code MCP (User or workspace ``mcp.json``)."""
    if project_dir is not None:
        project = Path(project_dir).expanduser().absolute()
        if not project.is_dir():
            print(f"❌ Project directory does not exist: {project}")
            return False

    config_path = get_vscode_native_config_path(project_dir)
    config = _load_json_config(config_path, "servers")
    if config is None:
        return False

    executable = _resolve_verified_python(python_path, env_name)
    if executable is None:
        return False

    config.setdefault("servers", {})["cellpose"] = _stdio_entry(
        executable, include_type=True
    )
    if not _atomic_write_text(config_path, json.dumps(config, indent=2) + "\n"):
        return False

    scope = "workspace" if project_dir is not None else "user"
    print(f"✅ Configured cellpose-mcp for VS Code ({scope} MCP config): {config_path}")
    print(f"   Python: {executable}")
    print("   Open VS Code Chat (Agent mode) and start the 'cellpose' MCP server.")
    return True


def install_for_cline(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
) -> bool:
    """Install cellpose-mcp for the VS Code Cline / Roo Cline extension."""
    config_path = get_vscode_config_path()
    if config_path is None:
        print("❌ Could not determine Cline/Roo Cline config file location.")
        return False

    config = _load_json_config(config_path, "mcpServers")
    if config is None:
        return False

    executable = _resolve_verified_python(python_path, env_name)
    if executable is None:
        return False

    config.setdefault("mcpServers", {})["cellpose"] = _stdio_entry(executable)
    if not _atomic_write_text(config_path, json.dumps(config, indent=2) + "\n"):
        return False

    print(f"✅ Configured cellpose-mcp for VS Code Cline/Roo Cline: {config_path}")
    print(f"   Python: {executable}")
    print("   Restart VS Code, open Cline/Roo Cline, and list available Cellpose models.")
    return True


def install_for_claude_code(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
    project_dir: str | None = None,
) -> bool:
    """Configure a Claude Code project without replacing unrelated MCP entries."""
    project = Path(project_dir).expanduser().absolute() if project_dir else Path.cwd()
    if not project.is_dir():
        print(f"❌ Project directory does not exist: {project}")
        return False
    config_path = project / ".mcp.json"
    config = _load_json_config(config_path, "mcpServers")
    if config is None:
        return False

    executable = _resolve_verified_python(python_path, env_name, cwd=project)
    if executable is None:
        return False

    config.setdefault("mcpServers", {})["cellpose"] = _stdio_entry(
        executable, include_type=True
    )
    if not _atomic_write_text(config_path, json.dumps(config, indent=2) + "\n"):
        return False

    print(f"✅ Configured cellpose-mcp for Claude Code (project scope): {config_path}")
    print(f"   Python: {executable}")
    print("   Start Claude Code in this project and approve the project MCP server.")
    print("   Run /mcp in Claude Code to check the connection, then list Cellpose models.")
    return True


def print_chatgpt_setup(
    python_path: str | None = None,
    env_name: str = "Cellpose_mcp",
) -> bool:
    """Verify the interpreter and print Streamable HTTP setup for ChatGPT."""
    executable = _resolve_verified_python(python_path, env_name)
    if executable is None:
        return False

    print("✅ Verified cellpose-mcp for ChatGPT (Work / Tasks / Custom Connectors).")
    print(f"   Python: {executable}")
    print("\n1. Start the Streamable HTTP MCP server locally (binds to loopback only):")
    print(
        f"   {executable} -m cellpose_mcp --transport streamable-http "
        "--host 127.0.0.1 --port 8000 --stateless"
    )
    print(
        "\n2. ChatGPT web, Work, and Tasks connect from OpenAI's cloud over HTTPS "
        "(they cannot launch local stdio commands directly). Expose "
        "http://127.0.0.1:8000/mcp through an authenticated HTTPS tunnel "
        "(such as OpenAI Secure MCP Tunnel, Cloudflare Tunnel, or ngrok) and add "
        "the resulting https://<host>/mcp URL as a Custom Connector in ChatGPT "
        "(Settings -> Apps & Connectors / Developer Mode)."
    )
    print(
        "\n3. For local Codex / ChatGPT Desktop workspace workflows, run instead:\n"
        "   cellpose-mcp-install codex"
    )
    return True


def main() -> None:
    """Main CLI entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Install cellpose-mcp for AI applications"
    )
    parser.add_argument(
        "app",
        choices=[
            "claude-desktop",
            "claude-cowork",
            "claude-code",
            "antigravity",
            "codex",
            "vscode",
            "cursor",
            "chatgpt",
            "cline",
            "roo-cline",
            "cline-vscode",
            "cline-cursor",
        ],
        help="AI application to configure",
    )
    parser.add_argument(
        "--python-path",
        type=str,
        help="Path to Python executable (auto-detected if not provided)",
    )
    parser.add_argument(
        "--env-name",
        type=str,
        default="Cellpose_mcp",
        help="Name of conda environment (default: Cellpose_mcp)",
    )
    parser.add_argument(
        "--project-dir",
        type=str,
        help=(
            "Project directory for workspace-scoped config "
            "(supported for claude-code, vscode, and codex)"
        ),
    )

    args = parser.parse_args()
    if args.project_dir is not None and args.app not in {
        "claude-code",
        "vscode",
        "codex",
    }:
        parser.error(
            "--project-dir is only supported for claude-code, vscode, and codex"
        )

    if args.app in ["cursor", "cline-cursor"]:
        success = install_for_cursor(args.python_path, args.env_name)
    elif args.app == "claude-desktop":
        success = install_for_claude_desktop(args.python_path, args.env_name)
    elif args.app == "claude-cowork":
        success = install_for_claude_desktop(
            args.python_path, args.env_name, cowork=True
        )
    elif args.app == "claude-code":
        success = install_for_claude_code(
            args.python_path, args.env_name, args.project_dir
        )
    elif args.app == "antigravity":
        success = install_for_antigravity(args.python_path, args.env_name)
    elif args.app == "codex":
        success = install_for_codex(
            args.python_path, args.env_name, args.project_dir
        )
    elif args.app == "vscode":
        success = install_for_vscode(
            args.python_path, args.env_name, args.project_dir
        )
    elif args.app in ["cline", "roo-cline", "cline-vscode"]:
        success = install_for_cline(args.python_path, args.env_name)
    elif args.app == "chatgpt":
        success = print_chatgpt_setup(args.python_path, args.env_name)
    else:
        print(f"❌ Unsupported application: '{args.app}'")
        success = False

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
