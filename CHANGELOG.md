# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-29

### Breaking Changes

- Upgraded the backend requirement from `cellpose==3.1.1.2` to Cellpose 4 (`cellpose>=4.3,<5`).
  Use `cellpose-mcp==0.1.5` for Cellpose 3 or the removed tools.
- Removed the five tools whose backends were removed in Cellpose 4:
  `denoise_image`, `deblur_image`, `upsample_image`, `restore_and_segment`,
  and `estimate_cell_diameter`.
- Replaced `model_type` with `pretrained_model` (default `"cpsam_v2"`) across
  segmentation and training tools. The server rejects legacy Cellpose 3 model
  names. For checkpoint paths, it checks only that the file exists and leaves
  compatibility checks to Cellpose.
- Updated channel and axis validation for Cellpose 4: 1–3 channel images work
  in any channel order without Cellpose 3's `[cyto, nuclei]` pairing; images
  with more than 3 channels require selecting 1–3 distinct 1-based channel
  indices via `channels`; `segment_cells_3d` requires `z_axis` (and
  `channel_axis` for 4D volumes) and requires `stitch_threshold > 0` when
  `do_3d=False`.
- Updated `train_segmentation_model` defaults to Cellpose 4's AdamW defaults
  (`pretrained_model="cpsam_v2"`, `learning_rate=1e-5`, `weight_decay=0.1`,
  `batch_size=1`).

### Added

- Support for Cellpose 4 SAM models (`cpsam_v2`, `cpsam`) out of the box and
  runtime opt-in detection for user-installed `dinov3` (`cpdino`,
  `cpdino-vitb`), with optional `bsize` validation.
- Mapping of `invert=True` into Cellpose 4's `normalize={"normalize": True, "invert": True}`
  dictionary (rejecting `invert=True` when `normalize=False`).
- `cellpose-mcp` CLI transport flags (`--transport stdio|streamable-http`,
  `--host`, `--port`, `--path`, `--stateless`, `--version`) and explicit MCP
  tool annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`,
  `openWorldHint`). Local tests cover stdio and stateless Streamable HTTP.
- Updated `cellpose-mcp-install` with atomic config installers for Claude
  Desktop, Claude Cowork, Claude Code (`--project-dir`), Antigravity
  (`~/.gemini/config/mcp_config.json`), Codex (`~/.codex/config.toml` and
  `--project-dir`), native VS Code (`User/mcp.json` and `.vscode/mcp.json`),
  Cline/Roo Cline and Cursor. The ChatGPT command checks the Python import
  and prints setup instructions.
- Expanded `THIRD_PARTY_NOTICES.md` covering Cellpose (BSD-3-Clause),
  `segment_anything` (Apache-2.0), CC-BY-NC training-data terms for built-in
  weights, and Meta's custom DINOv3 License for optional user-installed `dinov3`.

### Changed

- Upgraded `fastmcp` to `>=3.4.0,<4` (avoiding deprecated `authlib.jose` usage)
  and added `pydantic>=2,<3`.
- Scoped `evaluation/pilot-2026-10` in the README to the `0.1.x` / Cellpose 3 baseline.

### Fixed

- Fixed cell counts for 2D, 3D and batch masks with no background pixels.

## [0.1.5] - 2026-08-17

### Fixed

- Server startup with fresh installations by pinning the restoration-compatible
  Cellpose 3.1.1.2 release.
- Cellpose 3 model selection for denoising, deblurring, and upsampling.
- Combined restoration and segmentation arguments and return-value handling.
- Cellpose 3 segmentation and diameter result handling.
- Pretrained model identifiers that previously caused silent `cyto3` fallback.
- Training results now report the model path written by Cellpose.
- Python 3.10 installation on macOS now avoids an incompatible SciPy wheel.

### Changed

- Default segmentation and diameter models now use `cyto3`, the compatible
  Cellpose 3 model.
- Upsampling accepts the tested 2x and 4x factors.
- Supported Python versions are limited to the tested 3.10 through 3.12 range.
- Cellpose 4 support is deferred because Cellpose-SAM does not provide the
  restoration API exposed by this server.

## [0.1.4] - 2026-04-11

### Fixed

- FastMCP compatibility when tool decorators do not expose ``.fn`` on the wrapped callable (import-time crash under `uv run` / recent FastMCP versions).
- ``cellpose_mcp.server`` now re-exports ``mcp`` so ``import cellpose_mcp`` and the CLI entry point resolve the shared FastMCP instance.

### Added

- GitHub Actions workflow (Ruff + pytest on Python 3.10–3.12).
- Smoke tests for package import, ``mcp`` singleton identity, and tool unwrapping.

### Changed

- Pinned ``fastmcp`` to ``>=2.10.3,<3`` until the project is tested on FastMCP 3.x.

## [0.1.0] - 2026-02-10

### 🎉 First Release

This is the first stable release of **Cellpose-MCP**, a Model Context Protocol (MCP) server that enables AI assistants to perform Cellpose cell segmentation through natural language commands.

### Added

#### Core Functionality
- **13+ MCP Tools** for comprehensive Cellpose functionality:
  - `segment_cells_2d` - Segment cells in 2D images
  - `segment_cells_3d` - Segment cells in 3D volumes
  - `segment_cells_batch` - Batch process multiple images with parallel execution
  - `denoise_image` - Denoise microscopy images
  - `deblur_image` - Deblur microscopy images
  - `upsample_image` - Upsample low-resolution images
  - `restore_and_segment` - Combined restoration + segmentation
  - `train_segmentation_model` - Train custom segmentation models
  - `train_restoration_model` - Train custom restoration models
  - `list_available_models` - List all 19 pretrained Cellpose models
  - `estimate_cell_diameter` - Estimate cell diameter from images
  - `save_masks` - Save masks in various formats
  - `load_image_info` - Get image metadata

#### Supported AI Applications
- ✅ **Cursor IDE** - Full support with auto-configuration
- ✅ **Claude Desktop** - Full support with auto-configuration
- ✅ **Claude Code** - Full support (manual or auto-config)
- ✅ **VS Code** - Full support via Cline/Roo Cline extension
- 🔄 **Antigravity** - Under development

#### Technical Highlights
- Thread-safe, async FastMCP backend for non-blocking operations
- Seamless integration with Napari for visualization workflows
- Support for multiple image formats (TIFF, PNG, NPY)
- 19 pretrained Cellpose models available
- GPU acceleration support enabled by default
- Auto-installation CLI tool (`cellpose-mcp-install`) for easy setup

#### Documentation
- Comprehensive README with quick start guide
- Detailed release notes (RELEASE_NOTES_v0.1.0.md)
- Research poster showcasing capabilities
- Demo images and segmentation examples

### Installation

```bash
pip install cellpose-mcp
```

### Quick Setup

After installation, configure your AI application:

```bash
# For Cursor IDE
cellpose-mcp-install cursor

