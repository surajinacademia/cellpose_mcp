"""Network-free regression tests for the Cellpose 4 compatibility adapter."""

from __future__ import annotations

import inspect
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from cellpose import models as cellpose_models

import cellpose_mcp
from cellpose_mcp import tools


@pytest.fixture
def fake_image_io(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[np.ndarray, list[tuple[str, np.ndarray]]]:
    """Replace Cellpose image I/O with in-memory data for contract tests."""
    image = np.arange(20, dtype=np.uint8).reshape(4, 5)
    saved: list[tuple[str, np.ndarray]] = []

    monkeypatch.setattr(tools.io, "imread", lambda _path: image.copy())
    monkeypatch.setattr(
        tools.io,
        "imsave",
        lambda path, array: saved.append((str(path), np.asarray(array).copy())),
    )
    return image, saved


def test_pyproject_declares_cellpose_4_release_and_license_notices() -> None:
    """Package metadata must target Cellpose 4 without depending on dinov3."""
    pyproject = Path(__file__).parents[1] / "pyproject.toml"
    contents = pyproject.read_text(encoding="utf-8")

    assert cellpose_mcp.__version__ == "0.2.0"
    assert re.search(r'^version = "0\.2\.0"$', contents, re.MULTILINE)
    assert re.search(r'^\s*"cellpose>=4\.3,<5",\s*$', contents, re.MULTILINE)
    assert "THIRD_PARTY_NOTICES.md" in contents
    assert "dinov3" not in contents


@pytest.mark.parametrize(
    "tool_name",
    [
        "segment_cells_2d",
        "segment_cells_3d",
        "segment_cells_batch",
        "train_segmentation_model",
    ],
)
def test_cp4_model_defaults_use_pretrained_model_cpsam_v2(tool_name: str) -> None:
    """All segmentation and training tools must use CP4's pretrained_model contract."""
    params = inspect.signature(getattr(tools, tool_name)).parameters
    assert "model_type" not in params
    assert params["pretrained_model"].default == "cpsam_v2"


@pytest.mark.parametrize(
    "removed_tool",
    [
        "denoise_image",
        "deblur_image",
        "upsample_image",
        "restore_and_segment",
        "estimate_cell_diameter",
    ],
)
def test_removed_cp3_tools_are_not_exposed(removed_tool: str) -> None:
    """Cellpose 3-only tools must not remain exposed on the Cellpose 4 server."""
    assert not hasattr(tools, removed_tool)


def test_advertised_models_match_cellpose_4_and_reflect_dinov3_presence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Built-in models must exist in Cellpose 4 and gate DINO models on dinov3."""
    assert set(tools.PRETRAINED_MODELS) <= set(cellpose_models.MODEL_NAMES)

    monkeypatch.setattr(tools, "_dinov3_available", lambda: False)
    without_dino = tools.list_available_models()
    assert without_dino["default_model"] == "cpsam_v2"
    assert without_dino["dinov3_installed"] is False
    assert without_dino["available_models"] == ["cpsam_v2", "cpsam"]
    assert without_dino["segmentation_models"] == ["cpsam_v2", "cpsam"]
    assert without_dino["unavailable_models"] == ["cpdino", "cpdino-vitb"]
    assert set(without_dino["all_models"]) == set(tools.PRETRAINED_MODELS)
    assert "CC-BY-NC" in without_dino["license_notes"]["builtin_weights"]
    assert "DINOv3 License" in without_dino["license_notes"]["dinov3"]

    monkeypatch.setattr(tools, "_dinov3_available", lambda: True)
    with_dino = tools.list_available_models()
    assert with_dino["dinov3_installed"] is True
    assert with_dino["available_models"] == [
        "cpsam_v2",
        "cpsam",
        "cpdino",
        "cpdino-vitb",
    ]
    assert with_dino["unavailable_models"] == []


@pytest.mark.parametrize("bad_model", ["cyto3", "nuclei", "bact", ""])
def test_cp3_and_unknown_models_are_rejected_before_cellpose_fallback(
    monkeypatch: pytest.MonkeyPatch,
    bad_model: str,
) -> None:
    """CP3 or unknown identifiers must not silently fall back to cpsam_v2."""

    def unexpected_model(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Cellpose constructor must not run")

    monkeypatch.setattr(tools.models, "CellposeModel", unexpected_model)

    result = tools.segment_cells_2d("sample.tif", pretrained_model=bad_model, gpu=False)

    assert "error" in result
    assert result["cells_detected"] == 0
    if bad_model:
        assert "0.1.5" in result["error"]


@pytest.mark.parametrize("dino_model", ["cpdino", "cpdino-vitb"])
def test_dino_models_rejected_with_license_notice_when_dinov3_absent(
    monkeypatch: pytest.MonkeyPatch,
    dino_model: str,
) -> None:
    """DINO models must fail cleanly before weight downloads if dinov3 is missing."""
    monkeypatch.setattr(tools, "_dinov3_available", lambda: False)

    def unexpected_model(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Cellpose constructor must not run without dinov3")

    monkeypatch.setattr(tools.models, "CellposeModel", unexpected_model)

    seg_result = tools.segment_cells_2d(
        "sample.tif", pretrained_model=dino_model, gpu=False
    )
    assert "dinov3" in seg_result["error"]
    assert "DINOv3 License" in seg_result["error"]
    assert seg_result["cells_detected"] == 0

    train_result = tools.train_segmentation_model(
        train_dir="images",
        train_labels_dir="labels",
        model_name="custom",
        pretrained_model=dino_model,
        gpu=False,
    )
    assert train_result["status"] == "failed"
    assert "dinov3" in train_result["error"]
    assert "DINOv3 License" in train_result["error"]


def test_dino_model_and_custom_bsize_work_when_dinov3_installed(
    monkeypatch: pytest.MonkeyPatch,
    fake_image_io: tuple[np.ndarray, list[tuple[str, np.ndarray]]],
) -> None:
    """When the user installed dinov3, cpdino and custom bsize pass through to CP4."""
    monkeypatch.setattr(tools, "_dinov3_available", lambda: True)
    masks = np.pad(np.array([[0, 1], [1, 0]], dtype=np.int32), ((0, 2), (0, 3)))
    instances: list[Any] = []

    class FakeCellposeModel:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.net = SimpleNamespace(diam_mean=np.array([30.0]))
            instances.append(self)

        def eval(
            self, *args: Any, **kwargs: Any
        ) -> tuple[np.ndarray, list[Any], np.ndarray]:
            self.eval_kwargs = kwargs
            return masks, [], np.zeros(256, dtype=np.float32)

    monkeypatch.setattr(tools.models, "CellposeModel", FakeCellposeModel)

    result = tools.segment_cells_2d(
        "sample.tif", pretrained_model="cpdino", bsize=512, gpu=False
    )

    assert "error" not in result
    assert result["cells_detected"] == 1
    assert result["pretrained_model"] == "cpdino"
    assert instances[0].kwargs == {"gpu": False, "pretrained_model": "cpdino"}
    assert instances[0].eval_kwargs["bsize"] == 512


@pytest.mark.parametrize("sam_model", ["cpsam_v2", "cpsam"])
def test_sam_models_reject_non_256_bsize(
    monkeypatch: pytest.MonkeyPatch,
    sam_model: str,
) -> None:
    """SAM backbones require 256x256 tiles and must fail before model loading."""

    def unexpected_model(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Cellpose constructor must not run for invalid bsize")

    monkeypatch.setattr(tools.models, "CellposeModel", unexpected_model)

    result = tools.segment_cells_2d(
        "sample.tif", pretrained_model=sam_model, bsize=384, gpu=False
    )

    assert "bsize=384" in result["error"]
    assert "256" in result["error"]
    assert result["cells_detected"] == 0


def test_existing_custom_model_file_is_accepted_for_inference(
    monkeypatch: pytest.MonkeyPatch,
    fake_image_io: tuple[np.ndarray, list[tuple[str, np.ndarray]]],
    tmp_path: Path,
) -> None:
    """A model produced by fine-tuning must remain usable via pretrained_model."""
    custom_model = tmp_path / "custom-cp4-model"
    custom_model.touch()
    masks = np.pad(np.array([[0, 1], [1, 0]], dtype=np.int32), ((0, 2), (0, 3)))
    instances: list[Any] = []

    class FakeCellposeModel:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.net = SimpleNamespace(diam_mean=np.array([30.0]))
            instances.append(self)

        def eval(
            self, *args: Any, **kwargs: Any
        ) -> tuple[np.ndarray, list[Any], np.ndarray]:
            return masks, [], np.zeros(256, dtype=np.float32)

    monkeypatch.setattr(tools.models, "CellposeModel", FakeCellposeModel)

    result = tools.segment_cells_2d(
        "sample.tif", pretrained_model=str(custom_model), gpu=False
    )

    assert "error" not in result
    assert result["cells_detected"] == 1
    assert instances[0].kwargs == {
        "gpu": False,
        "pretrained_model": str(custom_model),
    }


@pytest.mark.parametrize("mode", ["2d", "3d", "batch"])
@pytest.mark.parametrize(
    ("labels", "expected"),
    [([1, 1, 4, 4], 2), ([0, 1, 4, 4], 2), ([0, 0, 0, 0], 0)],
    ids=["no-background", "with-background", "background-only"],
)
def test_count_distinct_cells(
    monkeypatch: pytest.MonkeyPatch, mode: str, labels: list[int], expected: int
) -> None:
    """Count each positive label once, even if the mask has no background."""
    shape = (3, 5, 4) if mode == "3d" else (5, 4)
    masks = np.broadcast_to(np.array(labels, dtype=np.int32), shape)
    monkeypatch.setattr(
        tools.io, "imread", lambda path: np.zeros(shape, dtype=np.uint8)
    )
    monkeypatch.setattr(tools.io, "imsave", lambda path, data: None)
    model = SimpleNamespace(eval=lambda *args, **kwargs: (masks, [], np.zeros(256)))
    monkeypatch.setattr(tools.models, "CellposeModel", lambda **kwargs: model)

    if mode == "3d":
        result = tools.segment_cells_3d("sample.tif", z_axis=0, gpu=False)
    elif mode == "batch":
        result = tools.segment_cells_batch(["sample.tif"], gpu=False)["results"][0]
    else:
        result = tools.segment_cells_2d("sample.tif", gpu=False)
    assert "error" not in result
    assert result["cells_detected"] == expected


def test_segment_2d_uses_cp4_contract_and_net_reference_diameter(
    monkeypatch: pytest.MonkeyPatch,
    fake_image_io: tuple[np.ndarray, list[tuple[str, np.ndarray]]],
) -> None:
    """CP4 stores diam_mean on model.net and returns a zero styles array."""
    _image, saved = fake_image_io
    masks = np.pad(np.array([[0, 1], [2, 2]], dtype=np.int32), ((0, 2), (0, 3)))
    styles = np.zeros(256, dtype=np.float32)
    instances: list[Any] = []

    class FakeBFloat16Tensor:
        def __init__(self, is_float32: bool = False) -> None:
            self._is_float32 = is_float32

        def detach(self) -> FakeBFloat16Tensor:
            return self

        def cpu(self) -> FakeBFloat16Tensor:
            return self

        def float(self) -> FakeBFloat16Tensor:
            return FakeBFloat16Tensor(is_float32=True)

        def numpy(self) -> np.ndarray:
            if not self._is_float32:
                raise TypeError("Got unsupported ScalarType BFloat16")
            return np.array([30.0], dtype=np.float32)

    class FakeCellposeModel:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.net = SimpleNamespace(diam_mean=FakeBFloat16Tensor())
            instances.append(self)

        def eval(
            self, *args: Any, **kwargs: Any
        ) -> tuple[np.ndarray, list[Any], np.ndarray]:
            self.eval_args = args
            self.eval_kwargs = kwargs
            return masks, [None, None, np.array([0.25, 0.75])], styles

    monkeypatch.setattr(tools.models, "CellposeModel", FakeCellposeModel)

    result = tools.segment_cells_2d("sample.tif", gpu=False)

    assert set(result) == {
        "cells_detected",
        "output_path",
        "diameter",
        "mask_shape",
        "flow_quality",
        "pretrained_model",
    }
    assert result["cells_detected"] == 2
    assert result["diameter"] == 30.0
    assert result["mask_shape"] == [4, 5]
    assert result["flow_quality"] == 0.5
    assert result["pretrained_model"] == "cpsam_v2"
    assert instances[0].kwargs == {"gpu": False, "pretrained_model": "cpsam_v2"}
    assert instances[0].eval_kwargs == {
        "diameter": None,
        "channel_axis": -1,
        "flow_threshold": 0.4,
        "cellprob_threshold": 0.0,
        "min_size": 15,
        "augment": False,
        "normalize": True,
        "bsize": None,
    }
    assert len(saved) == 1
    np.testing.assert_array_equal(saved[0][1], masks)


def test_segment_2d_maps_invert_into_normalize_dict_and_rejects_unnormalized_invert(
    monkeypatch: pytest.MonkeyPatch,
    fake_image_io: tuple[np.ndarray, list[tuple[str, np.ndarray]]],
) -> None:
    """CP4 removed top-level invert from eval() and requires normalize=True."""
    masks = np.pad(np.array([[0, 1]], dtype=np.int32), ((0, 3), (0, 3)))
    instances: list[Any] = []

    class FakeCellposeModel:
        def __init__(self, **kwargs: Any) -> None:
            self.net = SimpleNamespace(diam_mean=np.array([30.0]))
            instances.append(self)

        def eval(
            self, *args: Any, **kwargs: Any
        ) -> tuple[np.ndarray, list[Any], np.ndarray]:
            self.eval_kwargs = kwargs
            return masks, [], np.zeros(256, dtype=np.float32)

    monkeypatch.setattr(tools.models, "CellposeModel", FakeCellposeModel)

    ok = tools.segment_cells_2d("sample.tif", normalize=True, invert=True, gpu=False)
    assert "error" not in ok
    assert instances[0].eval_kwargs["normalize"] == {"normalize": True, "invert": True}
    assert "invert" not in instances[0].eval_kwargs

    bad = tools.segment_cells_2d("sample.tif", normalize=False, invert=True, gpu=False)
    assert "normalize=True" in bad["error"]
    assert len(instances) == 1


def test_segment_3d_uses_cp4_contract_and_requires_stitch_threshold_when_not_3d(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """3D segmentation requires z_axis, validates stitch mode, and forwards CP4 args."""
    volume = np.arange(3 * 4 * 5, dtype=np.float32).reshape(3, 4, 5)
    masks = np.zeros((3, 4, 5), dtype=np.int32)
    masks[0, 0, 0] = 1
    masks[1, 1, 1] = 2
    saved: list[tuple[str, np.ndarray]] = []
    instances: list[Any] = []

    monkeypatch.setattr(tools.io, "imread", lambda _path: volume.copy())
    monkeypatch.setattr(
        tools.io,
        "imsave",
        lambda path, array: saved.append((str(path), np.asarray(array).copy())),
    )

    class FakeCellposeModel:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.net = SimpleNamespace(diam_mean=np.array([30.0]))
            instances.append(self)

        def eval(
            self, *args: Any, **kwargs: Any
        ) -> tuple[np.ndarray, list[Any], np.ndarray]:
            self.eval_kwargs = kwargs
            return masks, [], np.zeros(256, dtype=np.float32)

    monkeypatch.setattr(tools.models, "CellposeModel", FakeCellposeModel)

    invalid_stitch = tools.segment_cells_3d(
        "volume.tif", z_axis=0, do_3d=False, stitch_threshold=0.0, gpu=False
    )
    assert "stitch_threshold > 0" in invalid_stitch["error"]
    assert not instances

    result = tools.segment_cells_3d(
        "volume.tif",
        z_axis=0,
        diameter=21.0,
        do_3d=False,
        anisotropy=2.0,
        stitch_threshold=0.25,
        flow3d_smooth=[2.0, 1.0, 1.0],
        gpu=False,
    )

    assert set(result) == {
        "cells_detected",
        "output_path",
        "diameter",
        "volume_shape",
        "anisotropy_used",
        "method",
        "pretrained_model",
    }
    assert result["cells_detected"] == 2
    assert result["diameter"] == 21.0
    assert result["volume_shape"] == [3, 4, 5]
    assert result["method"] == "slice_stitch"
    assert result["pretrained_model"] == "cpsam_v2"
    assert instances[0].kwargs == {"gpu": False, "pretrained_model": "cpsam_v2"}
    assert instances[0].eval_kwargs == {
        "diameter": 21.0,
        "z_axis": 0,
        "channel_axis": -1,
        "do_3D": False,
        "anisotropy": 2.0,
        "stitch_threshold": 0.25,
        "flow3D_smooth": [2.0, 1.0, 1.0],
        "normalize": True,
        "bsize": None,
    }
    assert len(saved) == 1


def test_batch_uses_pretrained_model_once_with_2d_validation(
    monkeypatch: pytest.MonkeyPatch,
    fake_image_io: tuple[np.ndarray, list[tuple[str, np.ndarray]]],
) -> None:
    """Batch segmentation loads the requested CP4 model once across images."""
    masks = np.pad(np.array([[0, 1], [1, 0]], dtype=np.int32), ((0, 2), (0, 3)))
    instances: list[Any] = []

    class FakeCellposeModel:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            self.eval_kwargs: list[dict[str, Any]] = []
            instances.append(self)

        def eval(
            self, *args: Any, **kwargs: Any
        ) -> tuple[np.ndarray, list[Any], np.ndarray]:
            self.eval_kwargs.append(kwargs)
            return masks, [], np.zeros(256, dtype=np.float32)

    monkeypatch.setattr(tools.models, "CellposeModel", FakeCellposeModel)

    result = tools.segment_cells_batch(
        ["first.tif", "second.tif"],
        pretrained_model="cpsam",
        batch_size=3,
        gpu=False,
    )

    assert result["total_images"] == 2
    assert result["successful"] == 2
    assert result["failed"] == 0
    assert result["pretrained_model"] == "cpsam"
    assert len(instances) == 1
    assert instances[0].kwargs == {"gpu": False, "pretrained_model": "cpsam"}
    assert instances[0].eval_kwargs == [
        {
            "diameter": None,
            "channel_axis": -1,
            "batch_size": 3,
            "flow_threshold": 0.4,
            "cellprob_threshold": 0.0,
            "min_size": 15,
            "normalize": True,
            "bsize": None,
        },
        {
            "diameter": None,
            "channel_axis": -1,
            "batch_size": 3,
            "flow_threshold": 0.4,
            "cellprob_threshold": 0.0,
            "min_size": 15,
            "normalize": True,
            "bsize": None,
        },
    ]


def test_training_uses_cp4_adamw_defaults_and_returns_written_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Training must forward CP4 AdamW defaults and report the saved path."""
    from cellpose import train

    train_data = [np.zeros((4, 5), dtype=np.float32)]
    train_labels = [np.zeros((4, 5), dtype=np.int32)]
    expected_path = tmp_path / "output" / "models" / "custom-model"
    calls: list[dict[str, Any]] = []
    model_instances: list[Any] = []

    class FakeCellposeModel:
        net = object()

        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs
            model_instances.append(self)

    def fake_train_seg(
        *args: Any, **kwargs: Any
    ) -> tuple[Path, np.ndarray, np.ndarray]:
        calls.append({"args": args, "kwargs": kwargs})
        return expected_path, np.array([1.0]), np.array([2.0])

    monkeypatch.setattr(tools.os, "listdir", lambda _path: [])
    monkeypatch.setattr(
        tools.io,
        "load_train_test_data",
        lambda *args, **kwargs: (train_data, train_labels),
    )
    monkeypatch.setattr(tools.models, "CellposeModel", FakeCellposeModel)
    monkeypatch.setattr(train, "train_seg", fake_train_seg)

    result = tools.train_segmentation_model(
        train_dir="images",
        train_labels_dir="labels",
        model_name="custom-model",
        gpu=False,
        output_dir=str(tmp_path / "output"),
    )

    assert result["status"] == "completed"
    assert result["model_path"] == str(expected_path)
    assert result["pretrained_model"] == "cpsam_v2"
    assert model_instances[0].kwargs == {"gpu": False, "pretrained_model": "cpsam_v2"}
    assert calls[0]["kwargs"]["model_name"] == "custom-model"
    assert calls[0]["kwargs"]["learning_rate"] == 1e-5
    assert calls[0]["kwargs"]["weight_decay"] == 0.1
    assert calls[0]["kwargs"]["batch_size"] == 1
    assert calls[0]["kwargs"]["bsize"] is None


def test_load_image_info_and_save_masks_work_with_cellpose_4(tmp_path: Path) -> None:
    """Utility tools must interoperate with Cellpose 4 io, plot, and utils modules."""
    image = np.zeros((16, 16), dtype=np.uint8)
    image[4:12, 4:12] = 200
    masks = np.zeros((16, 16), dtype=np.uint16)
    masks[4:12, 4:12] = 1

    img_path = tmp_path / "sample.tif"
    mask_path = tmp_path / "sample_masks.tif"
    tools.io.imsave(str(img_path), image)
    tools.io.imsave(str(mask_path), masks)

    info = tools.load_image_info(str(img_path))
    assert info["shape"] == [16, 16]
    assert info["ndim"] == 2
    assert info["channels"] == 1

    saved = tools.save_masks(
        str(mask_path),
        output_format="tif",
        output_path=str(tmp_path / "exported.tif"),
        image_path=str(img_path),
    )
    assert "error" not in saved
    assert len(saved["files_created"]) == 3
    for path_str in saved["files_created"]:
        assert Path(path_str).is_file()
