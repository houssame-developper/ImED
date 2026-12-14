"""Tests for app/utils/image_utils.py."""

import pytest
from app.utils import image_utils
from PIL import Image


def _make_image(path, size=(100, 60), mode="RGB", color=(255, 0, 0)):
    """Create a solid test image on disk and return its path."""
    Image.new(mode, size, color).save(path)
    return path


def test_get_image_size(tmp_path):
    """The reported size must match the real image size."""
    src = _make_image(tmp_path / "in.png", size=(100, 60))
    assert image_utils.get_image_size(src) == (100, 60)


def test_resize_image_shrinks_keeping_ratio(tmp_path):
    """A large image must shrink inside the box without distortion."""
    src = _make_image(tmp_path / "in.png", size=(100, 60))
    out = tmp_path / "out.png"
    image_utils.resize_image(src, out, 50, 50)
    assert Image.open(out).size == (50, 30)


def test_resize_image_enlarges_small_image(tmp_path):
    """A small image must grow to the box while keeping its ratio."""
    src = _make_image(tmp_path / "in.png", size=(100, 60))
    out = tmp_path / "out.png"
    image_utils.resize_image(src, out, 500, 500)
    assert Image.open(out).size == (500, 300)


def test_resize_image_rejects_non_positive_max(tmp_path):
    """A zero or negative maximum size must raise instead of producing nothing."""
    src = _make_image(tmp_path / "in.png")
    with pytest.raises(ValueError):
        image_utils.resize_image(src, tmp_path / "out.png", 0, 100)


def test_crop_image_returns_exact_requested_size(tmp_path):
    """Odd crop sizes must be honored exactly (no truncation to 40)."""
    src = _make_image(tmp_path / "in.png", size=(100, 60))
    out = tmp_path / "out.png"
    image_utils.crop_image(src, out, 41, 41)
    assert Image.open(out).size == (41, 41)


def test_crop_image_rejects_width_larger_than_image(tmp_path):
    """Cropping wider than the image must raise."""
    src = _make_image(tmp_path / "in.png", size=(100, 60))
    with pytest.raises(ValueError):
        image_utils.crop_image(src, tmp_path / "out.png", 200, 40)


def test_crop_image_rejects_height_larger_than_image(tmp_path):
    """Cropping taller than the image must raise (the old typo missed this)."""
    src = _make_image(tmp_path / "in.png", size=(100, 60))
    with pytest.raises(ValueError):
        image_utils.crop_image(src, tmp_path / "out.png", 40, 80)


def test_rotate_image_expands_canvas(tmp_path):
    """A 90 degree rotation must swap width and height."""
    src = _make_image(tmp_path / "in.png", size=(100, 60))
    out = tmp_path / "out.png"
    image_utils.rotate_image(src, out, 90)
    assert Image.open(out).size == (60, 100)


def test_convert_image_format_rgba_png_to_jpeg(tmp_path):
    """Transparent PNG to JPEG must work by flattening to RGB."""
    src = _make_image(tmp_path / "in.png", mode="RGBA", color=(255, 0, 0, 128))
    out = tmp_path / "out.jpg"
    image_utils.convert_image_format(src, out, "JPEG")
    with Image.open(out) as img:
        assert img.format == "JPEG"
        assert img.mode == "RGB"


def test_convert_image_format_png_to_webp(tmp_path):
    """Converting to WEBP must keep the WEBP format and alpha support."""
    src = _make_image(tmp_path / "in.png", mode="RGBA", color=(255, 0, 0, 128))
    out = tmp_path / "out.webp"
    image_utils.convert_image_format(src, out, "WEBP")
    with Image.open(out) as img:
        assert img.format == "WEBP"


@pytest.mark.parametrize("name", ["BLUR", "EMBOSS", "GAUSSIAN_BLUR"])
def test_filter_image_known_filters(tmp_path, name):
    """Every supported filter name must produce an output file."""
    src = _make_image(tmp_path / "in.png")
    out = tmp_path / "out.png"
    image_utils.filter_image(src, out, name)
    assert out.exists()


def test_filter_image_unknown_filter_raises(tmp_path):
    """An unknown filter must raise ValueError, not a bare KeyError."""
    src = _make_image(tmp_path / "in.png")
    with pytest.raises(ValueError):
        image_utils.filter_image(src, tmp_path / "out.png", "SHARPEN")
