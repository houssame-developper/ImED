"""Image transformation helpers.

Two families of functions live here:

- **path based** (``*_image``): open a file, transform it and save to a path.
  Used by scripts and the existing tests.
- **byte based** (``*_bytes``): take the encoded image bytes and return new
  bytes. The Celery worker uses these because GridFS gives it bytes, not files.

``transform_image_bytes`` is the dispatcher the worker calls; it maps a
``transformation_type`` + ``parameters`` payload to the right helper.
"""

from io import BytesIO

from PIL import Image, ImageFilter

# Filters that need no extra argument; the value is a ready-to-use PIL object.
FILTER_MAP = {
    "BLUR": ImageFilter.BLUR,
    "EMBOSS": ImageFilter.EMBOSS,
    "SMOOTH": ImageFilter.SMOOTH,
}

# Formats the storage layer accepts; JPG is normalised to JPEG on the way in.
SUPPORTED_FORMATS = {"PNG", "JPEG", "WEBP"}


# --- shared helpers -----------------------------------------------------


def _normalize_format(image_format: str | None) -> str:
    """Return a PIL format name, rejecting formats the API does not store."""
    fmt = (image_format or "PNG").upper()
    if fmt == "JPG":
        fmt = "JPEG"
    if fmt not in SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported output format: {image_format}")
    return fmt


def _apply_filter(img: Image.Image, filter_name: str, radius: float) -> Image.Image:
    """Apply one named filter, including GRAYSCALE, which is a mode change."""
    name = (filter_name or "").strip().upper()
    if name == "GRAYSCALE":
        # "L" is single channel; converting back to RGB keeps PNG/WebP/JPEG valid.
        return img.convert("L").convert("RGB")
    if name == "GAUSSIAN_BLUR":
        return img.filter(ImageFilter.GaussianBlur(radius=radius))
    if name in FILTER_MAP:
        return img.filter(FILTER_MAP[name])
    raise ValueError(f"Unknown filter: {filter_name}")


def _pick(parameters: dict, *names: str):
    """Read the first present key; raise a clear error when all are missing."""
    for name in names:
        if name in parameters and parameters[name] is not None:
            return parameters[name]
    raise ValueError(f"Missing parameter: {' or '.join(names)}")


# --- bytes <-> Pillow ---------------------------------------------------


def image_from_bytes(data: bytes) -> Image.Image:
    """Decode image bytes into a Pillow image that survives closing the file.

    ``copy()`` detaches the pixels from the in-memory stream, so callers can
    use the image after the ``with`` block without "closed file" errors.
    """
    if not data:
        raise ValueError("Empty image data")
    with Image.open(BytesIO(data)) as img:
        img.load()
        return img.copy()


def image_to_bytes(img: Image.Image, image_format: str = "PNG") -> bytes:
    """Encode a Pillow image, flattening transparency when JPEG is requested."""
    fmt = _normalize_format(image_format)
    target = img
    # JPEG has no alpha channel, so RGBA/P images must become RGB first.
    if fmt == "JPEG" and img.mode not in ("RGB", "L"):
        target = img.convert("RGB")
    out = BytesIO()
    target.save(out, format=fmt)
    return out.getvalue()


# --- path based transformations (existing public API) -------------------


def get_image_size(image_path):
    """
    Get the size of an image.

    Args:
        image_path (str): The path to the image file.

    Returns:
        tuple: A tuple containing the width and height of the image.
    """
    with Image.open(image_path) as img:
        return img.size


def resize_image(image_path, output_path, max_width, max_height):
    """
    Resize an image to fit within the specified maximum width and height.

    Args:
        image_path (str): The path to the input image file.
        output_path (str): The path to save the resized image.
        max_width (int): The maximum width of the resized image.
        max_height (int): The maximum height of the resized image.
    """
    if max_width <= 0 or max_height <= 0:
        raise ValueError("max_width and max_height must be positive")

    with Image.open(image_path) as img:
        # Scale to fit inside the box; aspect ratio is kept and enlarging is allowed.
        scale = min(max_width / img.width, max_height / img.height)
        new_size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
        img_resized = img.resize(new_size, Image.Resampling.LANCZOS)
        img_resized.save(output_path)


def crop_image(image_path, output_path, crop_width, crop_height):
    """
    Crop an image to the specified width and height.

    Args:
        image_path (str): The path to the input image file.
        output_path (str): The path to save the cropped image.
        crop_width (int): The width of the cropped image.
        crop_height (int): The height of the cropped image.
    """
    with Image.open(image_path) as img:
        img_width, img_height = img.size
        crop_width = int(crop_width)
        crop_height = int(crop_height)

        if crop_width > img_width:
            raise ValueError("crop_width is higher than img_width")
        if crop_height > img_height:
            raise ValueError("crop_height is higher than img_height")

        # Integer box keeps the result exactly crop_width x crop_height (centered).
        left = (img_width - crop_width) // 2
        top = (img_height - crop_height) // 2
        img_cropped = img.crop((left, top, left + crop_width, top + crop_height))
        img_cropped.save(output_path)


def rotate_image(image_path, output_path, angle):
    """
    Rotate an image by a specified angle.

    Args:
        image_path (str): The path to the input image file.
        output_path (str): The path to save the rotated image.
        angle (float): The angle in degrees.
            Positive values rotate counter-clockwise.
    """
    with Image.open(image_path) as img:
        img_rotated = img.rotate(angle, expand=True)
        img_rotated.save(output_path)


