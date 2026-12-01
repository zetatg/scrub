import { clean, writeZip, KEEP } from "./scrub.js";

const $ = (id) => document.getElementById(id);
const ORDER = ["Location", "Author", "Device", "Time", "Software", "Other"];
const results = []; // { name, out, count }

function cleanName(name) {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? `${name.slice(0, dot)}.clean${name.slice(dot)}` : `${name}.clean`;
}

function download(bytes, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([bytes]));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

function cell(row, text, cls) {
  const td = row.insertCell();
  if (cls) {
    const pill = document.createElement("span");
    pill.className = "pill " + cls;
    pill.textContent = text;
    td.append(pill);
  } else td.textContent = text;
  return td;
}

async function handle(file) {
  const card = $("card").content.firstElementChild.cloneNode(true);
  card.querySelector(".name").textContent = file.name;
  card.querySelector(".sub").textContent = "Reading…";
  $("list").append(card);
  const btn = card.querySelector(".dl");
  btn.disabled = true;

  if (/^image\/(jpeg|png|webp)$/.test(file.type)) {
    const img = card.querySelector(".thumb");
    img.src = URL.createObjectURL(file);
    img.hidden = false;
  }

  try {
    const data = new Uint8Array(await file.arrayBuffer());
    const [out, report] = await clean(data);
    const found = report.found.filter((f) => f.block !== KEEP);
    found.sort((a, b) => ORDER.indexOf(a.group) - ORDER.indexOf(b.group));
    const high = found.some((f) => f.group === "Location" || f.group === "Author");
    const sub = card.querySelector(".sub");
    sub.textContent = `${report.label} · `;
    const risk = document.createElement("span");
    risk.className = "risk " + (!found.length ? "none" : high ? "high" : "mid");
    risk.textContent = found.length ? `${found.length} item${found.length > 1 ? "s" : ""} found` : "nothing found";
    sub.append(risk);
    if (high) sub.append(found.some((f) => f.group === "Location") ? " · includes location" : " · includes names");

    const table = card.querySelector(".found");
    for (const f of found) {
      const row = table.insertRow();
      cell(row, f.group, f.group);
      cell(row, f.name);
      const td = cell(row, f.value);
      const m = f.name.startsWith("GPS position") && f.value.match(/^(-?[\d.]+), (-?[\d.]+)$/);
      if (m) {
        td.append(" ");
        const a = document.createElement("a");
        a.href = `https://www.openstreetmap.org/?mlat=${m[1]}&mlon=${m[2]}#map=16/${m[1]}/${m[2]}`;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = "map";
        td.append(a);
      }
    }
    const entry = { name: cleanName(file.name), out, count: found.length };
    results.push(entry);
    btn.disabled = false;
    btn.textContent = found.length ? "Download clean" : "Download copy";
    btn.addEventListener("click", () => download(out, entry.name));
  } catch (err) {
    card.querySelector(".sub").textContent = "Couldn't process this file";
    const p = document.createElement("p");
    p.className = "err";
    p.textContent = err.message;
    card.append(p);
    btn.hidden = true;
  }
  updateBar();
}

function updateBar() {
  const total = results.reduce((n, r) => n + r.count, 0);
  $("bar").hidden = results.length < 2;
  $("summary").textContent = `${results.length} files, ${total} metadata items`;
}

async function handleAll(files) {
  for (const f of files) await handle(f);
}

$("files").addEventListener("change", (e) => { handleAll([...e.target.files]); e.target.value = ""; });
const drop = $("drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); handleAll([...e.dataTransfer.files]); });

$("all").addEventListener("click", async () => {
  const used = new Set();
  const files = results.map((r) => {
    let name = r.name, k = 2;
    while (used.has(name)) name = r.name.replace(/(\.[^.]+)?$/, `-${k++}$1`);
    used.add(name);
    return { name, method: 0, data: r.out };
  });
  download(await writeZip(files), "scrubbed.zip");
});
