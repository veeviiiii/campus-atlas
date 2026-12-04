"""The pictures on the link-preview card (src/app/og.png/route.tsx): the home page's planet, and its Christmas
tree for the winter look, taken from the built site so the card shows what the page shows.

Run it by hand after the hero's planet or tree changes (the build does not run it), in web/:
    npm run build
    python scripts/og-art.py
It needs Python with playwright and pillow (pip install playwright pillow) and Google Chrome.

It serves web/out, opens the home page on a day outside and a day inside the winter window (20 November to
6 January) with motion reduced, so the drawing stands still, hides the faint ATLAS letters and the falling
snow, and takes the hero's picture against the site's own background. Then it fades the edges into that
background, so the picture sits on the card with no seam, and writes art-normal.jpg and art-winter.jpg next
to the card at the size the card draws them."""
import datetime as dt
import functools
import http.server
import io
import threading
from pathlib import Path

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parent.parent
SITE = WEB / "out"
CARD = WEB / "src" / "app" / "og.png"
BACKGROUND = (9, 9, 11)  # --background in globals.css, the card's background too
# The size the card draws each picture (ART in route.tsx): one pixel per pixel of the 1200 x 630 card.
SIZES = {"normal": 410, "winter": 460}
DAYS = {"normal": dt.datetime(2026, 3, 15, 10, 0), "winter": dt.datetime(2026, 12, 4, 10, 0)}
EDGE = 0.08  # the share of each side faded into the background
HIDE = ".hero::before, .hero::after { content: none !important; display: none !important; } .snow { display: none !important; }"


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def ramp(size: int, band: int) -> list[int]:
    """0 at the edge to 255 a band in, eased (smoothstep), for one side-to-side line of pixels."""
    out = []
    for i in range(size):
        t = min(1.0, min(i, size - 1 - i) / band)
        out.append(round(255 * t * t * (3 - 2 * t)))
    return out


def faded(shot: bytes, size: int) -> Image.Image:
    art = Image.open(io.BytesIO(shot)).convert("RGB").resize((size, size), Image.LANCZOS)
    line = ramp(size, round(size * EDGE))
    across = Image.new("L", (size, 1))
    across.putdata(line)
    down = Image.new("L", (1, size))
    down.putdata(line)
    # Nearest to any edge wins: the darker of the two ramps, each stretched over the whole square.
    mask = ImageChops.darker(across.resize((size, size)), down.resize((size, size)))
    return Image.composite(art, Image.new("RGB", (size, size), BACKGROUND), mask)


def main() -> None:
    if not (SITE / "index.html").exists():
        raise SystemExit("No built site in web/out: run npm run build first.")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            for season, day in DAYS.items():
                page = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, reduced_motion="reduce").new_page()
                page.clock.install(time=day)  # the winter look goes by the visitor's date
                page.goto(home, wait_until="load")
                page.add_style_tag(content=HIDE)
                page.wait_for_timeout(2500)  # the canvas draws once the page has settled
                shot = page.locator("header.hero canvas").first.locator("xpath=..").screenshot()
                out = CARD / f"art-{season}.jpg"
                # 4:4:4 keeps the tree's lights and the planet's squares sharp.
                faded(shot, SIZES[season]).save(out, quality=88, subsampling=0, optimize=True)
                print(f"{out.relative_to(WEB)}: {out.stat().st_size // 1024} KB")
                page.context.close()
            browser.close()
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
