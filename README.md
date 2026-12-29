# Cellpose MCP Server

[![CI](https://github.com/surajinacademia/cellpose_mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/surajinacademia/cellpose_mcp/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/cellpose-mcp.svg)](https://pypi.org/project/cellpose-mcp/)
[![License: BSD-3-Clause](https://img.shields.io/badge/License-BSD_3--Clause-blue.svg)](https://github.com/surajinacademia/cellpose_mcp/blob/main/LICENSE)

**Cellpose MCP 0.2.0** lets an MCP client segment 2D images and 3D stacks with [Cellpose 4](https://github.com/MouseLand/cellpose), process lists of images and fine-tune models. The badges above track public builds and releases.

| Raw image | Segmented by the assistant |
| --- | --- |
| ![Fluorescence image with green cytoplasm and blue nuclei](https://raw.githubusercontent.com/surajinacademia/cellpose_mcp/main/poster/poster_images/img00.png) | ![The same image with each cell outlined and its centre marked](https://raw.githubusercontent.com/surajinacademia/cellpose_mcp/main/poster/poster_images/img00_annotated_overlay.png) |

A one-page [walkthrough poster (PDF)](https://github.com/surajinacademia/cellpose_mcp/blob/main/walkthrough/poster.pdf) walks you step by step from setup to your first results, for people who use AI apps but do not code.

## Install

Use a fresh environment with Python 3.10–3.12.

```bash
python -m pip install "cellpose-mcp==0.2.0"
python -m cellpose_mcp --version
```

The expected version is `0.2.0`. This version requires `cellpose>=4.3,<5` and `fastmcp>=3.4.0,<4`. Allow for a model weight download on first use.

## Connect

### Local clients (`stdio`)

Choose one installer target below. For example, to configure Codex for the current project using the active Python environment, run

```bash
cellpose-mcp-install codex --project-dir . --python-path "$(python -c 'import sys; print(sys.executable)')"
```

The installer checks that Python can import `cellpose_mcp`, then adds or replaces the client's `cellpose` entry. The client launches the server with that interpreter and `-m cellpose_mcp`. Without `--python-path`, the installer looks for the Conda environment named by `--env-name` (default `Cellpose_mcp`), then falls back to the installer's interpreter.

```bash
cellpose-mcp-install claude-desktop   # Claude Desktop
cellpose-mcp-install claude-cowork    # Local Claude Cowork (via Claude Desktop)
cellpose-mcp-install claude-code      # Claude Code project .mcp.json (--project-dir optional)
cellpose-mcp-install antigravity      # Antigravity (~/.gemini/config/mcp_config.json)
cellpose-mcp-install codex            # Codex CLI, IDE extension, and Desktop (~/.codex/config.toml)
cellpose-mcp-install vscode           # Native VS Code MCP (User mcp.json, or .vscode/mcp.json with --project-dir)
cellpose-mcp-install cursor           # Cursor (usually ~/.cursor/mcp.json)
cellpose-mcp-install cline            # VS Code Cline / Roo Cline extension
```

Only `codex`, `vscode` and `claude-code` accept `--project-dir`. It selects the project's `.codex/config.toml`, `.vscode/mcp.json` or `.mcp.json`, respectively. Claude Code defaults to the current project. Codex and VS Code default to user settings. Reload the client and ask it to call `list_available_models` to check the connection.

### Manual setup

Use the full path to the environment's `cellpose-mcp` executable if the client cannot find it on `PATH`. Merge the example into the existing configuration.

**VS Code (native MCP in Chat / Agent mode)** uses top-level `"servers"` in `~/Library/Application Support/Code/User/mcp.json` (macOS), `%APPDATA%\Code\User\mcp.json` (Windows), `~/.config/Code/User/mcp.json` (Linux), or workspace `.vscode/mcp.json`:

```json
{
  "servers": {
    "cellpose": {
      "type": "stdio",
      "command": "cellpose-mcp",
      "env": { "KMP_DUPLICATE_LIB_OK": "TRUE", "OMP_NUM_THREADS": "1" }
    }
  }
}
```

**Claude Desktop, local Claude Cowork, Antigravity, Cursor, and Claude Code** use `"mcpServers"`:

```json
{
  "mcpServers": {
    "cellpose": {
      "command": "cellpose-mcp",
      "env": { "KMP_DUPLICATE_LIB_OK": "TRUE", "OMP_NUM_THREADS": "1" }
    }
  }
}
```

### Streamable HTTP

For clients that connect by URL, start the server separately.

```bash
cellpose-mcp --transport streamable-http --host 127.0.0.1 --port 8000 --stateless
```

The default endpoint is `http://127.0.0.1:8000/mcp`. Use `--path` to change the route. For remote access, keep the loopback binding and put an authenticated HTTPS proxy or tunnel in front of the server. The server configures no authentication of its own. Only allow trusted clients to access it. Tools can read and write files with the server process's permissions.

`cellpose-mcp-install chatgpt` checks the Python import and prints instructions. It does not start a server, create a tunnel or register a connector. The local HTTP test covers a stateless MCP connection on loopback. It does not verify a hosted connector.

## Tools

Use paths accessible on the **server machine**. Passing a path does not upload a file.

| Tool | What it does |
| --- | --- |
| `load_image_info` | Reads shape, dimension count and data type. Channel and 3D flags are guesses based on shape. Pixel size is unset. |
| `list_available_models` | Lists built-in names and checks for the optional `dinov3` package. It does not load weights or run inference. |
| `segment_cells_2d` | Writes a label mask for one plane and returns its path, shape and cell count. |
| `segment_cells_3d` | Segments a volume in 3D by default. For slice stitching, set `do_3d=False` and `stitch_threshold > 0`. |
| `segment_cells_batch` | Processes an explicit list of 2D `image_paths` with one model. Check each result for errors. `batch_size` counts tiles. |
| `save_masks` | Reads an existing mask and writes a copy (TIFF by default), outline PNG and overlay PNG. Supply `image_path` for the background. |
| `train_segmentation_model` | Fine-tunes a model from paired images and masks and returns `model_path`. |

Segmentation writes masks beside each input as `<stem>_masks<suffix>` or `<stem>_masks_3d<suffix>`. Set `output_path` for one image or `output_dir` for a batch. Matching filenames in a shared output directory can overwrite one another. Check for `error` before interpreting a zero count.

### Image axes and limits

Use the shape returned by `load_image_info` and confirm the axis order from your acquisition settings. Axis positions start at **0**. Channel selections start at **1**.

| Image layout | Segmentation arguments |
| --- | --- |
| Grayscale plane `(Y, X)` | Omit both axes |
| Multichannel plane `(Y, X, C)` | `channel_axis=-1` |
| Grayscale stack `(Z, Y, X)` | `z_axis=0`, omit `channel_axis` |
| Multichannel stack `(Z, C, Y, X)` | `z_axis=0`, `channel_axis=1` |

Each spatial dimension, including Z for stacks, must have at least two samples. Select one time point before segmentation. For 1–3 channels, omit `channels` to use them all in any order. For more than three, select 1–3 distinct channels, for example `channels=[1, 4]`. Inversion requires `normalize=True`.

- **Previews** use a single 2D slice for volume masks. `save_flows` is reserved and writes no flow files.
- **Training** requires `train_dir`, `train_labels_dir` and `model_name`. Use paired filenames such as `sample_img.tif` and `sample_masks.tif`. Separate directories require symlink support. Supply both `test_dir` and `test_labels_dir` to include test data.

## Use

> List the available Cellpose models, then segment the cells in `/data/sample.tif` with `cpsam_v2` and save the masks next to it.

> Segment the 3D stack `/data/volume.tif` (`z_axis=0`) and report how many cells were found.

## Migrating from Cellpose 3

- Replace `model_type` with `pretrained_model` for segmentation and training. Choose `cpsam_v2` (default), `cpsam` or a compatible Cellpose 4 checkpoint path. The server checks that a file exists but cannot establish compatibility from its name. For built-in SAM models, omit `bsize` or use 256.
- Optional `cpdino` and `cpdino-vitb` models allow adjustable `bsize`. They require a separate [dinov3 installation](https://github.com/facebookresearch/dinov3) under [Meta's DINOv3 License](https://github.com/facebookresearch/dinov3/blob/main/LICENSE.md).
- Replace the old cytoplasm/nucleus channel pair with the channel selection above. Zero is invalid as a channel index.
- `diameter=0` keeps native resolution. A positive diameter in pixels requests rescaling. With zero input, the returned diameter is a model reference value or zero, never an image measurement.

For Cellpose 3.1.1.2, legacy models such as `cyto3` and `nuclei`, or the removed tools `estimate_cell_diameter`, `denoise_image`, `deblur_image`, `upsample_image` and `restore_and_segment`, use a separate environment with

```bash
python -m pip install "cellpose-mcp==0.1.5"
```

## Historical evaluation (Cellpose 3 only)

An earlier pilot evaluated `cellpose-mcp` `0.1.x` (Cellpose 3) with a Codex agent across 12 segmentation tasks on six annotated nuclei images from the public BBBC039 dataset, three times each, alongside a direct Cellpose script. The agent completed all 36 workflows, its masks were pixel-identical to the direct script's in all 30 paired outputs, and it asked for clarification or refused correctly whenever a task required it. Against the annotations, Cellpose 3 reached an object F1 of 0.93–0.97 on five images and 0.44 on one sparse image, in both arms. The [evaluation](https://github.com/surajinacademia/cellpose_mcp/tree/main/evaluation/pilot-2026-10) has the design, the per-run and per-image scores, and the limits for that `0.1.x` / Cellpose 3 baseline.

## Development

To install development dependencies and run the non-slow tests from this checkout, use

```bash
python -m pip install -e '.[test,dev]'
python -m pytest -m 'not slow'
```

See the [changelog](CHANGELOG.md) for the changes in this release.

## Credits and license

Built on [Cellpose](https://github.com/MouseLand/cellpose) by Carsen Stringer, Marius Pachitariu, and colleagues; please cite Cellpose when you publish results. [napari-mcp](https://github.com/royerlab/napari-mcp) by the Royer lab inspired the design, and the server uses [FastMCP](https://github.com/jlowin/fastmcp). Written by [Suraj Sahu](https://physics.ucmerced.edu/content/suraj-sahu), University of California, Merced.

The server code is BSD-3-Clause; see [LICENSE](https://github.com/surajinacademia/cellpose_mcp/blob/main/LICENSE). Cellpose's runtime dependencies (`segment_anything` under Apache-2.0), built-in model weights (trained on CC-BY-NC data), optional user-installed `dinov3` (Meta's DINOv3 License), and the example images keep their own terms; see [THIRD_PARTY_NOTICES.md](https://github.com/surajinacademia/cellpose_mcp/blob/main/THIRD_PARTY_NOTICES.md).
