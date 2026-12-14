"""Tests for the byte-based transformations used by the Celery worker."""

from io import BytesIO

import pytest
from app.utils import image_utils
from PIL import Image


def make_bytes(size=(100, 60), mode="RGB", color=(200, 10, 10), fmt="PNG") -> bytes:
    """Build real encoded image bytes, so Pillow decoding is exercised too."""
    out = BytesIO()
    Image.new(mode, size, color).save(out, format=fmt)
    return out.getvalue()


def open_bytes(data: bytes) -> Image.Image:
    return Image.open(BytesIO(data))


def test_image_from_bytes_returns_a_usable_image():
    """The decoded image must survive the in-memory stream being closed."""
    img = image_utils.image_from_bytes(make_bytes())

    assert img.size == (100, 60)
    assert img.getpixel((0, 0)) == (200, 10, 10)


def test_image_from_bytes_rejects_empty_data():
    with pytest.raises(ValueError):
        image_utils.image_from_bytes(b"")


def test_image_to_bytes_flattens_alpha_for_jpeg():
    """JPEG cannot store alpha; RGBA input must become RGB."""
    out = image_utils.image_to_bytes(Image.new("RGBA", (4, 4), (255, 0, 0, 128)), "jpeg")

    with open_bytes(out) as img:
        assert img.format == "JPEG"
        assert img.mode == "RGB"


def test_resize_image_bytes_keeps_ratio_and_format():
    out = image_utils.resize_image_bytes(make_bytes(), 50, 50, "PNG")

    with open_bytes(out) as img:
        assert img.size == (50, 30)
        assert img.format == "PNG"


def test_resize_image_bytes_enlarges_small_image():
    out = image_utils.resize_image_bytes(make_bytes(), 500, 500)

    with open_bytes(out) as img:
        assert img.size == (500, 300)


def test_resize_image_bytes_rejects_non_positive_max():
    with pytest.raises(ValueError):
        image_utils.resize_image_bytes(make_bytes(), 0, 10)


def test_crop_image_bytes_is_centred_by_default():
    out = image_utils.crop_image_bytes(make_bytes(), 40, 20)

    with open_bytes(out) as img:
        assert img.size == (40, 20)


def test_crop_image_bytes_honours_offsets():
    """x/y must select the requested corner, not always the centre."""
    img = Image.new("RGB", (100, 60), (0, 0, 255))
    img.paste((255, 0, 0), (0, 0, 50, 60))  # left half red, right half blue
    out = BytesIO()
    img.save(out, format="PNG")
    data = out.getvalue()

    left = image_utils.crop_image_bytes(data, 10, 10, x=0, y=0)
    right = image_utils.crop_image_bytes(data, 10, 10, x=90, y=0)

    with open_bytes(left) as img_left, open_bytes(right) as img_right:
        assert img_left.getpixel((0, 0)) == (255, 0, 0)
        assert img_right.getpixel((0, 0)) == (0, 0, 255)


def test_crop_image_bytes_rejects_box_outside_the_image():
    with pytest.raises(ValueError):
        image_utils.crop_image_bytes(make_bytes(), 10, 10, x=95, y=0)


def test_crop_image_bytes_rejects_box_larger_than_image():
    with pytest.raises(ValueError):
        image_utils.crop_image_bytes(make_bytes(size=(10, 10)), 20, 5)


def test_rotate_image_bytes_expands_the_canvas():
    out = image_utils.rotate_image_bytes(make_bytes(), 90)

    with open_bytes(out) as img:
        assert img.size == (60, 100)


def test_filter_image_bytes_grayscale_removes_colour():
    out = image_utils.filter_image_bytes(make_bytes(), "grayscale")

    with open_bytes(out) as img:
        red, green, blue = img.convert("RGB").getpixel((0, 0))
        assert red == green == blue


def test_filter_image_bytes_unknown_filter_raises():
    with pytest.raises(ValueError):
        image_utils.filter_image_bytes(make_bytes(), "SHARPEN")


def test_thumbnail_image_bytes_shrinks_but_never_enlarges():
    small = image_utils.thumbnail_image_bytes(make_bytes(), 40)
    big = image_utils.thumbnail_image_bytes(make_bytes(), 500)

    with open_bytes(small) as img_small, open_bytes(big) as img_big:
        assert img_small.size == (40, 24)
        assert img_big.size == (100, 60)


def test_thumbnail_image_bytes_rejects_non_positive_size():
    with pytest.raises(ValueError):
        image_utils.thumbnail_image_bytes(make_bytes(), 0)


def test_transform_image_bytes_accepts_legacy_parameter_names():
    """The dispatcher should accept width/max_width and degrees/angle alike."""
    resized = image_utils.transform_image_bytes(
        make_bytes(), "resize", {"max_width": 50, "max_height": 50}
    )
    rotated = image_utils.transform_image_bytes(
        make_bytes(), "rotate", {"degrees": 90}
    )

    with open_bytes(resized) as img_resized, open_bytes(rotated) as img_rotated:
        assert img_resized.size == (50, 30)
        assert img_rotated.size == (60, 100)


def test_transform_image_bytes_dispatches_every_supported_type():
    data = make_bytes()
    cases = {
        "resize": {"width": 40, "height": 40},
        "crop": {"width": 20, "height": 20},
        "rotate": {"angle": 90},
        "filter": {"name": "BLUR"},
        "thumbnail": {"size": 32},
    }

    for kind, params in cases.items():
        assert image_utils.transform_image_bytes(data, kind, params)


def test_transform_image_bytes_rejects_unknown_type():
    with pytest.raises(ValueError):
        image_utils.transform_image_bytes(make_bytes(), "pixelate", {})


def test_transform_image_bytes_reports_missing_parameters():
    with pytest.raises(ValueError):
        image_utils.transform_image_bytes(make_bytes(), "resize", {"width": 10})
