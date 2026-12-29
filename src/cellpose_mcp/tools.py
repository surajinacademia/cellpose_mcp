"""MCP tools for Cellpose 4 cell segmentation and training."""

import os

# Fix OpenMP threading conflicts that can cause model.eval() to hang.
# This must be set BEFORE importing cellpose or any libraries that use OpenMP.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import importlib.util
from pathlib import Path
from typing import Any

import numpy as np
from cellpose import io, models
from pydantic import StrictInt

# Import the shared MCP instance
from cellpose_mcp.mcp_instance import mcp


def _unwrap_mcp_tool(wrapped: Any) -> Any:
    """Return the plain Python callable behind an MCP tool wrapper.

    FastMCP historically attached the original function as ``wrapped.fn``; some
    versions register the bare function instead, which has no ``.fn`` attribute.
    """
    inner = getattr(wrapped, "fn", None)
    if inner is not None:
        return inner
    return getattr(wrapped, "__wrapped__", wrapped)


# Built-in Cellpose 4 models.
# SAM models work out of the box (cellpose is BSD-3-Clause, segment-anything is Apache-2.0).
# DINO models require the optional third-party ``dinov3`` package (Meta's custom DINOv3 License).
SAM_MODELS = ["cpsam_v2", "cpsam"]
DINO_MODELS = ["cpdino", "cpdino-vitb"]
PRETRAINED_MODELS = SAM_MODELS + DINO_MODELS
DEFAULT_MODEL = "cpsam_v2"
SAM_TILE_SIZE = 256
DINO_DEFAULT_TILE_SIZE = 384
MAX_CELLPOSE4_CHANNELS = 3


def _dinov3_available() -> bool:
    """Return True when the optional user-installed ``dinov3`` package is present."""
    return importlib.util.find_spec("dinov3") is not None


def _available_builtin_models() -> list[str]:
    """Return built-in models runnable in the current environment."""
    return list(SAM_MODELS) + (list(DINO_MODELS) if _dinov3_available() else [])


def _require_pretrained_model(pretrained_model: str) -> None:
    """Validate a built-in Cellpose 4 model identifier or existing model file."""
    if not isinstance(pretrained_model, str) or not pretrained_model.strip():
        raise ValueError("pretrained_model must be a non-empty model name or file path")
    if pretrained_model in SAM_MODELS:
        return
    if pretrained_model in DINO_MODELS:
        if not _dinov3_available():
            raise ValueError(
                f"model {pretrained_model!r} requires the optional 'dinov3' package, "
                "which is not installed. Installing 'dinov3' from "
                "https://github.com/facebookresearch/dinov3 is governed by Meta's "
                "custom DINOv3 License (see THIRD_PARTY_NOTICES.md). Install it "
                "separately if you accept those terms, or use 'cpsam_v2' or 'cpsam'."
            )
        return
    if Path(pretrained_model).is_file():
        return

    choices = ", ".join(_available_builtin_models())
    raise ValueError(
        f"unsupported pretrained_model {pretrained_model!r}; choose one of: "
        f"{choices} (or pass a Cellpose 4 model file path). Cellpose 3 models "
        "require cellpose-mcp==0.1.5."
    )


def _validate_bsize(pretrained_model: str, bsize: int | None) -> int | None:
    """Validate optional tile size against Cellpose 4 backbone constraints."""
    if bsize is None:
        return None
    if isinstance(bsize, bool) or not isinstance(bsize, (int, np.integer)) or bsize <= 0:
        raise ValueError("bsize must be a positive integer")
    size = int(bsize)
    if pretrained_model in SAM_MODELS and size != SAM_TILE_SIZE:
        raise ValueError(
            f"bsize={size} is not supported for SAM model {pretrained_model!r}; "
            f"SAM models require bsize={SAM_TILE_SIZE} (or None)"
        )
    return size


def _build_normalize_arg(normalize: bool, invert: bool) -> bool | dict[str, Any]:
    """Build the Cellpose 4 ``normalize`` argument from boolean flags."""
    if invert:
        if not normalize:
            raise ValueError("invert=True requires normalize=True in Cellpose 4")
        return {"normalize": True, "invert": True}
    return normalize


def _unpack_cellpose_model_result(result: Any) -> tuple[Any, Any, Any]:
    """Unpack the Cellpose 4 ``CellposeModel.eval`` result.

    Cellpose 4 returns ``(masks, flows, styles)`` from ``CellposeModel.eval``.
    ``styles`` is a zero array kept for compatibility, not a diameter estimate.
    """
    if not isinstance(result, tuple):
        return result, None, None
    if len(result) != 3:
        raise ValueError(
            "CellposeModel.eval returned "
            f"{len(result)} values; expected masks, flows, and styles"
        )
    return result


