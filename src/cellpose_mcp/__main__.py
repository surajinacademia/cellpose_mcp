"""Main entry point for cellpose-mcp server."""

import argparse
import os
from collections.abc import Sequence

# Fix OpenMP threading conflicts that can cause model.eval() to hang.
# This must be set BEFORE importing cellpose or any libraries that use OpenMP.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for ``cellpose-mcp``."""
    from cellpose_mcp import __version__

    parser = argparse.ArgumentParser(
        prog="cellpose-mcp",
        description="Run the Cellpose 4 Model Context Protocol (MCP) server.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help=(
            "MCP transport to serve: 'stdio' for local clients (Claude Desktop, "
            "Claude Code, Antigravity, Codex, VS Code, Cursor) or "
            "'streamable-http' for HTTP clients and tunnels (ChatGPT Work/Tasks, "
            "Claude Cowork custom connectors)."
        ),
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface for streamable-http transport (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="TCP port for streamable-http transport (default: 8000).",
    )
    parser.add_argument(
        "--path",
        default="/mcp",
        help="URL path for streamable-http transport (default: /mcp).",
    )
    parser.add_argument(
        "--stateless",
        action="store_true",
        help=(
            "Run streamable-http in stateless mode (recommended for cloud "
            "connectors such as ChatGPT and Claude custom connectors)."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    """Run the Cellpose MCP server."""
    args = build_parser().parse_args(argv)
    from cellpose_mcp.server import mcp

    if args.transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
        return

    mcp.run(
        transport="streamable-http",
        host=args.host,
        port=args.port,
        path=args.path,
        stateless_http=args.stateless,
        show_banner=False,
    )


if __name__ == "__main__":
    main()
