"""Build test files with known metadata, so the tests don't need real people's photos."""
import io
import zipfile

from PIL import Image
from PIL.TiffImagePlugin import IFDRational

LAT, LON = (43, 14, 20.04), (76, 53, 13.32)  # Almaty: 43.238900, 76.887033


def _image(w=64, h=48):
    img = Image.new("RGB", (w, h))
    img.putdata([((x * 4) % 256, (y * 5) % 256, 120) for y in range(h) for x in range(w)])
    return img


def _exif(orientation=6):
    ex = Image.Exif()
    ex[0x010F] = "Samsung"
    ex[0x0110] = "Galaxy S23"
    ex[0x0131] = "S911BXXU3BWK5"
    ex[0x0132] = "2026:11:20 18:42:07"
    ex[0x0112] = orientation
    ex.get_ifd(0x8769).update({0x9003: "2026:11:20 18:42:07", 0x9010: "+05:00", 0xA431: "R5CW31ABCDE"})
    gps = ex.get_ifd(0x8825)
    gps.update({1: "N", 2: tuple(IFDRational(v) for v in LAT), 3: "E", 4: tuple(IFDRational(v) for v in LON),
                5: b"\x00", 6: IFDRational(812.5), 0x1D: "2026:11:20"})
    return ex


XMP = (b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
       b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description '
       b'xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreatorTool="Adobe Lightroom 9.1"/>'
       b'</rdf:RDF></x:xmpmeta><?xpacket end="w"?>')


def jpeg(trailer=b"MotionPhoto_Data" * 64, comment=True):
    buf = io.BytesIO()
    kw = {"exif": _exif(), "xmp": XMP, "quality": 90}
    if comment:
        kw["comment"] = b"shot by Dana"
    _image().save(buf, "JPEG", **kw)
    return buf.getvalue() + trailer


def png():
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text("Author", "Dana S.")
    info.add_text("Software", "GIMP 2.10.36")
    info.add_itxt("Comment", "привет", zip=True)
    buf = io.BytesIO()
    _image().save(buf, "PNG", pnginfo=info, exif=_exif(orientation=1))
    return buf.getvalue()


def webp():
    buf = io.BytesIO()
    _image().save(buf, "WEBP", exif=_exif(orientation=1), xmp=XMP, lossless=True)
    return buf.getvalue()


CORE = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>Q4 budget DRAFT</dc:title><dc:creator>Dana Sato</dc:creator><cp:lastModifiedBy>Jane Boss</cp:lastModifiedBy><cp:revision>14</cp:revision><dcterms:created xsi:type="dcterms:W3CDTF">2026-11-01T09:12:00Z</dcterms:created><dcterms:modified xsi:type="dcterms:W3CDTF">2026-11-29T23:58:00Z</dcterms:modified></cp:coreProperties>'''
APP = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><Template>Normal.dotm</Template><TotalTime>487</TotalTime><Pages>1</Pages><Words>9</Words><Application>Microsoft Office Word</Application><Company>Acme Holdings LLP</Company><AppVersion>16.0000</AppVersion></Properties>'''
CUSTOM = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="ClientName"><vt:lpwstr>Northwind</vt:lpwstr></property></Properties>'''
TYPES = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="jpeg" ContentType="image/jpeg"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/><Override PartName="/docProps/custom.xml" ContentType="application/vnd.openxmlformats-officedocument.custom-properties+xml"/></Types>'''
RELS = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/><Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/></Relationships>'''
DOC_RELS = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.jpeg"/></Relationships>'''
DOCUMENT = b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:bookmarkStart w:id="0" w:name="intro"/><w:ins w:id="1" w:author="Jane Boss" w:date="2026-11-29T23:50:00Z"><w:r><w:t>Budget is fine.</w:t></w:r></w:ins><w:commentReference w:id="0"/></w:p></w:body></w:document>'''
COMMENTS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:comment w:id="0" w:author="Әлия" w:initials="ӘK" w:date="2026-11-29T22:00:00Z"><w:p><w:r><w:t>check this</w:t></w:r></w:p></w:comment></w:comments>'''.encode()


def docx():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in [("[Content_Types].xml", TYPES), ("_rels/.rels", RELS),
                           ("word/document.xml", DOCUMENT), ("word/_rels/document.xml.rels", DOC_RELS),
                           ("word/comments.xml", COMMENTS), ("word/media/image1.jpeg", jpeg(trailer=b"", comment=False)),
                           ("docProps/core.xml", CORE), ("docProps/app.xml", APP), ("docProps/custom.xml", CUSTOM)]:
            zi = zipfile.ZipInfo(name, (2026, 11, 29, 23, 58, 0))
            zi.compress_type = zipfile.ZIP_STORED if name.endswith(".jpeg") else zipfile.ZIP_DEFLATED
            z.writestr(zi, data)
    return buf.getvalue()


def pdf():
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.add_metadata({"/Author": "Dana Sato", "/Creator": "Microsoft Word 2021", "/CreationDate": "D:20261120184207+05'00'"})
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()