def _finite_scalar(value: Any) -> float | None:
    """Return the first finite numeric value, or ``None`` when unavailable."""
    if value is None:
        return None
    try:
        # Handle torch tensors/parameters (including bfloat16) without importing torch.
        if hasattr(value, "detach") and hasattr(value, "cpu"):
            detached = value.detach().cpu()
            if hasattr(detached, "float"):
                detached = detached.float()
            value = detached.numpy()
        values = np.asarray(value).reshape(-1)
        if values.size == 0:
            return None
        numeric_value = float(values[0])
    except (TypeError, ValueError):
        return None
    return numeric_value if np.isfinite(numeric_value) else None


def _reported_diameter(requested_diameter: float, model: Any) -> float:
    """Report an explicit diameter or the model's documented reference diameter."""
    requested_value = _finite_scalar(requested_diameter)
    if requested_value is not None and requested_value > 0:
        return requested_value

    for target in (model, getattr(model, "net", None)):
        if target is None:
            continue
        for attribute in ("diam_mean", "diam_labels"):
            model_value = _finite_scalar(getattr(target, attribute, None))
            if model_value is not None and model_value > 0:
                return model_value
    return 0.0


def _count_cells(masks: np.ndarray) -> int:
    """Count distinct positive labels whether or not background is present."""
    return int(np.count_nonzero(np.unique(masks) > 0))


def _flow_quality(flows: Any) -> float:
    """Return a best-effort mean cell-probability score from Cellpose flows."""
    if not isinstance(flows, (list, tuple)) or len(flows) <= 2:
        return 0.0
    quality = _finite_scalar(np.mean(flows[2]))
    return quality if quality is not None else 0.0


def _validate_axis(axis: Any, ndim: int, name: str) -> int:
    """Validate a strict integer axis index for an array of rank ``ndim``."""
    if (
        isinstance(axis, bool)
        or not isinstance(axis, (int, np.integer))
        or not -ndim <= int(axis) < ndim
    ):
        raise ValueError(f"{name} must be an integer from {-ndim} to {ndim - 1}")
    normalized = int(axis)
    return normalized + ndim if normalized < 0 else normalized


def _select_channels(image: np.ndarray, channels: list[int] | None) -> np.ndarray:
    """Select 1 to 3 channels from a channel-last array without silent truncation."""
    n_channels = int(image.shape[-1])
    if channels is None:
        if n_channels > MAX_CELLPOSE4_CHANNELS:
            raise ValueError(
                f"image has {n_channels} channels, but Cellpose 4 accepts at most "
                f"{MAX_CELLPOSE4_CHANNELS} channels; specify channels as 1 to "
                f"{MAX_CELLPOSE4_CHANNELS} distinct 1-based channel indices from 1 "
                f"to {n_channels}"
            )
        return image

    if (
        not isinstance(channels, (list, tuple))
        or not 1 <= len(channels) <= MAX_CELLPOSE4_CHANNELS
        or any(
            isinstance(channel, bool)
            or not isinstance(channel, (int, np.integer))
            or not 1 <= int(channel) <= n_channels
            for channel in channels
        )
    ):
        raise ValueError(
            f"channels must contain 1 to {MAX_CELLPOSE4_CHANNELS} integer 1-based "
            f"indices from 1 to {n_channels} (Cellpose 4 does not use 0-based "
            "channel placeholders)"
        )

    normalized = [int(channel) for channel in channels]
    if len(set(normalized)) != len(normalized):
        raise ValueError("channels must not contain duplicate indices")

    return np.ascontiguousarray(image[..., [channel - 1 for channel in normalized]])


