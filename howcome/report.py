"""Writes a trace into one HTML file that needs nothing else."""

import base64
import gzip
import html
import json
from pathlib import Path

VIEWER = Path(__file__).parent / "viewer"

FONTS = [
    ("Plex Mono", 400, "ibm-plex-mono-latin-400-normal"),
    ("Plex Mono", 600, "ibm-plex-mono-latin-600-normal"),
    ("Plex Sans", 400, "ibm-plex-sans-latin-400-normal"),
    ("Plex Sans", 600, "ibm-plex-sans-latin-600-normal"),
]


def fonts():
    out = []
    for name, weight, file in FONTS:
        data = base64.b64encode((VIEWER / "fonts" / f"{file}.woff2").read_bytes()).decode()
        out.append(
            f'@font-face{{font-family:"{name}";font-weight:{weight};font-display:swap;'
            f"src:url(data:font/woff2;base64,{data}) format('woff2')}}"
        )
    return "\n".join(out)


def script():
    """The viewer as one script, without the lines that are only there for Node."""
    model = (VIEWER / "model.js").read_text("utf-8")
    model = model[: model.index("if (typeof module")]
    return model + (VIEWER / "view.js").read_text("utf-8")


def dumps(trace):
    # Lone surrogates can be in a program's strings but not in a file.
    return json.dumps(trace, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
{css}
</style>
</head>
<body>
<header class="top"><b><a href="https://github.com/rayhandestian/howcome">howcome</a></b><span>{what}</span></header>
<main id="hc"></main>
<script id="trace" type="application/octet-stream">{data}</script>
<script>
{js}
(async () => {{
  const bytes = Uint8Array.from(atob(document.getElementById("trace").textContent), (c) => c.charCodeAt(0));
  const text = await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).text();
  window.howcome = mount(document.getElementById("hc"), JSON.parse(text));
  const ask = {ask};
  if (ask) window.howcome.find(ask);
}})();
</script>
</body>
</html>
"""


def page(trace, ask=None):
    data = base64.b64encode(gzip.compress(dumps(trace), 6)).decode()
    css = "\n".join([fonts(), (VIEWER / "page.css").read_text("utf-8"), (VIEWER / "style.css").read_text("utf-8")])
    return PAGE.format(
        title=html.escape(f"{trace['title']}, howcome"),
        what=html.escape(trace["title"]),
        css=css,
        js=script().replace("</script", "<\\/script"),
        data=data,
        ask=json.dumps(ask).replace("</", "<\\/"),
    )
