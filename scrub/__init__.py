"""scrub: find and remove hidden metadata (GPS, device, author, timestamps) from files."""
__version__ = "1.0.0"

from . import images, office, pdf
from .images import KEEP

KINDS = {
    "jpeg": ("JPEG image", images.jpeg),
    "png": ("PNG image", images.png),
    "webp": ("WebP image", images.webp),
    "office": ("Office document", office.scan),
    "pdf": ("PDF", pdf.pdf),
}


def kind_of(data: bytes) -> str:
    """Identify the file by its first bytes, not its extension."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == images.PNG_SIG:
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:5] == b"%PDF-":
        return "pdf"
    if office.is_office(data):
        return "office"
    raise ValueError("unsupported file type (supported: JPEG, PNG, WebP, PDF, .docx/.xlsx/.pptx)")


def inspect(data: bytes) -> dict:
    kind = kind_of(data)
    found, _ = KINDS[kind][1](data, False)
    return {"kind": kind, "label": KINDS[kind][0], "found": found}


def clean(data: bytes) -> tuple[bytes, dict]:
    """Return the cleaned file and the report of what was in it."""
    kind = kind_of(data)
    found, out = KINDS[kind][1](data, True)
    return out, {"kind": kind, "label": KINDS[kind][0], "found": found}