def _prepare_2d_image(
    image: np.ndarray, channels: list[int] | None, channel_axis: int | None
) -> np.ndarray:
    """Validate a single XY plane and return a channel-last array with 1-3 channels."""
    if image.ndim not in (2, 3):
        raise ValueError(
            f"expected a 2D image or a 2D multichannel image, got shape {image.shape}; "
            "choose a single Z/time plane or use segment_cells_3d for 3D volumes"
        )
    if image.size == 0:
        raise ValueError(f"image is empty: shape {image.shape}")
    if image.ndim == 2:
        if channel_axis is not None:
            raise ValueError("channel_axis must be omitted for a 2D (Y, X) image")
        image = image[..., np.newaxis]
    else:
        if channel_axis is None:
            raise ValueError(
                f"ambiguous image shape {image.shape}; specify channel_axis=0 for "
                "(C, Y, X) or channel_axis=-1 for (Y, X, C); "
                "use segment_cells_3d if this is a 3D Z-stack"
            )
        axis = _validate_axis(channel_axis, 3, "channel_axis")
        image = np.moveaxis(image, axis, -1)

    if min(image.shape[:2]) < 2:
        # Cellpose 4 squeezes masks in eval(), so singleton spatial axes cannot be preserved.
        raise ValueError("both spatial dimensions must contain at least two pixels")

    return _select_channels(image, channels)


def _prepare_3d_image(
    image: np.ndarray,
    z_axis: int | None,
    channel_axis: int | None,
    channels: list[int] | None,
) -> np.ndarray:
    """Validate a 3D/4D volume and return a (Z, Y, X, C) array with 1-3 channels."""
    if image.ndim not in (3, 4):
        raise ValueError(
            f"expected a 3D grayscale volume or 4D multichannel volume, got shape "
            f"{image.shape}; use segment_cells_2d for 2D images"
        )
    if image.size == 0:
        raise ValueError(f"image is empty: shape {image.shape}")
    if z_axis is None:
        raise ValueError(
            f"z_axis is required for 3D volume with shape {image.shape} "
            "(for example, z_axis=0 for (Z, Y, X) or (Z, C, Y, X))"
        )

    z_idx = _validate_axis(z_axis, image.ndim, "z_axis")
    if image.ndim == 3:
        if channel_axis is not None:
            raise ValueError("channel_axis must be omitted for a 3D grayscale volume")
        reordered = np.moveaxis(image, z_idx, 0)[..., np.newaxis]
    else:
        if channel_axis is None:
            raise ValueError(
                f"channel_axis is required for 4D volume with shape {image.shape} "
                "(for example, channel_axis=1 for (Z, C, Y, X) or channel_axis=-1 "
                "for (Z, Y, X, C))"
            )
        c_idx = _validate_axis(channel_axis, 4, "channel_axis")
        if z_idx == c_idx:
            raise ValueError("z_axis and channel_axis must refer to different axes")
        spatial_axes = [idx for idx in range(4) if idx not in (z_idx, c_idx)]
        reordered = np.transpose(image, (z_idx, spatial_axes[0], spatial_axes[1], c_idx))

    if min(reordered.shape[:3]) < 2:
        # Cellpose 4 squeezes masks in eval(), so singleton Z/Y/X axes collapse.
        raise ValueError(
            "all 3D volume dimensions (Z, Y, X) must contain at least two pixels; "
            "use segment_cells_2d for a single plane"
        )

    return _select_channels(reordered, channels)


_READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
_WRITE_IDEMPOTENT_ANNOTATIONS = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
_TRAIN_ANNOTATIONS = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}


