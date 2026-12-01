// scrub.js — the same rules as the Python package (scrub/), for the browser.
// Images come out byte-for-byte identical to the CLI's output; tests/test_scrub.py checks that.

const enc = new TextEncoder();
const utf8 = new TextDecoder("utf-8");
// A true ISO-8859-1 decode (one char per byte). TextDecoder("latin1") is really windows-1252,
// which remaps 0x80-0x9F and would corrupt UTF-8 text that passes through the regexes below.
const latin1 = {
  decode(b) {
    let s = "";
    for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode.apply(null, b.subarray(i, i + 8192));
    return s;
  },
};
export const KEEP = "kept";

const tag = (group, name, value, block) => ({ group, name, value, block });
const startsWith = (d, s, at = 0) => [...(typeof s === "string" ? enc.encode(s) : s)].every((b, i) => d[at + i] === b);
const indexOf = (d, s, from = 0, to = d.length) => {
  const n = enc.encode(s);
  outer: for (let i = from; i <= Math.min(to, d.length) - n.length; i++) {
    for (let j = 0; j < n.length; j++) if (d[i + j] !== n[j]) continue outer;
    return i;
  }
  return -1;
};
function concat(parts) {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return out;
}
const fmt = (n) => n.toLocaleString("en-US");

// ---------------------------------------------------------------- CRC32 and (de)compression

