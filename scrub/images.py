"""JPEG, PNG and WebP: list metadata blocks and rewrite the file without them.

Nothing is re-encoded. The image data is copied byte for byte, so quality doesn't change.
"""
import re
import struct
import zlib

from . import exif

KEEP = "kept"


def _xmp(data):
    """Pull the identifying bits out of an XMP packet."""
    s = bytes(data).decode("utf-8", "replace")
    out = []
    fields = [
        ("Software", "Creator tool", r"CreatorTool"),
        ("Author", "Creator", r"dc:creator"),
        ("Author", "Rights", r"dc:rights"),
        ("Time", "Created", r"xmp:CreateDate|photoshop:DateCreated"),
        ("Time", "Modified", r"xmp:ModifyDate"),
        ("Device", "Lens", r"aux:Lens"),
        ("Device", "Serial number", r"aux:SerialNumber"),
        ("Location", "GPS position", r"exif:GPSLatitude"),
        ("Location", "City", r"photoshop:City"),
        ("Location", "Country", r"photoshop:Country"),
        ("Other", "Original file", r"xmpMM:OriginalDocumentID|xmpMM:DocumentID"),
    ]
    for group, label, key in fields:
        m = re.search(rf'(?:{key})="([^"]+)"', s) or re.search(
            rf"<(?:{key})>\s*(?:<rdf:(?:Seq|Bag|Alt)>\s*<rdf:li[^>]*>)?([^<]+)<", s)
        if m:
            out.append((group, label, m.group(1).strip()))
    n = len(re.findall(r"<rdf:li[^>]*stEvt:action|stEvt:action=", s))
    if n:
        out.append(("Software", "Edit history", f"{n} recorded edits"))
    if not out:
        out.append(("Other", "XMP", f"{len(data):,} bytes"))
    return out


def _tag(group, label, value, block):
    return {"group": group, "name": label, "value": value, "block": block}


# ---------------------------------------------------------------- JPEG

def _jpeg_segments(d):
    """Yield (marker, start, end) for the header segments, then ('scan', start, eoi_end)."""
    if d[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    i = 2
    while i < len(d):
        if d[i] != 0xFF:
            raise ValueError("broken JPEG: expected a marker")
        while i < len(d) and d[i] == 0xFF:
            i += 1
        if i >= len(d):
            break
        m = d[i]
        start = i - 1
        i += 1
        if m == 0xD9:
            yield "eoi", start, i
            return
        if 0xD0 <= m <= 0xD7 or m == 0x01:
            yield m, start, i
            continue
        seg_len = struct.unpack_from(">H", d, i)[0]
        end = i + seg_len
        if m != 0xDA:
            yield m, start, end
            i = end
            continue
        # Start of scan: entropy-coded data runs until a real marker. Copy everything up to EOI.
        j = end
        while j < len(d) - 1:
            if d[j] == 0xFF and d[j + 1] == 0xD9:
                yield "scan", start, j + 2
                return
            j += 1
        yield "scan", start, len(d)
        return


def _jpeg_name(m, body):
    if m == 0xE1 and body.startswith(b"Exif\0\0"):
        return "exif"
    if m == 0xE1 and b"http://ns.adobe.com/xap/1.0/" in body[:40]:
        return "xmp"
    if m == 0xE1 and body.startswith(b"http://ns.adobe.com/xmp/extension/"):
        return "xmp"
    if m == 0xE2 and body.startswith(b"ICC_PROFILE\0"):
        return "icc"
    if m == 0xE2 and body.startswith(b"MPF\0"):
        return "mpf"
    if m == 0xED:
        return "iptc"
    if m == 0xFE:
        return "comment"
    if m == 0xE0 and body.startswith(b"JFIF\0"):
        return "jfif"
    if m == 0xEE and body.startswith(b"Adobe"):
        return "adobe"
    if 0xE0 <= m <= 0xEF:
        return "app%d" % (m - 0xE0)
    return None


# Blocks the image needs to look right: colour profile, JFIF density, Adobe colour transform.
JPEG_KEEP = {"icc", "jfif", "adobe"}


def jpeg(d, clean=False):
    found, out, orientation, trailing = [], [b"\xff\xd8"], 1, 0
    for m, s, e in _jpeg_segments(d):
        if m in ("scan", "eoi"):
            out.append(d[s:e])
            trailing = len(d) - e
            break
        name = _jpeg_name(m, d[s + 4:e]) if isinstance(m, int) else None
        body = d[s + 4:e]
        if name is None or name in JPEG_KEEP:
            out.append(d[s:e])
            continue
        if name == "exif":
            items, orientation = exif.parse(body[6:])
            found += [_tag(g, n, v, "EXIF") for g, n, v in items]
        elif name == "xmp":
            found += [_tag(g, n, v, "XMP") for g, n, v in _xmp(body)]
        elif name == "iptc":
            found.append(_tag("Other", "IPTC / Photoshop", f"{len(body):,} bytes (captions, keywords, credits)", "IPTC"))
        elif name == "comment":
            found.append(_tag("Other", "Comment", body.decode("utf-8", "replace").strip()[:200], "Comment"))
        elif name == "mpf":
            found.append(_tag("Other", "Multi-picture index", "points at extra images stored after the photo", "MPF"))
        else:
            found.append(_tag("Other", "Vendor block " + name.upper(), f"{len(body):,} bytes", name.upper()))
    if trailing:
        found.append(_tag("Other", "Data after the image", f"{trailing:,} bytes (motion photo, depth map or another hidden image)", "Trailer"))
    if orientation != 1:
        found.append(_tag("Other", "Orientation", f"{orientation} (kept so the photo isn't rotated)", KEEP))
    if not clean:
        return found, None
    if orientation != 1:
        block = b"Exif\0\0" + exif.orientation_only(orientation)
        out.insert(1, b"\xff\xe1" + struct.pack(">H", len(block) + 2) + block)
    return found, b"".join(out)


# ---------------------------------------------------------------- PNG

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_DROP = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}