@mcp.tool(annotations=_WRITE_IDEMPOTENT_ANNOTATIONS)
def segment_cells_2d(
    image_path: str,
    pretrained_model: str = DEFAULT_MODEL,
    diameter: float = 0,
    channels: list[StrictInt] | None = None,
    flow_threshold: float = 0.4,
    cellprob_threshold: float = 0.0,
    min_size: int = 15,
    gpu: bool = True,
    augment: bool = False,
    normalize: bool = True,
    invert: bool = False,
    output_path: str | None = None,
    channel_axis: StrictInt | None = None,
    bsize: StrictInt | None = None,
) -> dict[str, Any]:
    """Segment cells in a 2D microscopy image using Cellpose 4.

    Args:
        image_path: Path to input image file (TIFF, PNG, etc.).
        pretrained_model: Built-in Cellpose 4 model (``cpsam_v2``, ``cpsam``, or
            ``cpdino`` / ``cpdino-vitb`` when the optional ``dinov3`` package is
            installed) or path to a user-trained Cellpose 4 model file.
        diameter: Optional expected cell diameter in pixels for rescaling relative
            to 30 px (0 = run at native resolution without rescaling).
        channels: Optional list of 1 to 3 distinct 1-based channel indices to pass
            to Cellpose 4. Omit for 1-3 channel images to use all channels in any
            order; required when the image has more than 3 channels.
        flow_threshold: Flow error threshold (higher keeps more masks).
        cellprob_threshold: Cell probability threshold (higher keeps fewer masks).
        min_size: Minimum cell size in pixels.
        gpu: Whether to use GPU/MPS acceleration when available.
        augment: Use test-time augmentation (overlapping tiles with flips).
        normalize: Normalize image intensities (1st-99th percentiles).
        invert: Invert normalized intensities (for dark objects on bright background;
            requires ``normalize=True``).
        output_path: Optional path to save masks (default: ``<stem>_masks<suffix>``).
        channel_axis: Required for 3D arrays: 0 for (C, Y, X), -1 for (Y, X, C).
            Omit for 2D grayscale images.
        bsize: Optional tile size in pixels. Must be 256 (or None) for SAM models
            (``cpsam_v2``, ``cpsam``); defaults to 384 and is adjustable for DINO models.

    Returns
    -------
        Dictionary with segmentation results including ``cells_detected``,
        ``output_path``, ``diameter``, ``mask_shape``, ``flow_quality``, and
        ``pretrained_model``.
    """
    try:
        _require_pretrained_model(pretrained_model)
        validated_bsize = _validate_bsize(pretrained_model, bsize)
        normalize_arg = _build_normalize_arg(normalize, invert)
        img = _prepare_2d_image(io.imread(image_path), channels, channel_axis)

        model = models.CellposeModel(gpu=gpu, pretrained_model=pretrained_model)

        diameter_param = None if diameter == 0 else diameter
        result = model.eval(
            img,
            diameter=diameter_param,
            channel_axis=-1,
            flow_threshold=flow_threshold,
            cellprob_threshold=cellprob_threshold,
            min_size=min_size,
            augment=augment,
            normalize=normalize_arg,
            bsize=validated_bsize,
        )

        masks, flows, _styles = _unpack_cellpose_model_result(result)
        if np.shape(masks) != img.shape[:2]:
            raise ValueError(
                f"Cellpose returned mask shape {np.shape(masks)}; "
                f"expected spatial shape {img.shape[:2]}"
            )

        if output_path is None:
            img_path = Path(image_path)
            output_path = str(
                img_path.parent / f"{img_path.stem}_masks{img_path.suffix}"
            )

        io.imsave(output_path, masks)

        diameter_used = _reported_diameter(diameter, model)

        return {
            "cells_detected": _count_cells(masks),
            "output_path": output_path,
            "diameter": diameter_used,
            "mask_shape": list(masks.shape) if masks is not None else [],
            "flow_quality": _flow_quality(flows),
            "pretrained_model": pretrained_model,
        }
    except Exception as e:
        return {"error": str(e), "cells_detected": 0}


