"""Image-contract checks using Cellpose 4's real preprocessing, without weights."""

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from cellpose import transforms
from fastmcp import Client

from cellpose_mcp import tools


@pytest.fixture
def inference(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Capture tool I/O while retaining Cellpose 4's upstream axis conversion code."""
    state = SimpleNamespace(
        image=np.arange(120, dtype=np.uint16).reshape(10, 12),
        constructed=0,
        inputs=[],
        converted=[],
        saved=[],
        mask_shape=None,
    )

    def model(**_kwargs: Any) -> SimpleNamespace:
        state.constructed += 1

        def evaluate(image: np.ndarray, **kwargs: Any) -> tuple[Any, ...]:
            state.inputs.append((image.copy(), kwargs))
            do_3d = bool(kwargs.get("do_3D", False)) or (
                float(kwargs.get("stitch_threshold", 0.0)) > 0
            )
            converted = transforms.convert_image(
                image,
                channel_axis=kwargs.get("channel_axis"),
                z_axis=kwargs.get("z_axis"),
                do_3D=do_3d,
            )
            state.converted.append(converted)
            default_shape = converted.shape[:3] if do_3d else converted.shape[:2]
            shape = state.mask_shape or default_shape
            masks = np.zeros(shape, dtype=np.int32)
            masks.reshape(-1)[0] = 1
            return masks, [], np.zeros(256, dtype=np.float32)

        return SimpleNamespace(
            eval=evaluate, net=SimpleNamespace(diam_mean=np.array([30.0]))
        )

    monkeypatch.setattr(tools.io, "imread", lambda _path: state.image.copy())
    monkeypatch.setattr(
        tools.io, "imsave", lambda path, array: state.saved.append((path, array.copy()))
    )
    monkeypatch.setattr(tools.models, "CellposeModel", model)
    return state


def test_2d_grayscale_preserves_pixels(inference: SimpleNamespace) -> None:
    result = tools.segment_cells_2d("image.tif", gpu=False)

    assert "error" not in result
    assert inference.converted[0].shape == (10, 12, 1)
    np.testing.assert_array_equal(inference.converted[0][..., 0], inference.image)


@pytest.mark.parametrize("n_channels", [1, 2, 3])
@pytest.mark.parametrize("axis", [0, 1, 2, -1, -3])
def test_2d_up_to_three_channels_pass_through_without_channel_selection(
    inference: SimpleNamespace, n_channels: int, axis: int
) -> None:
    image = np.arange(10 * 12 * n_channels, dtype=np.float32).reshape(
        10, 12, n_channels
    )
    inference.image = np.moveaxis(image, -1, axis)

    result = tools.segment_cells_2d("image.tif", channel_axis=axis, gpu=False)

    assert "error" not in result
    np.testing.assert_array_equal(inference.converted[0], image)
    assert result["mask_shape"] == [10, 12]
    assert inference.saved[0][1].shape == (10, 12)


@pytest.mark.parametrize("shape", [(3, 10, 12), (10, 12, 3), (1, 10, 12)])
def test_2d_missing_channel_axis_rejected_before_model_loading(
    inference: SimpleNamespace, shape: tuple[int, ...]
) -> None:
    inference.image = np.zeros(shape, dtype=np.uint8)

    result = tools.segment_cells_2d("image.tif", gpu=False)

    assert "channel_axis" in result["error"]
    assert str(shape) in result["error"]
    assert inference.constructed == 0
    assert not inference.saved


def test_2d_more_than_three_channels_rejected_without_selection(
    inference: SimpleNamespace,
) -> None:
    """Prevent Cellpose 4 from silently dropping channels past the third."""
    inference.image = np.zeros((10, 12, 6), dtype=np.float32)

    result = tools.segment_cells_2d("image.tif", channel_axis=-1, gpu=False)

    assert "at most 3 channels" in result["error"]
    assert inference.constructed == 0
    assert not inference.saved


@pytest.mark.parametrize("channels", [[6], [6, 2], [1, 4, 6]])
@pytest.mark.parametrize("height", [4, 10])
def test_2d_many_channels_explicit_selection_preserves_chosen_channels(
    inference: SimpleNamespace, height: int, channels: list[int]
) -> None:
    image = np.arange(height * 12 * 6, dtype=np.float32).reshape(height, 12, 6)
    inference.image = image

    result = tools.segment_cells_2d(
        "image.tif", channel_axis=-1, channels=channels, gpu=False
    )

    assert "error" not in result
    expected = image[..., [c - 1 for c in channels]]
    np.testing.assert_array_equal(inference.converted[0], expected)
    assert inference.inputs[0][1]["channel_axis"] == -1


@pytest.mark.parametrize(
    ("shape", "kwargs", "message"),
    [
        ((10,), {}, "2D"),
        ((1, 10, 12, 3), {}, "2D"),
        ((0, 12), {}, "empty"),
        ((1, 12), {}, "spatial"),
        ((10, 12), {"channel_axis": 0}, "channel_axis"),
        ((10, 12, 3), {"channel_axis": 3}, "channel_axis"),
        ((10, 12, 3), {"channel_axis": -4}, "channel_axis"),
        ((10, 12, 3), {"channel_axis": True}, "channel_axis"),
        ((10, 12, 3), {"channel_axis": 1.5}, "channel_axis"),
        ((10, 12, 3), {"channel_axis": -1, "channels": []}, "channels"),
        ((10, 12, 3), {"channel_axis": -1, "channels": [0, 0]}, "channels"),
        ((10, 12, 3), {"channel_axis": -1, "channels": [1, 0]}, "channels"),
        ((10, 12, 3), {"channel_axis": -1, "channels": [1, 1]}, "duplicate"),
        ((10, 12, 4), {"channel_axis": -1, "channels": [1, 2, 3, 4]}, "channels"),
        ((10, 12, 3), {"channel_axis": -1, "channels": [4]}, "channels"),
        ((10, 12, 3), {"channel_axis": -1, "channels": [True]}, "channels"),
        ((10, 12, 3), {"channel_axis": -1, "channels": [1.5]}, "channels"),
    ],
)
def test_2d_invalid_layout_or_selection_has_actionable_error(
    inference: SimpleNamespace,
    shape: tuple[int, ...],
    kwargs: dict[str, Any],
    message: str,
) -> None:
    inference.image = np.zeros(shape, dtype=np.uint8)

    result = tools.segment_cells_2d("image.tif", gpu=False, **kwargs)

    assert message in result["error"]
    assert inference.constructed == 0
    assert not inference.saved


def test_3d_grayscale_volume_reorders_z_axis_through_real_convert_image(
    inference: SimpleNamespace,
) -> None:
    volume = np.arange(4 * 10 * 12, dtype=np.float32).reshape(10, 12, 4)
    inference.image = volume

    result = tools.segment_cells_3d("volume.tif", z_axis=-1, gpu=False)

    assert "error" not in result
    assert inference.converted[0].shape == (4, 10, 12, 1)
    np.testing.assert_array_equal(
        inference.converted[0][..., 0], np.moveaxis(volume, -1, 0)
    )
    assert result["volume_shape"] == [4, 10, 12]


def test_3d_multichannel_volume_requires_selection_above_three_channels(
    inference: SimpleNamespace,
) -> None:
    volume = np.arange(3 * 5 * 8 * 10, dtype=np.float32).reshape(3, 5, 8, 10)
    inference.image = volume

    rejected = tools.segment_cells_3d(
        "volume.tif", z_axis=0, channel_axis=1, gpu=False
    )
    assert "at most 3 channels" in rejected["error"]
    assert inference.constructed == 0

    accepted = tools.segment_cells_3d(
        "volume.tif", z_axis=0, channel_axis=1, channels=[5, 2], gpu=False
    )
    assert "error" not in accepted
    assert inference.converted[0].shape == (3, 8, 10, 2)
    expected = np.transpose(volume, (0, 2, 3, 1))[..., [4, 1]]
    np.testing.assert_array_equal(inference.converted[0], expected)


@pytest.mark.parametrize(
    ("shape", "kwargs", "message"),
    [
        ((10, 12), {"z_axis": 0}, "3D"),
        ((0, 10, 12), {"z_axis": 0}, "empty"),
        ((3, 10, 12), {}, "z_axis"),
        ((3, 10, 12), {"z_axis": 0, "channel_axis": -1}, "channel_axis"),
        ((3, 2, 10, 12), {"z_axis": 0}, "channel_axis"),
        ((3, 2, 10, 12), {"z_axis": 0, "channel_axis": 0}, "different axes"),
        ((1, 10, 12), {"z_axis": 0}, "at least two"),
    ],
)
def test_3d_invalid_layout_has_actionable_error(
    inference: SimpleNamespace,
    shape: tuple[int, ...],
    kwargs: dict[str, Any],
    message: str,
) -> None:
    inference.image = np.zeros(shape, dtype=np.uint8)

    result = tools.segment_cells_3d("volume.tif", gpu=False, **kwargs)

    assert message in result["error"]
    assert inference.constructed == 0
    assert not inference.saved


def test_mismatched_mask_shape_is_not_saved(inference: SimpleNamespace) -> None:
    inference.mask_shape = (10, 4)

    result = tools.segment_cells_2d("image.tif", gpu=False)

    assert "mask shape" in result["error"]
    assert not inference.saved


@pytest.mark.parametrize(
    "selection",
    [
        {"channel_axis": True, "channels": [1]},
        {"channel_axis": "0", "channels": [1]},
        {"channel_axis": 0.0, "channels": [1]},
        {"channel_axis": 0, "channels": [True]},
        {"channel_axis": 0, "channels": ["1"]},
        {"channel_axis": 0, "channels": [1.0]},
        {"channel_axis": 0, "bsize": True},
        {"channel_axis": 0, "bsize": "256"},
    ],
)
async def test_mcp_rejects_coercible_noninteger_selections(
    inference: SimpleNamespace, selection: dict[str, Any]
) -> None:
    inference.image = np.ones((3, 10, 12), dtype=np.float32)

    async with Client(tools.mcp) as client:
        result = await client.call_tool(
            "segment_cells_2d",
            {"image_path": "image.tif", "gpu": False, **selection},
            raise_on_error=False,
        )

    assert result.is_error
    assert inference.constructed == 0
    assert not inference.saved


async def test_mcp_accepts_explicit_integer_selections_2d_and_3d(
    inference: SimpleNamespace,
) -> None:
    image_2d = np.arange(10 * 12 * 4, dtype=np.float32).reshape(10, 12, 4)
    inference.image = image_2d

    async with Client(tools.mcp) as client:
        res_2d = await client.call_tool(
            "segment_cells_2d",
            {
                "image_path": "image.tif",
                "gpu": False,
                "channel_axis": -1,
                "channels": [2, 4],
            },
        )
        assert not res_2d.is_error
        assert "error" not in res_2d.data
        np.testing.assert_array_equal(inference.converted[-1], image_2d[..., [1, 3]])

        volume_3d = np.arange(3 * 4 * 8 * 10, dtype=np.float32).reshape(3, 4, 8, 10)
        inference.image = volume_3d
        res_3d = await client.call_tool(
            "segment_cells_3d",
            {
                "image_path": "volume.tif",
                "gpu": False,
                "z_axis": 0,
                "channel_axis": 1,
                "channels": [1, 3],
            },
        )
        assert not res_3d.is_error
        assert "error" not in res_3d.data
        expected_3d = np.transpose(volume_3d, (0, 2, 3, 1))[..., [0, 2]]
        np.testing.assert_array_equal(inference.converted[-1], expected_3d)
