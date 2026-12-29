"""A small invented card set and original geometric card art."""
import io
import sys
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests import hmc

CARDS = (
    ("Lantern Moth", "#162745", "#f7bf64", 420),
    ("Cloud Hopper", "#254944", "#a9e3ca", 260),
    ("Pebble Owl", "#493256", "#f4a8c7", 180),
)


class Household:
    version = "fixture"
    people = []
    household = [{"handle": "robin", "display": "Robin Vale", "sign_in": False}]

    def start(self):
        pass

    stop = start


class Cards:
    def sets(self, lang):
        return [{"id": "pocket-skies", "name": "Pocket Skies", "official": 3, "total": 3}]

    def cards(self, lang):
        return [{"id": f"pocket-skies-{n}", "set_id": "pocket-skies", "local": str(n), "name": row[0],
                 "image": f"https://cards.example/{n}"} for n, row in enumerate(CARDS, 1)]

    def picture(self, image, large=False):
        n = int(image.rsplit("/", 1)[1])
        _, bg, fg, _ = CARDS[n - 1]
        art = Image.new("RGB", (240, 336), bg)
        draw = ImageDraw.Draw(art)
        draw.rounded_rectangle((14, 14, 225, 321), 18, outline=fg, width=5)
        for x, y in ((50, 67), (188, 82), (176, 227), (72, 254), (70, 120), (150, 43)):
            draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=fg)
        if n == 1:
            draw.ellipse((52, 124, 132, 203), fill=fg)
            draw.ellipse((108, 124, 188, 203), fill=fg)
            draw.ellipse((105, 139, 135, 223), fill=bg, outline=fg, width=4)
        elif n == 2:
            draw.polygon(((57, 178), (115, 107), (183, 162), (144, 210), (87, 206)), fill=fg)
            draw.ellipse((117, 137, 130, 150), fill=bg)
        else:
            draw.rounded_rectangle((65, 122, 175, 221), 37, fill=fg)
            draw.ellipse((83, 142, 113, 174), fill=bg)
            draw.ellipse((127, 142, 157, 174), fill=bg)
            draw.polygon(((110, 179), (130, 179), (120, 194)), fill=bg)
        draw.line((65, 284, 175, 284), fill=fg, width=4)
        out = io.BytesIO()
        art.save(out, "WEBP")
        return out.getvalue()


@contextmanager
def scenario(scratch):
    hmc.install_env()
    from hmcards import catalogue, collection, people
    from hmcards.main import create_app

    src = Cards()
    app = create_app(scratch, base_path="", src=src, worker=False, state=Household())
    conn = app.state.conn
    catalogue.refresh(conn, src, "en", digital=set())
    people.follow(conn, Household.people, Household.household)
    child = collection.children(conn)[0]["id"]
    for n, (_, _, _, cents) in reversed(list(enumerate(CARDS, 1))):
        row = catalogue.of(conn, f"pocket-skies-{n}")["en"]["row"]
        collection.add(conn, child, row, "en", "normal", 1, {"cents": cents, "at": "2026-12-01", "notes": []})

    def check(page):
        for name, *_ in CARDS:
            page.get_by_text(name, exact=True).wait_for(state="visible")
        assert page.locator(".tiles img").count() == len(CARDS)
        for picture in page.locator(".tiles img").all():
            assert picture.evaluate("img => img.decode().then(() => img.naturalWidth > 0)")

    with TestClient(app, base_url="http://readme.test", cookies={"hm_access": hmc.token()}) as client:
        yield client, "/", (860, 520), check
