"""Just enough of EXIF/TIFF to show people what their photos say about them."""
import struct

TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}

IFD0 = {
    0x010F: ("Device", "Camera make"),
    0x0110: ("Device", "Camera model"),
    0x0131: ("Software", "Software"),
    0x0132: ("Time", "Modified"),
    0x013B: ("Author", "Artist"),
    0x8298: ("Author", "Copyright"),
    0x010E: ("Other", "Description"),
    0x9C9D: ("Author", "Author (Windows)"),
}
EXIF_IFD = {
    0x9003: ("Time", "Taken"),
    0x9004: ("Time", "Digitized"),
    0x9010: ("Time", "Time zone"),
    0x9011: ("Time", "Time zone"),
    0xA430: ("Author", "Camera owner"),
    0xA431: ("Device", "Camera serial number"),
    0xA433: ("Device", "Lens make"),
    0xA434: ("Device", "Lens model"),
    0xA435: ("Device", "Lens serial number"),
    0xA420: ("Device", "Unique image ID"),
    0x927C: ("Device", "Maker notes"),
}


def _read_ifd(t, off, le):
    """Return {tag: value} for one IFD, plus the offset of the next IFD."""
    e = "<" if le else ">"
    if off < 8 or off + 2 > len(t):
        return {}, 0
    n = struct.unpack_from(e + "H", t, off)[0]
    out = {}
    for i in range(n):
        p = off + 2 + 12 * i
        if p + 12 > len(t):
            break
        tag, typ, count = struct.unpack_from(e + "HHI", t, p)
        size = TYPE_SIZE.get(typ, 0) * count
        if size == 0:
            continue
        vo = p + 8 if size <= 4 else struct.unpack_from(e + "I", t, p + 8)[0]
        if vo + size > len(t):
            continue
        raw = t[vo:vo + size]
        if typ == 2:
            val = raw.split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        elif typ == 3:
            val = list(struct.unpack(e + "%dH" % count, raw))
        elif typ in (4, 9):
            val = list(struct.unpack(e + "%d%s" % (count, "I" if typ == 4 else "i"), raw))
        elif typ in (5, 10):
            nums = struct.unpack(e + "%d%s" % (2 * count, "I" if typ == 5 else "i"), raw)
            val = [nums[k] / nums[k + 1] if nums[k + 1] else 0.0 for k in range(0, len(nums), 2)]
        else:
            val = bytes(raw)
        out[tag] = val
    nxt_p = off + 2 + 12 * n
    nxt = struct.unpack_from(e + "I", t, nxt_p)[0] if nxt_p + 4 <= len(t) else 0
    return out, nxt


def _text(tag, v):
    if tag == 0x9C9D and isinstance(v, (bytes, list)):  # XP tags are UTF-16LE bytes
        b = bytes(v) if isinstance(v, list) else v
        return b.decode("utf-16-le", "replace").rstrip("\0")
    if tag == 0x927C:
        return f"{len(v):,} bytes of vendor data (can include serial numbers)"
    if tag == 0xA420 and isinstance(v, str):
        return v
    if isinstance(v, bytes):
        return v.rstrip(b"\0").decode("ascii", "replace") or f"{len(v)} bytes"
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    return str(v)


def _dms(v, ref):
    if not isinstance(v, list) or len(v) != 3:
        return None
    deg = v[0] + v[1] / 60 + v[2] / 3600
    return -deg if ref in ("S", "W") else deg


def parse(tiff):
    """Parse a TIFF/EXIF blob. Returns (findings, orientation)."""
    t = bytes(tiff)
    if len(t) < 8 or t[:2] not in (b"II", b"MM"):
        return [("Other", "EXIF", "unreadable")], 1
    le = t[:2] == b"II"
    ifd0_off = struct.unpack_from("<I" if le else ">I", t, 4)[0]
    ifd0, ifd1_off = _read_ifd(t, ifd0_off, le)
    found = []
    for tag, (group, label) in IFD0.items():
        if tag in ifd0:
            found.append((group, label, _text(tag, ifd0[tag])))
    if 0x8769 in ifd0:
        exif, _ = _read_ifd(t, ifd0[0x8769][0], le)
        for tag, (group, label) in EXIF_IFD.items():
            if tag in exif:
                found.append((group, label, _text(tag, exif[tag])))
    if 0x8825 in ifd0:
        gps, _ = _read_ifd(t, ifd0[0x8825][0], le)
        lat = _dms(gps.get(2), gps.get(1))
        lon = _dms(gps.get(4), gps.get(3))
        if lat is not None and lon is not None:
            found.append(("Location", "GPS position", f"{lat:.6f}, {lon:.6f}"))
        if isinstance(gps.get(6), list):
            below = isinstance(gps.get(5), bytes) and gps[5][:1] == b"\x01"
            found.append(("Location", "Altitude", f"{-gps[6][0] if below else gps[6][0]:.1f} m"))
        if isinstance(gps.get(0x1D), str):
            found.append(("Location", "GPS date", gps[0x1D]))
        if lat is None and gps:
            found.append(("Location", "GPS data", f"{len(gps)} fields"))
    if ifd1_off:
        found.append(("Other", "Embedded thumbnail", "a small copy of the original photo (survives crops and edits)"))
    o = ifd0.get(0x0112, [1])
    return found, o[0] if isinstance(o, list) and 1 <= o[0] <= 8 else 1


def orientation_only(orientation):
    """A minimal big-endian TIFF block holding nothing but the orientation tag."""
    return b"MM\0*" + struct.pack(">IH", 8, 1) + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + b"\0\0\0\0"
