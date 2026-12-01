"""scrub CLI: show and remove hidden metadata.

  python -m scrub show photo.jpg report.docx
  python -m scrub clean photo.jpg                # writes photo.clean.jpg
  python -m scrub clean -r ~/Pictures/to-share   # every supported file in a folder
  python -m scrub clean --in-place photo.jpg
"""
import argparse
import sys
from pathlib import Path

from . import __version__, clean, inspect, images

EXTS = {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".docx", ".xlsx", ".pptx"}
ORDER = ["Location", "Author", "Device", "Time", "Software", "Other"]


def expand(paths, recursive):
    for p in map(Path, paths):
        if p.is_dir():
            if not recursive:
                print(f"scrub: {p} is a folder (use -r)", file=sys.stderr)
                continue
            yield from sorted(f for f in p.rglob("*") if f.suffix.lower() in EXTS and ".clean." not in f.name)
        else:
            yield p


def print_report(path, report):
    found = [f for f in report["found"] if f["block"] != images.KEEP]
    print(f"{path}  ({report['label']})")
    if not found:
        print("  no metadata found")
        return
    for group in ORDER:
        rows = [f for f in found if f["group"] == group]
        for f in rows:
            print(f"  {group:<9} {f['name']}: {f['value']}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scrub", description="Find and remove hidden metadata from photos and documents.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show", help="list the metadata in files")
    s.add_argument("files", nargs="+")
    s.add_argument("-r", "--recursive", action="store_true")
    c = sub.add_parser("clean", help="write copies without metadata")
    c.add_argument("files", nargs="+")
    c.add_argument("-r", "--recursive", action="store_true")
    c.add_argument("-o", "--output", help="output file (one input) or folder")
    c.add_argument("--in-place", action="store_true", help="overwrite the originals")
    args = ap.parse_args(argv)

    files = list(expand(args.files, args.recursive))
    failed = 0
    for i, path in enumerate(files):
        try:
            data = path.read_bytes()
            if args.cmd == "show":
                if i:
                    print()
                print_report(path, inspect(data))
                continue
            out, report = clean(data)
            if args.in_place:
                dest = path
            elif args.output and len(files) == 1 and not Path(args.output).is_dir():
                dest = Path(args.output)
            elif args.output:
                dest = Path(args.output) / path.name
            else:
                dest = path.with_name(f"{path.stem}.clean{path.suffix}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(out)
            removed = [f for f in report["found"] if f["block"] != images.KEEP]
            note = f"removed {len(removed)} item(s)" if removed else "nothing to remove"
            print(f"{path} -> {dest}  ({note}, {len(data):,} -> {len(out):,} bytes)")
        except (ValueError, OSError) as e:
            print(f"scrub: {path}: {e}", file=sys.stderr)
            failed += 1
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