def convert_image_format(image_path, output_path, output_format):
    """
    Convert an image to a different format.

    Args:
        image_path (str): The path to the input image file.
        output_path (str): The path to save the converted image.
        output_format (str): The desired format (e.g., 'JPEG', 'PNG', 'WEBP').
    """
    with Image.open(image_path) as img:
        # JPEG cannot store transparency, so flatten alpha modes to RGB first.
        if output_format.upper() in ("JPEG", "JPG") and img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.save(output_path, format=output_format)


def filter_image(image_path, output_path, filter_name: str, radius: float = 2.0):
    """
    Apply a filter to an image.

    Args:
        image_path (str): The path to the input image file.
        output_path (str): The path to save the filtered image.
        filter_name (str): BLUR, EMBOSS, SMOOTH, GAUSSIAN_BLUR or GRAYSCALE.
        radius (float): Blur radius, used only by GAUSSIAN_BLUR.
    """
    with Image.open(image_path) as img:
        _apply_filter(img, filter_name, radius).save(output_path)


# --- byte based transformations (used by the Celery worker) -------------


def resize_image_bytes(
    data: bytes, max_width: int, max_height: int, image_format: str = "PNG"
) -> bytes:
    """Scale bytes down/up to fit a box, keeping the aspect ratio."""
    max_width, max_height = int(max_width), int(max_height)
    if max_width <= 0 or max_height <= 0:
        raise ValueError("max_width and max_height must be positive")

    img = image_from_bytes(data)
    # Same fit-inside-the-box math as resize_image(), so both paths agree.
    scale = min(max_width / img.width, max_height / img.height)
    size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    return image_to_bytes(img.resize(size, Image.Resampling.LANCZOS), image_format)


def crop_image_bytes(
    data: bytes,
    crop_width: int,
    crop_height: int,
    x: int | None = None,
    y: int | None = None,
    image_format: str = "PNG",
) -> bytes:
    """Cut an exact box; centred by default, or anchored at (x, y) when given."""
    crop_width, crop_height = int(crop_width), int(crop_height)
    if crop_width <= 0 or crop_height <= 0:
        raise ValueError("crop_width and crop_height must be positive")

    img = image_from_bytes(data)
    if crop_width > img.width or crop_height > img.height:
        raise ValueError("crop box is larger than the image")

    # Without explicit coordinates, take the centre of the image.
    left = (img.width - crop_width) // 2 if x is None else int(x)
    top = (img.height - crop_height) // 2 if y is None else int(y)
    if left < 0 or top < 0 or left + crop_width > img.width or top + crop_height > img.height:
        raise ValueError("crop box is outside the image")

    box = (left, top, left + crop_width, top + crop_height)
    return image_to_bytes(img.crop(box), image_format)


def rotate_image_bytes(data: bytes, angle: float, image_format: str = "PNG") -> bytes:
    """Rotate bytes counter-clockwise; ``expand`` grows the canvas to fit."""
    img = image_from_bytes(data)
    # expand=True swaps width/height for 90/270 degrees instead of clipping.
    rotated = img.rotate(float(angle), expand=True)
    return image_to_bytes(rotated, image_format)


def filter_image_bytes(
    data: bytes, filter_name: str, radius: float = 2.0, image_format: str = "PNG"
) -> bytes:
    """Apply BLUR/EMBOSS/SMOOTH/GAUSSIAN_BLUR/GRAYSCALE to the image bytes."""
    img = image_from_bytes(data)
    return image_to_bytes(_apply_filter(img, filter_name, float(radius)), image_format)


def thumbnail_image_bytes(data: bytes, size: int, image_format: str = "PNG") -> bytes:
    """Shrink bytes inside a ``size`` x ``size`` box; small images are not enlarged."""
    size = int(size)
    if size <= 0:
        raise ValueError("size must be positive")

    img = image_from_bytes(data)
    # thumbnail() changes the image in place and never upscales.
    img.thumbnail((size, size), Image.Resampling.LANCZOS)
    return image_to_bytes(img, image_format)


def transform_image_bytes(
    data: bytes,
    transformation_type: str,
    parameters: dict | None,
    image_format: str = "PNG",
) -> bytes:
    """Dispatch one transformation request to the matching byte helper.

    ``parameters`` uses the UI keys, with aliases for the long-standing names:
    resize accepts ``width``/``height`` or ``max_width``/``max_height``;
    rotate accepts ``angle`` or ``degrees``; filter accepts ``name`` or
    ``filter``. Unknown types raise ``ValueError`` so the worker marks the
    job as failed instead of silently keeping the original bytes.
    """
    kind = (transformation_type or "").strip().lower()
    params = parameters or {}

    if kind == "resize":
        return resize_image_bytes(
            data,
            _pick(params, "width", "max_width"),
            _pick(params, "height", "max_height"),
            image_format,
        )
    if kind == "crop":
        return crop_image_bytes(
            data,
            _pick(params, "width", "crop_width"),
            _pick(params, "height", "crop_height"),
            params.get("x"),
            params.get("y"),
            image_format,
        )
    if kind == "rotate":
        return rotate_image_bytes(
            data, _pick(params, "angle", "degrees"), image_format
        )
    if kind == "filter":
        return filter_image_bytes(
            data,
            _pick(params, "name", "filter"),
            float(params.get("radius", 2.0)),
            image_format,
        )
    if kind == "thumbnail":
        return thumbnail_image_bytes(
            data, _pick(params, "size", "max_size"), image_format
        )

    raise ValueError(
        f"Unsupported transformation: {transformation_type!r}; "
        "supported: resize, crop, rotate, filter, thumbnail"
    )
