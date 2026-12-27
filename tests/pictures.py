"""A real picture for a test that sends one."""
import io

from PIL import Image


def jpeg(color: str = "navy") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(out, "JPEG")
    return out.getvalue()