@mcp.tool(annotations=_WRITE_IDEMPOTENT_ANNOTATIONS)
def segment_cells_3d(
    image_path: str,
    pretrained_model: str = DEFAULT_MODEL,
    diameter: float = 0,
    do_3d: bool = True,
    anisotropy: float | None = None,
    stitch_threshold: float = 0.0,
    flow3d_smooth: float | list[float] = 0,
    channels: list[StrictInt] | None = None,
    z_axis: StrictInt | None = None,
    channel_axis: StrictInt | None = None,
    normalize: bool = True,
    invert: bool = False,
    gpu: bool = True,
    output_path: str | None = None,
    bsize: StrictInt | None = None,
) -> dict[str, Any]:
    """Segment cells in a 3D volume using Cellpose 4.

    Args:
        image_path: Path to input 3D or 4D image stack (TIFF, etc.).
        pretrained_model: Built-in Cellpose 4 model or path to a Cellpose 4 model file.
        diameter: Optional expected cell diameter in pixels for rescaling relative
            to 30 px (0 = native resolution).
        do_3d: Use full 3D segmentation (True) or 2D slice-and-stitch (False).
        anisotropy: Z-axis anisotropy factor (z_pixel_size / xy_pixel_size).
        stitch_threshold: IoU threshold for stitching 2D masks across slices
            (must be > 0 when ``do_3d=False``).
        flow3d_smooth: Gaussian smoothing stddev for 3D flows (scalar or ``[z, y, x]``).
        channels: Optional list of 1 to 3 distinct 1-based channel indices. Required
            when a 4D volume has more than 3 channels.
        z_axis: Required axis index of the Z dimension (for example, 0 for (Z, Y, X)
            or (Z, C, Y, X)).
        channel_axis: Required for 4D volumes (for example, 1 for (Z, C, Y, X) or
            -1 for (Z, Y, X, C)). Omit for 3D grayscale volumes.
        normalize: Normalize image intensities.
        invert: Invert normalized intensities (requires ``normalize=True``).
        gpu: Whether to use GPU/MPS acceleration when available.
        output_path: Optional path to save masks (default: ``<stem>_masks_3d<suffix>``).
        bsize: Optional tile size in pixels (256 or None for SAM; adjustable for DINO).

    Returns
    -------
        Dictionary with 3D segmentation results.
    """
    try:
        _require_pretrained_model(pretrained_model)
        validated_bsize = _validate_bsize(pretrained_model, bsize)
        normalize_arg = _build_normalize_arg(normalize, invert)
        if stitch_threshold < 0:
            raise ValueError("stitch_threshold must be non-negative")
        if not do_3d and stitch_threshold <= 0:
            raise ValueError(
                "slice-and-stitch mode (do_3d=False) requires stitch_threshold > 0"
            )

        img = _prepare_3d_image(io.imread(image_path), z_axis, channel_axis, channels)

        model = models.CellposeModel(gpu=gpu, pretrained_model=pretrained_model)

        diameter_param = None if diameter == 0 else diameter
        result = model.eval(
            img,
            diameter=diameter_param,
            z_axis=0,
            channel_axis=-1,
            do_3D=do_3d,
            anisotropy=anisotropy,
            stitch_threshold=stitch_threshold,
            flow3D_smooth=flow3d_smooth,
            normalize=normalize_arg,
            bsize=validated_bsize,
        )

        masks, _flows, _styles = _unpack_cellpose_model_result(result)
        if np.shape(masks) != img.shape[:3]:
            raise ValueError(
                f"Cellpose returned mask shape {np.shape(masks)}; "
                f"expected volume shape {img.shape[:3]}"
            )

        if output_path is None:
            img_path = Path(image_path)
            output_path = str(
                img_path.parent / f"{img_path.stem}_masks_3d{img_path.suffix}"
            )

        io.imsave(output_path, masks)

        diameter_used = _reported_diameter(diameter, model)

        return {
            "cells_detected": _count_cells(masks),
            "output_path": output_path,
            "diameter": diameter_used,
            "volume_shape": list(masks.shape) if masks is not None else [],
            "anisotropy_used": float(anisotropy) if anisotropy else None,
            "method": "full_3d" if do_3d else "slice_stitch",
            "pretrained_model": pretrained_model,
        }
    except Exception as e:
        return {"error": str(e), "cells_detected": 0}


@mcp.tool(annotations=_WRITE_IDEMPOTENT_ANNOTATIONS)
def segment_cells_batch(
    image_paths: list[str],
    pretrained_model: str = DEFAULT_MODEL,
    diameter: float = 0,
    channels: list[StrictInt] | None = None,
    channel_axis: StrictInt | None = None,
    flow_threshold: float = 0.4,
    cellprob_threshold: float = 0.0,
    min_size: int = 15,
    normalize: bool = True,
    invert: bool = False,
    output_dir: str | None = None,
    gpu: bool = True,
    batch_size: int = 8,
    bsize: StrictInt | None = None,
) -> dict[str, Any]:
    """Segment cells in multiple 2D images using a shared Cellpose 4 model.

    Args:
        image_paths: List of paths to input 2D images.
        pretrained_model: Built-in Cellpose 4 model or path to a Cellpose 4 model file.
        diameter: Optional expected cell diameter in pixels (0 = native resolution).
        channels: Optional list of 1 to 3 distinct 1-based channel indices. Required
            for images with more than 3 channels.
        channel_axis: Required for 3D multichannel arrays (0 or -1). Omit for 2D grayscale.
        flow_threshold: Flow error threshold.
        cellprob_threshold: Cell probability threshold.
        min_size: Minimum cell size in pixels.
        normalize: Normalize image intensities.
        invert: Invert normalized intensities (requires ``normalize=True``).
        output_dir: Directory to save masks (default: alongside each input image).
        gpu: Whether to use GPU/MPS acceleration when available.
        batch_size: Number of tiles processed together per evaluation step.
        bsize: Optional tile size in pixels (256 or None for SAM; adjustable for DINO).

    Returns
    -------
        Dictionary with batch processing summary and per-image results.
    """
    try:
        _require_pretrained_model(pretrained_model)
        validated_bsize = _validate_bsize(pretrained_model, bsize)
        normalize_arg = _build_normalize_arg(normalize, invert)

        model = models.CellposeModel(gpu=gpu, pretrained_model=pretrained_model)

        results = []
        diameter_param = None if diameter == 0 else diameter
        for img_path in image_paths:
            try:
                img = _prepare_2d_image(io.imread(img_path), channels, channel_axis)
                result = model.eval(
                    img,
                    diameter=diameter_param,
                    channel_axis=-1,
                    batch_size=batch_size,
                    flow_threshold=flow_threshold,
                    cellprob_threshold=cellprob_threshold,
                    min_size=min_size,
                    normalize=normalize_arg,
                    bsize=validated_bsize,
                )

                masks, _flows, _styles = _unpack_cellpose_model_result(result)
                if np.shape(masks) != img.shape[:2]:
                    raise ValueError(
                        f"Cellpose returned mask shape {np.shape(masks)}; "
                        f"expected spatial shape {img.shape[:2]}"
                    )

                img_path_obj = Path(img_path)
                if output_dir:
                    output_path = (
                        Path(output_dir)
                        / f"{img_path_obj.stem}_masks{img_path_obj.suffix}"
                    )
                    os.makedirs(output_dir, exist_ok=True)
                else:
                    output_path = (
                        img_path_obj.parent
                        / f"{img_path_obj.stem}_masks{img_path_obj.suffix}"
                    )

                io.imsave(str(output_path), masks)

                results.append(
                    {
                        "image_path": img_path,
                        "cells_detected": _count_cells(masks),
                        "output_path": str(output_path),
                        "success": True,
                    }
                )
            except Exception as e:
                results.append(
                    {"image_path": img_path, "success": False, "error": str(e)}
                )

        return {
            "total_images": len(image_paths),
            "successful": sum(1 for r in results if r.get("success", False)),
            "failed": sum(1 for r in results if not r.get("success", False)),
            "pretrained_model": pretrained_model,
            "results": results,
        }
    except Exception as e:
        return {
            "error": str(e),
            "total_images": len(image_paths),
            "successful": 0,
            "failed": len(image_paths),
        }


