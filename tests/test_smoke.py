"""Fast import, annotation, transport, and wiring checks (no segmentation runs)."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
import types

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.mark.smoke
def test_package_import_avoids_deprecated_authlib_api() -> None:
    """Catch dependency import warnings in a fresh process, before module caching."""
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-c",
            (
                "import warnings; "
                "from authlib.deprecate import AuthlibDeprecationWarning; "
                "warnings.simplefilter('error', AuthlibDeprecationWarning); "
                "import cellpose_mcp"
            ),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.smoke
def test_package_import_exposes_mcp() -> None:
    """Top-level package import must succeed and expose a FastMCP instance."""
    import cellpose_mcp

    assert cellpose_mcp.mcp is not None
    assert hasattr(cellpose_mcp.mcp, "run")


@pytest.mark.smoke
def test_mcp_singleton_matches_mcp_instance() -> None:
    """Server re-export must be the same object as the shared FastMCP instance."""
    from cellpose_mcp.mcp_instance import mcp as from_instance
    from cellpose_mcp.server import mcp as from_server

    assert from_server is from_instance


@pytest.mark.smoke
def test_tools_are_plain_callables_after_unwrap() -> None:
    """Public tool names must be plain functions; MCP may wrap as ``FunctionTool``."""
    from cellpose_mcp import tools

    assert isinstance(tools.segment_cells_2d, types.FunctionType)
    wrapped = tools._segment_cells_2d_tool
    assert getattr(wrapped, "fn", wrapped) is tools.segment_cells_2d


@pytest.mark.smoke
async def test_mcp_server_registers_exactly_the_cellpose_4_tools_with_annotations() -> (
    None
):
    """All 7 Cellpose 4 tools must be registered with explicit MCP annotations."""
    from cellpose_mcp import mcp

    expected = {
        "load_image_info",
        "list_available_models",
        "segment_cells_2d",
        "segment_cells_3d",
        "segment_cells_batch",
        "save_masks",
        "train_segmentation_model",
    }
    read_only = {"load_image_info", "list_available_models"}
    async with Client(mcp) as client:
        listed = await client.list_tools()

    by_name = {tool.name: tool for tool in listed}
    assert set(by_name) == expected
    for name, tool in by_name.items():
        ann = tool.annotations
        assert ann is not None, f"missing MCP tool annotations on {name}"
        assert ann.readOnlyHint is (name in read_only)
        assert ann.destructiveHint is False
        assert ann.openWorldHint is False
        assert ann.idempotentHint is (name != "train_segmentation_model")


@pytest.mark.smoke
def test_cli_help_version_and_transport_options() -> None:
    """Server CLI must handle --help, --version, and transport flags without hanging."""
    from cellpose_mcp import __version__
    from cellpose_mcp.__main__ import build_parser

    help_res = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "cellpose_mcp", "--help"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert help_res.returncode == 0, help_res.stderr
    assert "streamable-http" in help_res.stdout

    ver_res = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "cellpose_mcp", "--version"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert ver_res.returncode == 0, ver_res.stderr
    assert __version__ in ver_res.stdout

    default_args = build_parser().parse_args([])
    assert default_args.transport == "stdio"

    http_args = build_parser().parse_args(
        [
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            "8123",
            "--path",
            "/mcp",
            "--stateless",
        ]
    )
    assert http_args.transport == "streamable-http"
    assert http_args.host == "127.0.0.1"
    assert http_args.port == 8123
    assert http_args.path == "/mcp"
    assert http_args.stateless is True


@pytest.mark.smoke
async def test_stdio_subprocess_round_trip() -> None:
    """Verify real stdio MCP protocol handshake and tool execution."""
    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "cellpose_mcp"],
        env={"KMP_DUPLICATE_LIB_OK": "TRUE", "OMP_NUM_THREADS": "1"},
    )
    async with Client(transport) as client:
        tools_list = await client.list_tools()
        assert len(tools_list) == 7
        result = await client.call_tool("list_available_models", {})
        assert not result.is_error
        assert result.data["default_model"] == "cpsam_v2"


@pytest.mark.smoke
async def test_streamable_http_stateless_round_trip() -> None:
    """Verify stateless Streamable HTTP MCP endpoint for remote connectors."""
    port = _free_tcp_port()
    proc = subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            "-m",
            "cellpose_mcp",
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--path",
            "/mcp",
            "--stateless",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                _, err = proc.communicate(timeout=5)
                pytest.fail(f"streamable-http server exited early: {err}")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("streamable-http server did not start listening in time")

        async with Client(f"http://127.0.0.1:{port}/mcp") as client:
            tools_list = await client.list_tools()
            assert len(tools_list) == 7
            assert all(t.annotations is not None for t in tools_list)
            result = await client.call_tool("list_available_models", {})
            assert not result.is_error
            assert result.data["default_model"] == "cpsam_v2"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
