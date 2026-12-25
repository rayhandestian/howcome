"""Builds the generated parts of docs/: the viewer, the package for the playground, and the example traces."""

import gzip
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
sys.path.insert(0, str(ROOT))

from howcome.report import FONTS, VIEWER, dumps, script  # noqa: E402

EXAMPLES = {
    "bill": ["bill.py"],
    "test": ["-m", "pytest", "-p", "no:cacheprovider", "--no-header", "test_cart.py"],
    "crash": ["standings.py"],
    "life": ["life.py"],
    "sphere": ["sphere.py"],
    "log": ["summary.py"],
    "interpreter": ["bf.py"],
}


def squeeze(data):
    # A fixed time stamp keeps the files the same from one build to the next.
    b = io.BytesIO()
    with gzip.GzipFile(fileobj=b, mode="wb", compresslevel=9, mtime=0) as f:
        f.write(data)
    return b.getvalue()


def main():
    (DOCS / "examples").mkdir(exist_ok=True)
    (DOCS / "fonts").mkdir(exist_ok=True)
    faces = []
    for name, weight, file in FONTS:
        (DOCS / "fonts" / f"{file}.woff2").write_bytes((VIEWER / "fonts" / f"{file}.woff2").read_bytes())
        faces.append(
            f'@font-face{{font-family:"{name}";font-weight:{weight};font-display:swap;'
            f'src:url("fonts/{file}.woff2") format("woff2")}}'
        )
    (DOCS / "fonts" / "OFL.txt").write_bytes((VIEWER / "fonts" / "OFL.txt").read_bytes())
    head = "/* Built by tools/build_site.py from howcome/viewer. */\n"
    (DOCS / "viewer.css").write_text(head + "\n".join(faces) + "\n" + (VIEWER / "style.css").read_text())
    (DOCS / "viewer.js").write_text(head + script())

    with zipfile.ZipFile(DOCS / "howcome.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((ROOT / "howcome").glob("*.py")):
            i = zipfile.ZipInfo(f"howcome/{f.name}", (2026, 1, 1, 0, 0, 0))
            i.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(i, f.read_bytes())

    for name, command in EXAMPLES.items():
        folder = ROOT / "examples" / name
        out = subprocess.run(
            [sys.executable, "-m", "howcome", "-q", "--json", "/dev/stdout", *command],
            cwd=folder, capture_output=True, env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"},
        )  # fmt: skip
        trace = json.loads(out.stdout)
        if command[0] != "-m":
            trace["playground"] = {
                "program": command[0],
                "files": {p.name: p.read_text() for p in sorted(folder.iterdir()) if p.is_file()},
            }
        data = squeeze(dumps(trace))
        (DOCS / "examples" / f"{name}.json.gz").write_bytes(data)
        print(f"{name:12} {len(trace['events']['n']):>8,} events {len(data):>10,} bytes")


if __name__ == "__main__":
    main()