# For Claude Desktop
cellpose-mcp-install claude-desktop

# For VS Code
cellpose-mcp-install vscode

# For other applications
cellpose-mcp-install --help
```

### Requirements

- Python 3.10 or higher
- Cellpose 3.0+
- See [pyproject.toml](pyproject.toml) for complete dependency list

### Links

- **Repository**: https://github.com/surajinacademia/cellpose_mcp
- **Documentation**: [README.md](README.md)
- **Issues**: https://github.com/surajinacademia/cellpose_mcp/issues
- **Detailed Release Notes**: [RELEASE_NOTES_v0.1.0.md](RELEASE_NOTES_v0.1.0.md)

### Acknowledgments

This project was inspired by [napari-mcp](https://github.com/royerlab/napari-mcp) and builds upon the excellent [Cellpose](https://github.com/MouseLand/cellpose) segmentation library. Special thanks to:

- [Napari MCP](https://github.com/royerlab/napari-mcp) by royerlab
- [Cellpose](https://github.com/MouseLand/cellpose) team
- [FastMCP](https://github.com/jlowin/fastmcp) for the MCP framework
- [Anthropic](https://www.anthropic.com/) for Claude and MCP development

---

## [0.1.3] - 2026-02-10

### Fixed

- Documentation links on PyPI now use full GitHub URLs so "Release Notes" and "Changelog" work correctly on the [PyPI project page](https://pypi.org/project/cellpose-mcp/).

### Changed

- README: Release Notes and Changelog links point to GitHub (e.g. `https://github.com/surajinacademia/cellpose_mcp/blob/main/CHANGELOG.md`).

---

## [0.1.2] - 2026-02-10

### Changed

- **License**: Added Cellpose/HHMI copyright acknowledgment to LICENSE for BSD-3-Clause compliance.
- LICENSE wording updated to use plural "copyright holders" / "their" where appropriate.

---

## [0.1.1] - 2026-02-10

### Fixed

- Images in README now display correctly on PyPI by using GitHub raw content URLs for poster and demo images.

### Added

- PyPI badge in README linking to [pypi.org/project/cellpose-mcp/](https://pypi.org/project/cellpose-mcp/).

---

[0.1.0]: https://github.com/surajinacademia/cellpose_mcp/releases/tag/v0.1.0
[0.1.1]: https://github.com/surajinacademia/cellpose_mcp/releases/tag/v0.1.1
[0.1.2]: https://github.com/surajinacademia/cellpose_mcp/releases/tag/v0.1.2
[0.1.3]: https://github.com/surajinacademia/cellpose_mcp/releases/tag/v0.1.3
[0.1.4]: https://github.com/surajinacademia/cellpose_mcp/releases/tag/v0.1.4
[0.1.5]: https://github.com/surajinacademia/cellpose_mcp/releases/tag/v0.1.5