const CRC = new Uint32Array(256).map((_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
export function crc32(d) {
  let c = 0xffffffff;
  for (const b of d) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
async function pipe(data, stream) {
  const out = new Response(new Blob([data]).stream().pipeThrough(stream));
  return new Uint8Array(await out.arrayBuffer());
}
const inflateRaw = (d) => pipe(d, new DecompressionStream("deflate-raw"));
const deflateRaw = (d) => pipe(d, new CompressionStream("deflate-raw"));
const inflateZlib = (d) => pipe(d, new DecompressionStream("deflate"));

// ---------------------------------------------------------------- EXIF

const TYPE_SIZE = { 1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8 };
const IFD0 = {
  0x010f: ["Device", "Camera make"], 0x0110: ["Device", "Camera model"], 0x0131: ["Software", "Software"],
  0x0132: ["Time", "Modified"], 0x013b: ["Author", "Artist"], 0x8298: ["Author", "Copyright"],
  0x010e: ["Other", "Description"], 0x9c9d: ["Author", "Author (Windows)"],
};
const EXIF_IFD = {
  0x9003: ["Time", "Taken"], 0x9004: ["Time", "Digitized"], 0x9010: ["Time", "Time zone"], 0x9011: ["Time", "Time zone"],
  0xa430: ["Author", "Camera owner"], 0xa431: ["Device", "Camera serial number"], 0xa433: ["Device", "Lens make"],
  0xa434: ["Device", "Lens model"], 0xa435: ["Device", "Lens serial number"], 0xa420: ["Device", "Unique image ID"],
  0x927c: ["Device", "Maker notes"],
};

function readIfd(t, off, le) {
  const v = new DataView(t.buffer, t.byteOffset, t.byteLength);
  if (off < 8 || off + 2 > t.length) return [{}, 0];
  const n = v.getUint16(off, le);
  const out = {};
  for (let i = 0; i < n; i++) {
    const p = off + 2 + 12 * i;
    if (p + 12 > t.length) break;
    const tg = v.getUint16(p, le), typ = v.getUint16(p + 2, le), count = v.getUint32(p + 4, le);
    const size = (TYPE_SIZE[typ] || 0) * count;
    if (!size) continue;
    const vo = size <= 4 ? p + 8 : v.getUint32(p + 8, le);
    if (vo + size > t.length) continue;
    let val;
    if (typ === 2) {
      const raw = t.subarray(vo, vo + size);
      const z = raw.indexOf(0);
      val = utf8.decode(z >= 0 ? raw.subarray(0, z) : raw).trim();
    } else if (typ === 3) val = Array.from({ length: count }, (_, k) => v.getUint16(vo + 2 * k, le));
    else if (typ === 4) val = Array.from({ length: count }, (_, k) => v.getUint32(vo + 4 * k, le));
    else if (typ === 9) val = Array.from({ length: count }, (_, k) => v.getInt32(vo + 4 * k, le));
    else if (typ === 5 || typ === 10) {
      const get = typ === 5 ? (o) => v.getUint32(o, le) : (o) => v.getInt32(o, le);
      val = Array.from({ length: count }, (_, k) => {
        const a = get(vo + 8 * k), b = get(vo + 8 * k + 4);
        return b ? a / b : 0;
      });
    } else val = t.slice(vo, vo + size);
    out[tg] = val;
  }
  const np = off + 2 + 12 * n;
  return [out, np + 4 <= t.length ? v.getUint32(np, le) : 0];
}

function exifText(tg, v) {
  if (tg === 0x9c9d && v instanceof Uint8Array) return new TextDecoder("utf-16le").decode(v).replace(/\0+$/, "");
  if (tg === 0x927c) return `${fmt(v.length)} bytes of vendor data (can include serial numbers)`;
  if (v instanceof Uint8Array) {
    let e = v.length;
    while (e && v[e - 1] === 0) e--;
    return latin1.decode(v.subarray(0, e)) || `${v.length} bytes`;
  }
  if (Array.isArray(v)) return v.join(", ");
  return String(v);
}
const dms = (v, ref) => Array.isArray(v) && v.length === 3 ? (ref === "S" || ref === "W" ? -1 : 1) * (v[0] + v[1] / 60 + v[2] / 3600) : null;

export function parseExif(t) {
  if (t.length < 8 || !(startsWith(t, "II") || startsWith(t, "MM"))) return [[["Other", "EXIF", "unreadable"]], 1];
  const le = startsWith(t, "II");
  const dv = new DataView(t.buffer, t.byteOffset, t.byteLength);
  const [ifd0, ifd1] = readIfd(t, dv.getUint32(4, le), le);
  const found = [];
  for (const [k, [g, l]] of Object.entries(IFD0)) if (k in ifd0) found.push([g, l, exifText(+k, ifd0[k])]);
  if (0x8769 in ifd0) {
    const [ex] = readIfd(t, ifd0[0x8769][0], le);
    for (const [k, [g, l]] of Object.entries(EXIF_IFD)) if (k in ex) found.push([g, l, exifText(+k, ex[k])]);
  }
  if (0x8825 in ifd0) {
    const [gps] = readIfd(t, ifd0[0x8825][0], le);
    const lat = dms(gps[2], gps[1]), lon = dms(gps[4], gps[3]);
    if (lat !== null && lon !== null) found.push(["Location", "GPS position", `${lat.toFixed(6)}, ${lon.toFixed(6)}`]);
    if (Array.isArray(gps[6])) {
      const below = gps[5] instanceof Uint8Array && gps[5][0] === 1;
      found.push(["Location", "Altitude", `${(below ? -gps[6][0] : gps[6][0]).toFixed(1)} m`]);
    }
    if (typeof gps[0x1d] === "string") found.push(["Location", "GPS date", gps[0x1d]]);
    if (lat === null && Object.keys(gps).length) found.push(["Location", "GPS data", `${Object.keys(gps).length} fields`]);
  }
  if (ifd1) found.push(["Other", "Embedded thumbnail", "a small copy of the original photo (survives crops and edits)"]);
  const o = ifd0[0x0112];
  return [found, Array.isArray(o) && o[0] >= 1 && o[0] <= 8 ? o[0] : 1];
}

export function orientationOnly(o) {
  return new Uint8Array([0x4d, 0x4d, 0, 0x2a, 0, 0, 0, 8, 0, 1, 0x01, 0x12, 0, 3, 0, 0, 0, 1, 0, o, 0, 0, 0, 0, 0, 0]);
}

// ---------------------------------------------------------------- XMP

const XMP_FIELDS = [
  ["Software", "Creator tool", "CreatorTool"], ["Author", "Creator", "dc:creator"], ["Author", "Rights", "dc:rights"],
  ["Time", "Created", "xmp:CreateDate|photoshop:DateCreated"], ["Time", "Modified", "xmp:ModifyDate"],
  ["Device", "Lens", "aux:Lens"], ["Device", "Serial number", "aux:SerialNumber"],
  ["Location", "GPS position", "exif:GPSLatitude"], ["Location", "City", "photoshop:City"],
  ["Location", "Country", "photoshop:Country"], ["Other", "Original file", "xmpMM:OriginalDocumentID|xmpMM:DocumentID"],
];
function xmp(data) {
  const s = utf8.decode(data);
  const out = [];
  for (const [g, l, key] of XMP_FIELDS) {
    const m = s.match(new RegExp(`(?:${key})="([^"]+)"`)) ||
      s.match(new RegExp(`<(?:${key})>\\s*(?:<rdf:(?:Seq|Bag|Alt)>\\s*<rdf:li[^>]*>)?([^<]+)<`));
    if (m) out.push([g, l, m[1].trim()]);
  }
  const n = (s.match(/<rdf:li[^>]*stEvt:action|stEvt:action=/g) || []).length;
  if (n) out.push(["Software", "Edit history", `${n} recorded edits`]);
  if (!out.length) out.push(["Other", "XMP", `${fmt(data.length)} bytes`]);
  return out;
}

// ---------------------------------------------------------------- JPEG

function* jpegSegments(d) {
  if (d[0] !== 0xff || d[1] !== 0xd8) throw new Error("not a JPEG");
  let i = 2;
  while (i < d.length) {
    if (d[i] !== 0xff) throw new Error("broken JPEG: expected a marker");
    while (i < d.length && d[i] === 0xff) i++;
    if (i >= d.length) break;
    const m = d[i], start = i - 1;
    i++;
    if (m === 0xd9) { yield ["eoi", start, i]; return; }
    if ((m >= 0xd0 && m <= 0xd7) || m === 0x01) { yield [m, start, i]; continue; }
    const end = i + ((d[i] << 8) | d[i + 1]);
    if (m !== 0xda) { yield [m, start, end]; i = end; continue; }
    for (let j = end; j < d.length - 1; j++) {
      if (d[j] === 0xff && d[j + 1] === 0xd9) { yield ["scan", start, j + 2]; return; }
    }
    yield ["scan", start, d.length];
    return;
  }
}

function jpegName(m, body) {
  if (m === 0xe1 && startsWith(body, "Exif\0\0")) return "exif";
  if (m === 0xe1 && indexOf(body, "http://ns.adobe.com/xap/1.0/", 0, 40) >= 0) return "xmp";
  if (m === 0xe1 && startsWith(body, "http://ns.adobe.com/xmp/extension/")) return "xmp";
  if (m === 0xe2 && startsWith(body, "ICC_PROFILE\0")) return "icc";
  if (m === 0xe2 && startsWith(body, "MPF\0")) return "mpf";
  if (m === 0xed) return "iptc";
  if (m === 0xfe) return "comment";
  if (m === 0xe0 && startsWith(body, "JFIF\0")) return "jfif";
  if (m === 0xee && startsWith(body, "Adobe")) return "adobe";
  if (m >= 0xe0 && m <= 0xef) return "app" + (m - 0xe0);
  return null;
}
const JPEG_KEEP = new Set(["icc", "jfif", "adobe"]);

export function jpeg(d, clean = false) {
  const found = [], out = [d.subarray(0, 2)];
  let orientation = 1, trailing = 0;
  for (const [m, s, e] of jpegSegments(d)) {
    if (m === "scan" || m === "eoi") { out.push(d.subarray(s, e)); trailing = d.length - e; break; }
    const body = d.subarray(s + 4, e);
    const name = typeof m === "number" ? jpegName(m, body) : null;
    if (name === null || JPEG_KEEP.has(name)) { out.push(d.subarray(s, e)); continue; }
    if (name === "exif") {
      const [items, o] = parseExif(body.subarray(6));
      orientation = o;
      for (const [g, n, v] of items) found.push(tag(g, n, v, "EXIF"));
    } else if (name === "xmp") for (const [g, n, v] of xmp(body)) found.push(tag(g, n, v, "XMP"));
    else if (name === "iptc") found.push(tag("Other", "IPTC / Photoshop", `${fmt(body.length)} bytes (captions, keywords, credits)`, "IPTC"));
    else if (name === "comment") found.push(tag("Other", "Comment", utf8.decode(body).trim().slice(0, 200), "Comment"));
    else if (name === "mpf") found.push(tag("Other", "Multi-picture index", "points at extra images stored after the photo", "MPF"));
    else found.push(tag("Other", "Vendor block " + name.toUpperCase(), `${fmt(body.length)} bytes`, name.toUpperCase()));
  }
  if (trailing) found.push(tag("Other", "Data after the image", `${fmt(trailing)} bytes (motion photo, depth map or another hidden image)`, "Trailer"));
  if (orientation !== 1) found.push(tag("Other", "Orientation", `${orientation} (kept so the photo isn't rotated)`, KEEP));
  if (!clean) return [found, null];
  if (orientation !== 1) {
    const block = concat([enc.encode("Exif\0\0"), orientationOnly(orientation)]);
    out.splice(1, 0, concat([new Uint8Array([0xff, 0xe1, (block.length + 2) >> 8, (block.length + 2) & 0xff]), block]));
  }
  return [found, concat(out)];
}

// ---------------------------------------------------------------- PNG

const PNG_SIG = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const PNG_DROP = new Set(["tEXt", "zTXt", "iTXt", "eXIf", "tIME"]);
const u32be = (d, i) => ((d[i] << 24) | (d[i + 1] << 16) | (d[i + 2] << 8) | d[i + 3]) >>> 0;
const be32 = (n) => new Uint8Array([n >>> 24, (n >>> 16) & 255, (n >>> 8) & 255, n & 255]);

function pngChunk(typ, body) {
  const tb = concat([enc.encode(typ), body]);
  return concat([be32(body.length), tb, be32(crc32(tb))]);
}

async function pngText(typ, body) {
  const z = body.indexOf(0);
  const key = latin1.decode(body.subarray(0, z));
  let rest = body.subarray(z + 1);
  try {
    if (typ === "tEXt") return [key, latin1.decode(rest)];
    if (typ === "zTXt") return [key, latin1.decode(await inflateZlib(rest.subarray(1)))];
    const comp = rest[0];
    rest = rest.subarray(2);
    rest = rest.subarray(rest.indexOf(0) + 1);
    rest = rest.subarray(rest.indexOf(0) + 1);
    return [key, utf8.decode(comp ? await inflateZlib(rest) : rest)];
  } catch {
    return [key, "(unreadable)"];
  }
}

export async function png(d, clean = false) {
  if (!startsWith(d, PNG_SIG)) throw new Error("not a PNG");
  const found = [], out = [PNG_SIG];
  let orientation = 1;
  for (let i = 8; i + 12 <= d.length;) {
    const n = u32be(d, i), typ = latin1.decode(d.subarray(i + 4, i + 8));
    const body = d.subarray(i + 8, i + 8 + n), end = i + 12 + n;
    if (!PNG_DROP.has(typ)) out.push(d.subarray(i, end));
    else if (typ === "eXIf") {
      const [items, o] = parseExif(body);
      orientation = o;
      for (const [g, nm, v] of items) found.push(tag(g, nm, v, "EXIF"));
    } else if (typ === "tIME") {
      const p = (x, w = 2) => String(x).padStart(w, "0");
      found.push(tag("Time", "Last modified", `${p((body[0] << 8) | body[1], 4)}-${p(body[2])}-${p(body[3])} ${p(body[4])}:${p(body[5])}:${p(body[6])} UTC`, "tIME"));
    } else {
      const [key, text] = await pngText(typ, body);
      if (key === "XML:com.adobe.xmp") for (const [g, nm, v] of xmp(enc.encode(text))) found.push(tag(g, nm, v, "XMP"));
      else {
        const g = key === "Software" ? "Software" : key === "Author" || key === "Copyright" ? "Author" : key === "Creation Time" ? "Time" : "Other";
        found.push(tag(g, key, text.trim().slice(0, 200), typ));
      }
    }
    i = end;
    if (typ === "IEND") break;
  }
  if (orientation !== 1) found.push(tag("Other", "Orientation", `${orientation} (kept so the image isn't rotated)`, KEEP));
  if (!clean) return [found, null];
  if (orientation !== 1) out.splice(2, 0, pngChunk("eXIf", orientationOnly(orientation)));
  return [found, concat(out)];
}

// ---------------------------------------------------------------- WebP

export function webp(d, clean = false) {
  if (!startsWith(d, "RIFF") || !startsWith(d, "WEBP", 8)) throw new Error("not a WebP");
  const dv = new DataView(d.buffer, d.byteOffset, d.byteLength);
  const found = [], chunks = [];
  for (let i = 12; i + 8 <= d.length;) {
    const typ = latin1.decode(d.subarray(i, i + 4)), n = dv.getUint32(i + 4, true);
    const body = d.subarray(i + 8, i + 8 + n), end = i + 8 + n + (n & 1);
    chunks.push([typ, d.subarray(i, end)]);
    if (typ === "EXIF") {
      const [items] = parseExif(startsWith(body, "Exif\0\0") ? body.subarray(6) : body);
      for (const [g, nm, v] of items) found.push(tag(g, nm, v, "EXIF"));
    } else if (typ === "XMP ") for (const [g, nm, v] of xmp(body)) found.push(tag(g, nm, v, "XMP"));
    i = end;
  }
  if (!clean) return [found, null];
  const out = [];
  for (let [typ, raw] of chunks) {
    if (typ === "EXIF" || typ === "XMP ") continue;
    if (typ === "VP8X") { raw = raw.slice(); raw[8] &= ~0x0c & 0xff; }
    out.push(raw);
  }
  const body = concat([enc.encode("WEBP"), ...out]);
  const size = new Uint8Array(4);
  new DataView(size.buffer).setUint32(0, body.length, true);
  return [found, concat([enc.encode("RIFF"), size, body])];
}

// ---------------------------------------------------------------- Zip (just enough for Office files)

function readZip(d) {
  const dv = new DataView(d.buffer, d.byteOffset, d.byteLength);
  let eocd = -1;
  for (let i = d.length - 22; i >= Math.max(0, d.length - 65557); i--) {
    if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error("broken zip");
  const count = dv.getUint16(eocd + 10, true);
  let p = dv.getUint32(eocd + 16, true);
  const entries = [];
  for (let k = 0; k < count; k++) {
    if (dv.getUint32(p, true) !== 0x02014b50) throw new Error("broken zip");
    const flags = dv.getUint16(p + 8, true), method = dv.getUint16(p + 10, true);
    const time = dv.getUint16(p + 12, true), date = dv.getUint16(p + 14, true);
    const csize = dv.getUint32(p + 20, true);
    const nl = dv.getUint16(p + 28, true), xl = dv.getUint16(p + 30, true), cl = dv.getUint16(p + 32, true);
    const local = dv.getUint32(p + 42, true);
    const nameBytes = d.subarray(p + 46, p + 46 + nl);
    const name = flags & 0x800 ? utf8.decode(nameBytes) : latin1.decode(nameBytes);
    const start = local + 30 + dv.getUint16(local + 26, true) + dv.getUint16(local + 28, true);
    entries.push({ name, method, time, date, raw: d.subarray(start, start + csize) });
    p += 46 + nl + xl + cl;
  }
  return entries;
}

async function entryData(e) {
  if (e.method === 0) return e.raw;
  if (e.method === 8) return inflateRaw(e.raw);
  throw new Error(`unsupported zip compression (${e.method})`);
}

export async function writeZip(files) {
  const locals = [], central = [];
  let offset = 0;
  for (const { name, method, data } of files) {
    const nameBytes = enc.encode(name);
    const comp = method === 8 ? await deflateRaw(data) : data;
    const crc = crc32(data);
    const flags = /[^\x00-\x7f]/.test(name) ? 0x800 : 0;
    const h = new DataView(new ArrayBuffer(30));
    h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, flags, true);
    h.setUint16(8, method, true); h.setUint16(10, 0, true); h.setUint16(12, 0x21, true);
    h.setUint32(14, crc, true); h.setUint32(18, comp.length, true); h.setUint32(22, data.length, true);
    h.setUint16(26, nameBytes.length, true); h.setUint16(28, 0, true);
    locals.push(new Uint8Array(h.buffer), nameBytes, comp);
    const c = new DataView(new ArrayBuffer(46));
    c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(8, flags, true);
    c.setUint16(10, method, true); c.setUint16(12, 0, true); c.setUint16(14, 0x21, true);
    c.setUint32(16, crc, true); c.setUint32(20, comp.length, true); c.setUint32(24, data.length, true);
    c.setUint16(28, nameBytes.length, true); c.setUint32(42, offset, true);
    central.push(new Uint8Array(c.buffer), nameBytes);
    offset += 30 + nameBytes.length + comp.length;
  }
  const cd = concat(central);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true);
  end.setUint32(12, cd.length, true); end.setUint32(16, offset, true);
  return concat([...locals, cd, new Uint8Array(end.buffer)]);
}

// ---------------------------------------------------------------- Office

const CORE_FIELDS = {
  "dc:creator": ["Author", "Author"], "cp:lastModifiedBy": ["Author", "Last saved by"],
  "dcterms:created": ["Time", "Created"], "dcterms:modified": ["Time", "Last saved"], "cp:lastPrinted": ["Time", "Last printed"],
  "cp:revision": ["Other", "Revision number"], "dc:title": ["Other", "Title"], "dc:subject": ["Other", "Subject"],
  "cp:keywords": ["Other", "Keywords"], "dc:description": ["Other", "Comments"], "cp:category": ["Other", "Category"],
  "cp:contentStatus": ["Other", "Status"],
};
const APP_FIELDS = {
  Application: ["Software", "Application"], AppVersion: ["Software", "App version"], Company: ["Author", "Company"],
  Manager: ["Author", "Manager"], Template: ["Software", "Template"], TotalTime: ["Time", "Editing time (minutes)"],
  HyperlinkBase: ["Other", "Hyperlink base"],
};
const EMPTY_CORE = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n' +
  '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" ' +
  'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" ' +
  'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"/>';
const AUTHOR_RULES = [
  [/^word\/.+\.xml$/, ["w:author", "w15:author", "w:initials", "w15:userId"]],
  [/^ppt\/(commentAuthors|authors)\.xml$/, ["name", "initials", "userId"]],
  [/^xl\/persons\/.+\.xml$/, ["displayName", "userId"]],
];
const XL_COMMENTS = /^xl\/comments\d*\.xml$/;
const MEDIA = /^(word|xl|ppt)\/media\/.+\.(jpe?g|png|webp)$/i;

const attrsFor = (name) => (AUTHOR_RULES.find(([r]) => r.test(name)) || [null, []])[1];
const attrRe = (attrs) => new RegExp(`(?<![\\w:])(${attrs.map((a) => a.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})="([^"]*)"`, "g");

function fields(xml, table, block) {
  const out = [];
  for (const [t, [g, l]] of Object.entries(table)) {
    const m = xml.match(new RegExp(`<${t}(?:\\s[^>]*)?>([^<]+)</${t}>`));
    if (m && m[1].trim()) out.push(tag(g, l, m[1].trim(), block));
  }
  return out;
}

// Python's regexes work on bytes; latin1 strings keep a 1:1 byte mapping so the edits line up exactly.
const asText = (b) => latin1.decode(b);
const asBytes = (s) => Uint8Array.from(s, (c) => c.charCodeAt(0));
const fromLatin = (s) => utf8.decode(asBytes(s));

export async function office(d, clean = false) {
  const found = [], authors = new Set(), outFiles = [];
  let photos = 0, dated = 0, newest = null;
  for (const e of readZip(d)) {
    const data = await entryData(e);
    let out = data;
    const name = e.name;
    if (e.date !== 0x21 || e.time !== 0) {
      const stamp = [(e.date >> 9) + 1980, (e.date >> 5) & 15, e.date & 31, e.time >> 11, (e.time >> 5) & 63];
      if (!newest || stamp.join(",").localeCompare(newest.join(","), undefined, { numeric: true }) > 0) newest = stamp;
    }
    if (name === "docProps/core.xml") {
      found.push(...fields(utf8.decode(data), CORE_FIELDS, "core.xml"));
      out = enc.encode(EMPTY_CORE);
    } else if (name === "docProps/app.xml") {
      found.push(...fields(utf8.decode(data), APP_FIELDS, "app.xml"));
      let s = asText(data);
      for (const t of Object.keys(APP_FIELDS)) s = s.replace(new RegExp(`<${t}(?:\\s[^>]*)?(?:/>|>[\\s\\S]*?</${t}>)`, "g"), "");
      out = asBytes(s);
    } else if (name === "docProps/custom.xml") {
      const s = asText(data);
      const props = [...s.matchAll(/<property\b[^>]*\bname="([^"]*)"/g)].map((m) => fromLatin(m[1]));
      if (props.length) found.push(tag("Other", "Custom properties", props.join(", "), "custom.xml"));
      out = asBytes(s.replace(/(<Properties\b[^>]*?)(?:\/>|>[\s\S]*<\/Properties>)/, "$1/>"));
    } else if (attrsFor(name).length || XL_COMMENTS.test(name)) {
      let s = asText(data);
      if (XL_COMMENTS.test(name)) {
        for (const m of s.matchAll(/<author>([^<]*)<\/author>/g)) authors.add(fromLatin(m[1]));
        s = s.replace(/<author>([^<]*)<\/author>/g, "<author>Author</author>");
      }
      const attrs = attrsFor(name);
      if (attrs.length) {
        for (const m of s.matchAll(attrRe(attrs))) {
          if (m[2] && !/(initials|userId)$/.test(m[1])) authors.add(fromLatin(m[2]));
        }
        s = s.replace(attrRe(attrs), (_, k) => `${k}="${k.endsWith("initials") ? "A" : "Author"}"`);
      }
      if (name.startsWith("word/")) {
        const re = /\s(?:w:date|w16du:dateUtc)="[^"]*"/g;
        dated += (s.match(re) || []).length;
        s = s.replace(re, "");
      }
      out = asBytes(s);
    } else if (MEDIA.test(name)) {
      try {
        const [f, cleaned] = await scan(data, clean, true);
        if (f.some((x) => x.block !== KEEP)) {
          photos++;
          for (const x of f) {
            if (["Location", "Device", "Author"].includes(x.group) && x.block !== KEEP) {
              found.push(tag(x.group, `${x.name} (in ${name.split("/").pop()})`, x.value, "media"));
            }
          }
        }
        if (cleaned) out = cleaned;
      } catch { /* not an image we understand: leave it alone */ }
    }
    outFiles.push({ name, method: e.method, data: out });
  }
  authors.delete("Author");
  if (authors.size) found.push(tag("Author", "Comment / tracked-change authors", [...authors].sort().join(", "), "comments"));
  if (dated) found.push(tag("Time", "Comment / change timestamps", `${dated} dated edit(s) or comment(s)`, "comments"));
  if (photos) found.push(tag("Other", "Photos with metadata", `${photos} embedded image(s)`, "media"));
  if (newest) {
    const p = (x, w = 2) => String(x).padStart(w, "0");
    found.push(tag("Time", "File timestamps in the archive", `${p(newest[0], 4)}-${p(newest[1])}-${p(newest[2])} ${p(newest[3])}:${p(newest[4])}`, "zip"));
  }
  return [found, clean ? await writeZip(outFiles) : null];
}

// ---------------------------------------------------------------- Dispatch

export const LABELS = { jpeg: "JPEG image", png: "PNG image", webp: "WebP image", office: "Office document", pdf: "PDF" };

export function kindOf(d) {
  if (d[0] === 0xff && d[1] === 0xd8 && d[2] === 0xff) return "jpeg";
  if (startsWith(d, PNG_SIG)) return "png";
  if (startsWith(d, "RIFF") && startsWith(d, "WEBP", 8)) return "webp";
  if (startsWith(d, "%PDF-")) return "pdf";
  if (startsWith(d, "PK\x03\x04") && indexOf(d, "[Content_Types].xml") >= 0) return "office";
  throw new Error("Unsupported file type. Supported: JPEG, PNG, WebP, .docx, .xlsx, .pptx.");
}

async function scan(d, clean, imagesOnly = false) {
  const kind = kindOf(d);
  if (kind === "jpeg") return jpeg(d, clean);
  if (kind === "png") return png(d, clean);
  if (kind === "webp") return webp(d, clean);
  if (imagesOnly) throw new Error("not an image");
  if (kind === "office") return office(d, clean);
  throw new Error("PDFs need the command-line version (python -m scrub clean file.pdf).");
}

export async function inspect(d) {
  const kind = kindOf(d);
  const [found] = await scan(d, false);
  return { kind, label: LABELS[kind], found };
}

export async function clean(d) {
  const kind = kindOf(d);
  const [found, out] = await scan(d, true);
  return [out, { kind, label: LABELS[kind], found }];
}