@mcp.tool(annotations=_TRAIN_ANNOTATIONS)
def train_segmentation_model(
    train_dir: str,
    train_labels_dir: str,
    model_name: str,
    pretrained_model: str = DEFAULT_MODEL,
    n_epochs: int = 100,
    learning_rate: float = 1e-5,
    weight_decay: float = 0.1,
    batch_size: int = 1,
    bsize: StrictInt | None = None,
    test_dir: str | None = None,
    test_labels_dir: str | None = None,
    gpu: bool = True,
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Fine-tune a custom Cellpose 4 segmentation model with AdamW.

    Args:
        train_dir: Directory containing training images.
        train_labels_dir: Directory containing training masks/labels.
        model_name: Name for the trained model file.
        pretrained_model: Base Cellpose 4 model (``cpsam_v2``, ``cpsam``, or
            ``cpdino`` / ``cpdino-vitb`` when ``dinov3`` is installed) or path to
            an existing Cellpose 4 checkpoint.
        n_epochs: Number of training epochs.
        learning_rate: AdamW learning rate (Cellpose 4 default: 1e-5).
        weight_decay: AdamW weight decay (Cellpose 4 default: 0.1).
        batch_size: Number of training patches per step (Cellpose 4 default: 1).
        bsize: Optional training tile size (256 or None for SAM; adjustable for DINO).
        test_dir: Optional directory with test images.
        test_labels_dir: Optional directory with test labels.
        gpu: Whether to use GPU/MPS acceleration when available.
        output_dir: Directory to save trained model (default: current directory).

    Returns
    -------
        Dictionary with training results including ``model_path`` and ``status``.
    """
    try:
        import tempfile

        from cellpose import train

        _require_pretrained_model(pretrained_model)
        validated_bsize = _validate_bsize(pretrained_model, bsize)

        # Cellpose expects images and masks in the same directory (image_filter/_img,
        # mask_filter/_masks). Build a combined dir when separate dirs are given.
        def _combined_data_dir(
            images_dir: str, labels_dir: str
        ) -> tuple[str, tempfile.TemporaryDirectory[str] | None]:
            if os.path.abspath(images_dir) == os.path.abspath(labels_dir):
                return images_dir, None
            img_names = {f for f in os.listdir(images_dir) if "_img" in f}
            label_names = {f for f in os.listdir(labels_dir) if "_masks" in f}
            if not img_names or not label_names:
                return images_dir, None
            tmp = tempfile.TemporaryDirectory(prefix="cellpose_train_")
            for f in img_names:
                os.symlink(os.path.join(images_dir, f), os.path.join(tmp.name, f))
            for f in label_names:
                os.symlink(os.path.join(labels_dir, f), os.path.join(tmp.name, f))
            return tmp.name, tmp

        train_combined, train_tmp = _combined_data_dir(train_dir, train_labels_dir)
        try:
            out = io.load_train_test_data(
                train_combined,
                test_dir=None,
                image_filter="_img",
                mask_filter="_masks",
            )
        finally:
            if train_tmp is not None:
                train_tmp.cleanup()
        train_data = out[0]
        train_labels = out[1]

        test_data = None
        test_labels = None
        if test_dir and test_labels_dir:
            test_combined, test_tmp = _combined_data_dir(test_dir, test_labels_dir)
            try:
                out_test = io.load_train_test_data(
                    test_combined,
                    test_dir=None,
                    image_filter="_img",
                    mask_filter="_masks",
                )
                test_data = out_test[0]
                test_labels = out_test[1]
            finally:
                if test_tmp is not None:
                    test_tmp.cleanup()

        model = models.CellposeModel(gpu=gpu, pretrained_model=pretrained_model)

        if output_dir is None:
            output_dir = os.getcwd()
        os.makedirs(output_dir, exist_ok=True)

        model_path, _train_losses, _test_losses = train.train_seg(
            model.net,
            train_data=train_data,
            train_labels=train_labels,
            test_data=test_data,
            test_labels=test_labels,
            save_path=output_dir,
            n_epochs=n_epochs,
            learning_rate=learning_rate,
            weight_decay=weight_decay,
            batch_size=batch_size,
            bsize=validated_bsize,
            model_name=model_name,
        )

        return {
            "model_path": str(model_path),
            "model_name": model_name,
            "pretrained_model": pretrained_model,
            "n_epochs": n_epochs,
            "training_images": len(train_data),
            "test_images": len(test_data) if test_data else 0,
            "status": "completed",
        }
    except Exception as e:
        return {"error": str(e), "status": "failed"}


@mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
def list_available_models() -> dict[str, Any]:
    """List Cellpose 4 models available in the current environment.

    Returns
    -------
        Dictionary with ``default_model``, runnable ``available_models``,
        SAM vs DINO model lists, ``dinov3_installed`` status, and license notes.
    """
    dinov3_installed = _dinov3_available()
    available = _available_builtin_models()
    unavailable = [] if dinov3_installed else list(DINO_MODELS)
    return {
        "default_model": DEFAULT_MODEL,
        "available_models": available,
        "segmentation_models": list(available),
        "sam_models": list(SAM_MODELS),
        "dino_models": list(DINO_MODELS),
        "dinov3_installed": dinov3_installed,
        "unavailable_models": unavailable,
        "all_models": list(PRETRAINED_MODELS),
        "license_notes": {
            "builtin_weights": (
                "All Cellpose built-in weights are trained on CC-BY-NC data; "
                "check Cellpose terms before commercial use."
            ),
            "dinov3": (
                "cpdino and cpdino-vitb require installing dinov3 separately "
                "from https://github.com/facebookresearch/dinov3 under Meta's "
                "custom DINOv3 License."
            ),
        },
    }


@mcp.tool(annotations=_WRITE_IDEMPOTENT_ANNOTATIONS)
def save_masks(
    mask_path: str,
    output_format: str = "tif",
    output_path: str | None = None,
    image_path: str | None = None,
    save_flows: bool = False,
) -> dict[str, Any]:
    """Save masks plus outlines and overlay visualizations.

    Always writes three outputs: (1) masks in the chosen format,
    (2) outlines as a binary PNG, (3) overlay PNG (colored masks on image or black).

    Args:
        mask_path: Path to existing mask file.
        output_format: Output format for masks (tif, png, npy).
        output_path: Optional custom output path for the masks file.
        image_path: Optional path to original image; if provided, overlay is drawn on it.
        save_flows: Reserved for future use (flow fields not saved).

    Returns
    -------
        Dictionary with ``output_path``, ``outlines_path``, ``overlay_path``,
        ``files_created``, and ``format``.
    """
    try:
        from cellpose import plot, utils

        masks = io.imread(mask_path)

        mask_path_obj = Path(mask_path)
        if output_path is None:
            output_path = str(
                mask_path_obj.parent / f"{mask_path_obj.stem}_formatted.{output_format}"
            )

        base = output_path.replace(f".{output_format}", "")
        outlines_path = f"{base}_outlines.png"
        overlay_path = f"{base}_overlay.png"

        files_created = [output_path]

        # 2D views for outlines and overlay (use first slice if 3D)
        if masks.ndim > 2:
            masks_2d = masks[0] if masks.shape[0] < masks.shape[-1] else masks[:, :, 0]
        else:
            masks_2d = masks

        h, w = masks_2d.shape[:2]

        # 1. Save masks
        io.imsave(output_path, masks)

        # 2. Save outlines (binary PNG of outline pixels)
        outlines = utils.outlines_list(masks_2d)
        out_img = np.zeros((h, w), dtype=np.uint8)
        for o in outlines:
            if o is None or len(o) == 0:
                continue
            rr = np.clip(o[:, 1].astype(np.int32), 0, h - 1)
            cc = np.clip(o[:, 0].astype(np.int32), 0, w - 1)
            out_img[rr, cc] = 255
        io.imsave(outlines_path, out_img)
        files_created.append(outlines_path)

        # 3. Save overlay (colored mask on image or black)
        if image_path is not None:
            img = io.imread(image_path)
            if img.ndim > 2:
                img_2d = (
                    img[0]
                    if img.shape[0] < img.shape[-1]
                    else np.mean(img[:, :, : min(4, img.shape[-1])], axis=-1)
                )
            else:
                img_2d = np.asarray(img, dtype=np.float32)
            ih, iw = img_2d.shape[:2]
            if (ih, iw) != (h, w):
                canvas = np.zeros((h, w), dtype=np.float32)
                ph, pw = min(h, ih), min(w, iw)
                canvas[:ph, :pw] = img_2d[:ph, :pw]
                img_2d = canvas
            else:
                img_2d = img_2d.astype(np.float32)
        else:
            img_2d = np.zeros((h, w), dtype=np.float32)
        if np.issubdtype(img_2d.dtype, np.integer):
            img_2d = img_2d.astype(np.float32) / max(float(np.max(img_2d)), 1.0)
        overlay_rgb = plot.mask_overlay(img_2d, masks_2d)
        if overlay_rgb.max() <= 1.0:
            overlay_uint8 = (np.clip(overlay_rgb, 0, 1) * 255).astype(np.uint8)
        else:
            overlay_uint8 = np.clip(overlay_rgb, 0, 255).astype(np.uint8)
        io.imsave(overlay_path, overlay_uint8)
        files_created.append(overlay_path)

        return {
            "output_path": output_path,
            "outlines_path": outlines_path,
            "overlay_path": overlay_path,
            "files_created": files_created,
            "format": output_format,
        }
    except Exception as e:
        return {"error": str(e)}


@mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
def load_image_info(image_path: str) -> dict[str, Any]:
    """Get information about an image file.

    Args:
        image_path: Path to image file.

    Returns
    -------
        Dictionary with image metadata (shape, ndim, dtype, channels, dimensions).
    """
    try:
        img = io.imread(image_path)

        info = {
            "shape": list(img.shape),
            "ndim": int(img.ndim),
            "dtype": str(img.dtype),
            "is_3d": len(img.shape) == 3 and img.shape[-1] <= 4,  # 3D volume or RGB
            "is_4d": len(img.shape) == 4,  # 4D volume
            "channels": (
                img.shape[-1] if len(img.shape) > 2 and img.shape[-1] <= 4 else 1
            ),
            "pixel_size": None,  # Would need metadata parsing
        }

        return info
    except Exception as e:
        return {"error": str(e)}


# Make all MCP tools directly callable by exposing their underlying functions.
# This allows tools to be called both as MCP tools (via protocol) and as Python functions.
_segment_cells_2d_tool = segment_cells_2d
segment_cells_2d = _unwrap_mcp_tool(segment_cells_2d)

_segment_cells_3d_tool = segment_cells_3d
segment_cells_3d = _unwrap_mcp_tool(segment_cells_3d)

_segment_cells_batch_tool = segment_cells_batch
segment_cells_batch = _unwrap_mcp_tool(segment_cells_batch)

_train_segmentation_model_tool = train_segmentation_model
train_segmentation_model = _unwrap_mcp_tool(train_segmentation_model)

_list_available_models_tool = list_available_models
list_available_models = _unwrap_mcp_tool(list_available_models)

_save_masks_tool = save_masks
save_masks = _unwrap_mcp_tool(save_masks)

_load_image_info_tool = load_image_info
load_image_info = _unwrap_mcp_tool(load_image_info)
