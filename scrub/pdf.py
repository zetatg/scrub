"""PDFs, via pypdf (optional dependency). The file is rewritten from scratch, which also
drops earlier saved versions that incremental saves leave inside the file."""
from .images import _tag

INFO = {
    "/Author": ("Author", "Author"),
    "/Creator": ("Software", "Created with"),
    "/Producer": ("Software", "PDF producer"),
    "/CreationDate": ("Time", "Created"),
    "/ModDate": ("Time", "Modified"),
    "/Title": ("Other", "Title"),
    "/Subject": ("Other", "Subject"),
    "/Keywords": ("Other", "Keywords"),
}


def _date(v):
    s = str(v)
    if s.startswith("D:") and len(s) >= 10:
        s = s[2:]
        return f"{s[0:4]}-{s[4:6]}-{s[6:8]}" + (f" {s[8:10]}:{s[10:12]}" if len(s) >= 12 else "")
    return s


def pdf(d, clean=False):
    import io
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as e:
        raise ValueError("PDF support needs pypdf: pip install pypdf") from e
    reader = PdfReader(io.BytesIO(d))
    if reader.is_encrypted:
        raise ValueError("this PDF is encrypted; remove the password first")
    found = []
    info = reader.metadata or {}
    for key, (group, label) in INFO.items():
        if info.get(key):
            v = info[key]
            found.append(_tag(group, label, _date(v) if "Date" in key else str(v), "Info"))
    for key in info:
        if key not in INFO and info.get(key):
            found.append(_tag("Other", key.lstrip("/"), str(info[key])[:200], "Info"))
    root = reader.trailer["/Root"]
    if "/Metadata" in root:
        found.append(_tag("Other", "XMP metadata", "document-level XMP packet", "XMP"))
    revisions = d.count(b"%%EOF")
    if revisions > 1:
        found.append(_tag("Other", "Earlier versions", f"{revisions - 1} previous save(s) still inside the file", "Updates"))
    if not clean:
        return found, None
    w = PdfWriter(clone_from=reader)
    w.metadata = None
    if "/Metadata" in w._root_object:
        del w._root_object["/Metadata"]
    for page in w.pages:
        for k in ("/PieceInfo", "/Metadata"):
            if k in page:
                del page[k]
    buf = io.BytesIO()
    w.write(buf)
    return found, buf.getvalue()