def _png_chunks(d):
    if d[:8] != PNG_SIG:
        raise ValueError("not a PNG")
    i = 8
    while i + 12 <= len(d):
        n = struct.unpack_from(">I", d, i)[0]
        typ = bytes(d[i + 4:i + 8])
        yield typ, i, i + 12 + n, d[i + 8:i + 8 + n]
        i += 12 + n
        if typ == b"IEND":
            break


def _png_text(typ, body):
    key, _, rest = bytes(body).partition(b"\0")
    key = key.decode("latin-1")
    try:
        if typ == b"tEXt":
            text = rest.decode("latin-1")
        elif typ == b"zTXt":
            text = zlib.decompress(rest[1:]).decode("latin-1")
        else:
            comp, _method, rest = rest[0], rest[1], rest[2:]
            _lang, _, rest = rest.partition(b"\0")
            _tkey, _, rest = rest.partition(b"\0")
            text = (zlib.decompress(rest) if comp else rest).decode("utf-8", "replace")
    except (zlib.error, IndexError):
        text = "(unreadable)"
    return key, text


def _chunk(typ, body):
    return struct.pack(">I", len(body)) + typ + body + struct.pack(">I", zlib.crc32(typ + body))


def png(d, clean=False):
    found, out, orientation = [], [PNG_SIG], 1
    for typ, s, e, body in _png_chunks(d):
        if typ not in PNG_DROP:
            out.append(d[s:e])
            continue
        if typ == b"eXIf":
            items, orientation = exif.parse(body)
            found += [_tag(g, n, v, "EXIF") for g, n, v in items]
        elif typ == b"tIME":
            y, mo, da, h, mi, se = struct.unpack(">HBBBBB", bytes(body[:7]))
            found.append(_tag("Time", "Last modified", f"{y:04}-{mo:02}-{da:02} {h:02}:{mi:02}:{se:02} UTC", "tIME"))
        else:
            key, text = _png_text(typ, body)
            if key == "XML:com.adobe.xmp":
                found += [_tag(g, n, v, "XMP") for g, n, v in _xmp(text.encode())]
            else:
                group = "Software" if key == "Software" else "Author" if key in ("Author", "Copyright") else \
                    "Time" if key == "Creation Time" else "Other"
                found.append(_tag(group, key, text.strip()[:200], typ.decode()))
    if orientation != 1:
        found.append(_tag("Other", "Orientation", f"{orientation} (kept so the image isn't rotated)", KEEP))
    if not clean:
        return found, None
    if orientation != 1:
        out.insert(2, _chunk(b"eXIf", exif.orientation_only(orientation)))  # right after IHDR
    return found, b"".join(out)


# ---------------------------------------------------------------- WebP

def webp(d, clean=False):
    if d[:4] != b"RIFF" or d[8:12] != b"WEBP":
        raise ValueError("not a WebP")
    found, chunks, i = [], [], 12
    while i + 8 <= len(d):
        typ = bytes(d[i:i + 4])
        n = struct.unpack_from("<I", d, i + 4)[0]
        body = d[i + 8:i + 8 + n]
        end = i + 8 + n + (n & 1)
        chunks.append((typ, d[i:end]))
        if typ == b"EXIF":
            blob = body[6:] if body[:6] == b"Exif\0\0" else body
            items, _ = exif.parse(blob)
            found += [_tag(g, n_, v, "EXIF") for g, n_, v in items]
        elif typ == b"XMP ":
            found += [_tag(g, n_, v, "XMP") for g, n_, v in _xmp(body)]
        i = end
    if not clean:
        return found, None
    out = []
    for typ, raw in chunks:
        if typ in (b"EXIF", b"XMP "):
            continue
        if typ == b"VP8X":
            raw = bytearray(raw)
            raw[8] &= ~0x0C & 0xFF  # clear the "has EXIF" and "has XMP" flags
            raw = bytes(raw)
        out.append(raw)
    body = b"WEBP" + b"".join(out)
    return found, b"RIFF" + struct.pack("<I", len(body)) + body
