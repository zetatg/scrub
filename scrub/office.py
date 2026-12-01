"""Word, Excel and PowerPoint files (.docx .xlsx .pptx): they're zip archives of XML.

Metadata lives in docProps/ (author, company, timestamps, editing time), in comment
and tracked-change author names, in photos pasted into the document, and in the
zip entries' own timestamps.
"""
import io
import re
import zipfile

from . import images

CORE_FIELDS = {
    "dc:creator": ("Author", "Author"),
    "cp:lastModifiedBy": ("Author", "Last saved by"),
    "dcterms:created": ("Time", "Created"),
    "dcterms:modified": ("Time", "Last saved"),
    "cp:lastPrinted": ("Time", "Last printed"),
    "cp:revision": ("Other", "Revision number"),
    "dc:title": ("Other", "Title"),
    "dc:subject": ("Other", "Subject"),
    "cp:keywords": ("Other", "Keywords"),
    "dc:description": ("Other", "Comments"),
    "cp:category": ("Other", "Category"),
    "cp:contentStatus": ("Other", "Status"),
}
APP_FIELDS = {
    "Application": ("Software", "Application"),
    "AppVersion": ("Software", "App version"),
    "Company": ("Author", "Company"),
    "Manager": ("Author", "Manager"),
    "Template": ("Software", "Template"),
    "TotalTime": ("Time", "Editing time (minutes)"),
    "HyperlinkBase": ("Other", "Hyperlink base"),
}

EMPTY_CORE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
    'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"/>'
).encode()

# Where people's names hide, per part: attribute names that hold a person's name or initials.
AUTHOR_RULES = [
    (re.compile(r"^word/.+\.xml$"), (b"w:author", b"w15:author", b"w:initials", b"w15:userId")),
    (re.compile(r"^ppt/(commentAuthors|authors)\.xml$"), (b"name", b"initials", b"userId")),
    (re.compile(r"^xl/persons/.+\.xml$"), (b"displayName", b"userId")),
]
XL_AUTHOR = re.compile(rb"<author>([^<]*)</author>")
WORD_DATE = re.compile(rb'\s(?:w:date|w16du:dateUtc)="[^"]*"')
MEDIA = re.compile(r"^(word|xl|ppt)/media/.+\.(jpe?g|png|webp)$", re.I)
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def is_office(d):
    if d[:4] != b"PK\x03\x04":
        return False
    try:
        return "[Content_Types].xml" in zipfile.ZipFile(io.BytesIO(d)).namelist()
    except zipfile.BadZipFile:
        return False


def _fields(xml, table, block):
    s = xml.decode("utf-8", "replace")
    out = []
    for tag, (group, label) in table.items():
        m = re.search(rf"<{tag}(?:\s[^>]*)?>([^<]+)</{tag}>", s)
        if m and m.group(1).strip():
            out.append(images._tag(group, label, m.group(1).strip(), block))
    return out


def _strip_app(xml):
    for tag in APP_FIELDS:
        xml = re.sub(rf"<{tag}(?:\s[^>]*)?(?:/>|>.*?</{tag}>)".encode(), b"", xml, flags=re.S)
    return xml


def _strip_custom(xml):
    return re.sub(rb"(<Properties\b[^>]*?)(?:/>|>.*</Properties>)", rb"\1/>", xml, flags=re.S)


def _attrs_for(name):
    for rule, attrs in AUTHOR_RULES:
        if rule.match(name):
            return attrs
    return ()


def _attr_re(attrs):
    alt = b"|".join(re.escape(a) for a in attrs)
    return re.compile(rb'(?<![\w:])(' + alt + rb')="([^"]*)"')


def _authors(name, xml):
    names = set()
    if re.match(r"^xl/comments\d*\.xml$", name):
        names |= {m.decode("utf-8", "replace") for m in XL_AUTHOR.findall(xml)}
    attrs = _attrs_for(name)
    if attrs:
        for key, val in _attr_re(attrs).findall(xml):
            if val and not key.endswith((b"initials", b"userId")):
                names.add(val.decode("utf-8", "replace"))
    return names


def _anonymise(name, xml):
    if re.match(r"^xl/comments\d*\.xml$", name):
        xml = XL_AUTHOR.sub(b"<author>Author</author>", xml)
    attrs = _attrs_for(name)
    if attrs:
        xml = _attr_re(attrs).sub(lambda m: m.group(1) + (b'="A"' if m.group(1).endswith(b"initials") else b'="Author"'), xml)
    return xml


def _is_author_part(name):
    return bool(_attrs_for(name)) or bool(re.match(r"^xl/comments\d*\.xml$", name))


def scan(d, clean=False):
    zin = zipfile.ZipFile(io.BytesIO(d))
    found, authors, photos, dated = [], set(), 0, 0
    out = io.BytesIO()
    zout = zipfile.ZipFile(out, "w") if clean else None
    for info in zin.infolist():
        name, data = info.filename, zin.read(info)
        new = data
        if name == "docProps/core.xml":
            found += _fields(data, CORE_FIELDS, "core.xml")
            new = EMPTY_CORE
        elif name == "docProps/app.xml":
            found += _fields(data, APP_FIELDS, "app.xml")
            new = _strip_app(data)
        elif name == "docProps/custom.xml":
            props = re.findall(rb'<property\b[^>]*\bname="([^"]*)"', data)
            if props:
                found.append(images._tag("Other", "Custom properties", ", ".join(p.decode() for p in props), "custom.xml"))
            new = _strip_custom(data)
        elif _is_author_part(name):
            authors |= _authors(name, data)
            new = _anonymise(name, data)
            if name.startswith("word/"):
                dated += len(WORD_DATE.findall(new))
                new = WORD_DATE.sub(b"", new)
        elif MEDIA.match(name):
            try:
                kind = detect(data)
                f, cleaned = HANDLERS[kind](data, clean)
            except (ValueError, KeyError, IndexError):
                f, cleaned = [], None
            if any(x["block"] != images.KEEP for x in f):
                photos += 1
                for x in f:
                    if x["group"] in ("Location", "Device", "Author") and x["block"] != images.KEEP:
                        found.append(images._tag(x["group"], f"{x['name']} (in {name.rsplit('/', 1)[1]})", x["value"], "media"))
            if cleaned is not None:
                new = cleaned
        if zout is not None:
            zi = zipfile.ZipInfo(name, ZIP_EPOCH)
            zi.compress_type = info.compress_type
            zi.create_system = 0
            zi.external_attr = 0
            zout.writestr(zi, new)
    if authors - {"Author"}:
        found.append(images._tag("Author", "Comment / tracked-change authors", ", ".join(sorted(authors - {"Author"})), "comments"))
    if dated:
        found.append(images._tag("Time", "Comment / change timestamps", f"{dated} dated edit(s) or comment(s)", "comments"))
    if photos:
        found.append(images._tag("Other", "Photos with metadata", f"{photos} embedded image(s)", "media"))
    stamps = {i.date_time for i in zin.infolist()} - {ZIP_EPOCH}
    if stamps:
        found.append(images._tag("Time", "File timestamps in the archive", "%04d-%02d-%02d %02d:%02d" % max(stamps)[:5], "zip"))
    if zout is None:
        return found, None
    zout.close()
    return found, out.getvalue()


def detect(d):
    if d[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if d[:8] == images.PNG_SIG:
        return "png"
    if d[:4] == b"RIFF" and d[8:12] == b"WEBP":
        return "webp"
    raise ValueError("unsupported")


HANDLERS = {"jpeg": images.jpeg, "png": images.png, "webp": images.webp}
