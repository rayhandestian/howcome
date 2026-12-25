"""Films the page for the README: docs/img/howcome.gif, and takes docs/img/life.png and card.png.

    python tools/film.py          needs Playwright, Pillow, Chrome and ffmpeg

The page's animations are stepped by hand, so the film is the same however slow the machine is.
"""

import functools
import http.server
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

DOCS = Path(__file__).resolve().parent.parent / "docs"
FPS = 20
W, H = 1240, 700

CURSOR = """
const c = document.createElement("div");
c.id = "cursor";
c.innerHTML = '<svg width="26" height="32" viewBox="0 0 26 32"><path d="M3 2 L3 25 L9 20 L13 29.5 L17.5 27.5 L13.5 18.5 L21.5 18.5 Z" fill="#fff" stroke="#17282d" stroke-width="1.8" stroke-linejoin="round"/></svg>';
c.style.cssText = "position:fixed;left:0;top:0;z-index:99;pointer-events:none";
document.body.append(c);
window.cursorTo = (x, y, down) => { c.style.transform = `translate(${x - 3}px, ${y - 2}px) scale(${down ? 0.85 : 1})`; };
"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def ease(t):
    return t * t * (3 - 2 * t)


class Film:
    def __init__(self, page, folder):
        self.page, self.folder, self.n = page, folder, 0
        self.at = (W * 0.62, H * 0.86)

    def shot(self, hold=1):
        path = self.folder / f"{self.n:04d}.png"
        self.page.screenshot(path=str(path))
        self.n += 1
        for _ in range(hold - 1):
            shutil.copy(path, self.folder / f"{self.n:04d}.png")
            self.n += 1

    def hold(self, seconds):
        self.shot(max(1, round(seconds * FPS)))

    def move(self, x, y, seconds):
        x0, y0 = self.at
        k = max(2, round(seconds * FPS))
        for i in range(1, k + 1):
            t = ease(i / k)
            px, py = x0 + (x - x0) * t, y0 + (y - y0) * t + math.sin(t * math.pi) * -14
            self.page.evaluate("([x, y]) => cursorTo(x, y)", [px, py])
            self.page.mouse.move(px, py)
            self.page.wait_for_timeout(25)
            self.shot()
        self.at = (x, y)

    def click(self):
        self.page.evaluate("([x, y]) => cursorTo(x, y, true)", list(self.at))
        self.shot(2)
        self.page.mouse.click(*self.at)
        self.page.evaluate("([x, y]) => cursorTo(x, y)", list(self.at))
        self.page.wait_for_timeout(60)
        # Stop the page's own clock and turn it by hand.
        for i in range(60):
            left = self.page.evaluate(
                """(t) => { let left = 0; for (const a of document.getAnimations()) { a.pause(); const end = a.effect.getComputedTiming().endTime;
                   a.currentTime = Math.min(t, end); left = Math.max(left, end - t); } return left; }""",
                i * 1000 / FPS,
            )
            self.shot()
            if left <= 0:
                break
        self.page.evaluate("() => { for (const a of document.getAnimations()) a.finish(); }")

    def scroll(self, selector, to, seconds):
        start, end = self.page.evaluate(
            "([s, to]) => { const e = document.querySelector(s); return [e.scrollTop, to < 0 ? e.scrollHeight - e.clientHeight : to]; }",
            [selector, to],
        )
        k = round(seconds * FPS)
        for i in range(1, k + 1):
            self.page.evaluate(
                "([s, y]) => { document.querySelector(s).scrollTo({ top: y, behavior: 'instant' }); }",
                [selector, start + (end - start) * ease(i / k)],
            )
            self.page.wait_for_timeout(35)
            self.shot()


def place(page, text):
    """The middle of some text in the printout."""
    return page.evaluate(
        """(text) => {
          const w = document.createTreeWalker(document.querySelector(".paper"), NodeFilter.SHOW_TEXT);
          let hit = null;
          while (w.nextNode()) { const i = w.currentNode.data.lastIndexOf(text); if (i >= 0) hit = [w.currentNode, i]; }
          const r = document.createRange();
          r.setStart(hit[0], hit[1]); r.setEnd(hit[0], hit[1] + text.length);
          const b = r.getBoundingClientRect();
          return [b.x + b.width / 2, b.y + b.height * 0.55];
        }""",
        text,
    )


def main():
    only_pictures = "--pictures" in sys.argv
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(DOCS)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/"
    (DOCS / "img").mkdir(exist_ok=True)
    with sync_playwright() as p, tempfile.TemporaryDirectory() as d:
        b = p.chromium.launch(executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"))
        page = b.new_page(viewport={"width": 1200, "height": 630})
        page.goto(url + "#bill")
        page.wait_for_selector(".step")
        page.wait_for_timeout(2500)
        page.evaluate("for (const s of ['nav', '#story', '#copy', '.gh']) document.querySelector(s).style.display = 'none'; document.querySelector('header').style.paddingBottom = '14px'")
        page.wait_for_timeout(300)
        page.screenshot(path=str(DOCS / "img" / "card.png"))
        page.close()

        page = b.new_page(viewport={"width": 1240, "height": 1190}, device_scale_factor=1.5)
        page.goto(url + "#life")
        page.wait_for_function("document.querySelector('.paper')?.textContent.includes('generation 6')")
        page.wait_for_selector(".step")
        page.wait_for_timeout(2500)
        # The three generations side by side.
        page.add_style_tag(content=""".wires { display: none } .hc .grid { display: block !important } .out .scroll { width: 940px; overflow: hidden !important }
            .hc .paper { height: 362px; min-height: 0; min-width: 0; columns: 3; column-fill: auto; padding-bottom: 0; box-sizing: border-box } .hc .paper .l:nth-child(16n) { break-after: column }""")
        page.evaluate("document.querySelector('.out .scroll').scrollTop = 0")
        page.wait_for_timeout(400)
        page.locator(".out .scroll").screenshot(path=str(DOCS / "img" / "life.png"))
        page.close()

        with Image.open(DOCS / "img" / "life.png") as im:
            im.convert("RGB").quantize(64).save(DOCS / "img" / "life.png")
        if only_pictures:
            return
        page = b.new_page(viewport={"width": W, "height": H})
        page.goto(url + "#bill")
        page.wait_for_selector(".step")
        page.evaluate("view.clear()")
        # Only the tool itself is filmed.
        page.add_style_tag(content="header, nav, #story, article { display: none !important } main { padding-top: 14px }")
        page.evaluate(CURSOR)
        page.wait_for_timeout(400)
        f = Film(page, Path(d))
        page.evaluate("([x, y]) => cursorTo(x, y)", list(f.at))
        f.hold(0.9)
        f.move(*place(page, "42.20"), 1.0)
        f.hold(0.35)
        f.click()
        f.hold(1.5)
        f.move(W * 0.56, H * 0.62, 0.6)
        f.scroll(".trail .scroll", -1, 3.4)
        f.hold(2.6)
        b.close()
        out = DOCS / "img" / "howcome.gif"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", f"{d}/%04d.png", "-filter_complex",
             "[0]split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle", str(out)],
            check=True,
        )  # fmt: skip
        print(f.n, "frames,", out.stat().st_size // 1024, "kB")
        if len(sys.argv) > 1:
            shutil.copytree(d, sys.argv[1], dirs_exist_ok=True)
    srv.shutdown()


if __name__ == "__main__":
    main()
