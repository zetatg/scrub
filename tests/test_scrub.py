import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from PIL import Image  # noqa: E402

import fixtures  # noqa: E402
import scrub  # noqa: E402
from scrub import KEEP  # noqa: E402
from scrub.__main__ import main  # noqa: E402

try:
    import pypdf  # noqa: F401
    HAVE_PYPDF = True
except ImportError:
    HAVE_PYPDF = False


def names(report):
    return {f["name"] for f in report["found"] if f["block"] != KEEP}


def value(report, name):
    return next(f["value"] for f in report["found"] if f["name"] == name)


def pixels(data):
    img = Image.open(io.BytesIO(data))
    img.load()
    return img.convert("RGB").tobytes()


class Photos(unittest.TestCase):
    def test_jpeg_finds_everything(self):
        r = scrub.inspect(fixtures.jpeg())
        self.assertEqual(value(r, "GPS position"), "43.238900, 76.887033")
        self.assertEqual(value(r, "Camera serial number"), "R5CW31ABCDE")
        self.assertEqual(value(r, "Creator tool"), "Adobe Lightroom 9.1")
        self.assertIn("Data after the image", names(r))
        self.assertIn("Comment", names(r))

    def test_jpeg_clean_keeps_pixels_and_rotation(self):
        before = fixtures.jpeg()
        after, _ = scrub.clean(before)
        self.assertEqual(names(scrub.inspect(after)), set())
        self.assertEqual(pixels(before), pixels(after))
        self.assertEqual(Image.open(io.BytesIO(after)).getexif().get(0x0112), 6)
        self.assertTrue(after.endswith(b"\xff\xd9"))  # trailing motion-photo data is gone

    def test_png_clean(self):
        before = fixtures.png()
        r = scrub.inspect(before)
        self.assertEqual(value(r, "Author"), "Dana S.")
        self.assertEqual(value(r, "Comment"), "привет")
        after, _ = scrub.clean(before)
        self.assertEqual(names(scrub.inspect(after)), set())
        self.assertEqual(pixels(before), pixels(after))

    def test_webp_clean(self):
        before = fixtures.webp()
        self.assertIn("GPS position", names(scrub.inspect(before)))
        after, _ = scrub.clean(before)
        self.assertEqual(names(scrub.inspect(after)), set())
        self.assertEqual(pixels(before), pixels(after))
        self.assertEqual(after[12:16], b"VP8X")
        self.assertEqual(after[20] & 0x0C, 0)  # "has EXIF" / "has XMP" flags cleared

    def test_clean_file_is_stable(self):
        once, _ = scrub.clean(fixtures.jpeg())
        twice, _ = scrub.clean(once)
        self.assertEqual(once, twice)

    def test_type_comes_from_content_not_extension(self):
        self.assertEqual(scrub.kind_of(fixtures.png()), "png")
        with self.assertRaisesRegex(ValueError, "unsupported"):
            scrub.inspect(b"hello, not an image")


class Office(unittest.TestCase):
    def setUp(self):
        self.before = fixtures.docx()
        self.after, self.report = scrub.clean(self.before)
        self.zip = zipfile.ZipFile(io.BytesIO(self.after))

    def test_finds_people_and_times(self):
        r = self.report
        self.assertEqual(value(r, "Author"), "Dana Sato")
        self.assertEqual(value(r, "Company"), "Acme Holdings LLP")
        self.assertEqual(value(r, "Comment / tracked-change authors"), "Jane Boss, Әлия")
        self.assertEqual(value(r, "Editing time (minutes)"), "487")
        self.assertIn("GPS position (in image1.jpeg)", names(r))

    def test_clean_removes_it(self):
        self.assertEqual(names(scrub.inspect(self.after)), set())
        blob = b"".join(self.zip.read(n) for n in self.zip.namelist())
        for leak in ("Dana", "Jane Boss", "Әлия", "Acme", "Northwind", "2026-11-29", "R5CW31ABCDE"):
            self.assertNotIn(leak.encode(), blob, leak)

    def test_document_content_survives(self):
        self.assertEqual(sorted(self.zip.namelist()), sorted(zipfile.ZipFile(io.BytesIO(self.before)).namelist()))
        self.assertIn(b"Budget is fine.", self.zip.read("word/document.xml"))
        self.assertIn(b'w:name="intro"', self.zip.read("word/document.xml"))  # w:name isn't an author
        self.assertIsNone(self.zip.testzip())
        self.assertEqual({i.date_time for i in self.zip.infolist()}, {(1980, 1, 1, 0, 0, 0)})


@unittest.skipUnless(HAVE_PYPDF, "pypdf not installed")
class Pdf(unittest.TestCase):
    def test_pdf(self):
        before = fixtures.pdf()
        r = scrub.inspect(before)
        self.assertEqual(value(r, "Author"), "Dana Sato")
        after, _ = scrub.clean(before)
        self.assertEqual(names(scrub.inspect(after)), set())
        self.assertNotIn(b"Dana", after)


class Cli(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "photo.jpg").write_bytes(fixtures.jpeg())
        (self.dir / "sub").mkdir()
        (self.dir / "sub" / "doc.docx").write_bytes(fixtures.docx())
        (self.dir / "notes.txt").write_text("hi")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([str(a) for a in argv])
        return code, out.getvalue() + err.getvalue()

    def test_show(self):
        code, text = self.run_cli("show", self.dir / "photo.jpg")
        self.assertEqual(code, 0)
        self.assertIn("GPS position: 43.238900, 76.887033", text)

    def test_clean_writes_copy(self):
        code, text = self.run_cli("clean", self.dir / "photo.jpg")
        self.assertEqual(code, 0)
        self.assertIn("removed 13 item(s)", text)
        self.assertEqual(names(scrub.inspect((self.dir / "photo.clean.jpg").read_bytes())), set())
        self.assertIn("GPS position", names(scrub.inspect((self.dir / "photo.jpg").read_bytes())))

    def test_recursive_and_in_place(self):
        code, text = self.run_cli("clean", "-r", "--in-place", self.dir)
        self.assertEqual(code, 0)
        self.assertEqual(names(scrub.inspect((self.dir / "sub" / "doc.docx").read_bytes())), set())
        self.assertNotIn("notes.txt", text)

    def test_unsupported_file_fails(self):
        code, text = self.run_cli("clean", self.dir / "notes.txt")
        self.assertEqual(code, 2)
        self.assertIn("unsupported", text)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class JavaScriptParity(unittest.TestCase):
    """docs/scrub.js must find the same things and write the same bytes."""

    SCRIPT = """
import * as s from %s;
import fs from "fs";
const d = new Uint8Array(fs.readFileSync(process.argv[2]));
const [out, r] = await s.clean(d);
fs.writeFileSync(process.argv[2] + ".out", out);
process.stdout.write(JSON.stringify(r.found));
"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.js = self.dir / "run.mjs"
        self.js.write_text(self.SCRIPT % json.dumps((ROOT / "docs" / "scrub.js").as_uri()))

    def js_clean(self, data, name):
        path = self.dir / name
        path.write_bytes(data)
        r = subprocess.run(["node", self.js, path], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return Path(str(path) + ".out").read_bytes(), json.loads(r.stdout)

    def test_images_identical(self):
        for kind in ("jpeg", "png", "webp"):
            data = getattr(fixtures, kind)()
            js_out, js_found = self.js_clean(data, kind)
            py_out, py_report = scrub.clean(data)
            self.assertEqual(js_found, py_report["found"], kind)
            self.assertEqual(js_out, py_out, kind)

    def test_office_same_contents(self):
        data = fixtures.docx()
        js_out, js_found = self.js_clean(data, "doc.docx")
        py_out, py_report = scrub.clean(data)
        self.assertEqual(js_found, py_report["found"])
        a, b = zipfile.ZipFile(io.BytesIO(py_out)), zipfile.ZipFile(io.BytesIO(js_out))
        self.assertIsNone(b.testzip())
        self.assertEqual(a.namelist(), b.namelist())
        for n in a.namelist():
            self.assertEqual(a.read(n), b.read(n), n)


if __name__ == "__main__":
    unittest.main()
