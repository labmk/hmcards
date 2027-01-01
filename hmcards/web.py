"""The pages. Two sections: Cards (one child's collection; the children are a strip under the header) and Scans (what
was photographed in the last day); below them a card, a scan's matches and result, the scan page, About.
Server-rendered and usable with JavaScript off (hmkit blocks/architecture.md). Three scripts, all enhancement only:
the vendored <hm-bar> and bars.js, and static/app.js.

The chrome is the kit's (hmkit design/maui.md, bars.py). The camera stands in the corner of both sections: a photo is
one press away wherever the person is. All children for an admin, their own for a child (people.py). Every URL is
relative to the base path, built by `url()`.
"""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import catalogue, collection, describe, errors, export, facts, i18n, mount, photo, scans, source, sso, views
from .bars import Bars

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")
HERE = Path(__file__).parent

# THE ICON'S URL CARRIES ITS HASH (hmkit contract §1 `icon`): HMC's tile and the phone cache the
# picture by URL, so a new drawing is a new URL; the plain path keeps working.
ICON = "static/icon.svg?v=" + hashlib.sha256((HERE / "static" / "icon.svg").read_bytes()).hexdigest()[:10]
# hmkit ui/icons.json, vendored byte-identical: this app renders in Python and cannot import icons.js.
KIT_ICONS = json.loads((HERE / "static" / "icons.json").read_text(encoding="utf-8"))["icons"]
# One reader of the file, shared with main.py: the About page and the contract state the same number.
VERSION = (HERE.parent / "VERSION").read_text().strip()
# The source and the licence of stories.json, linked on About.
WIKI = "https://www.pokewiki.de"
WIKI_LICENCE = "https://creativecommons.org/licenses/by-sa/3.0/"
MESSAGES = ("saved", "moved", "deleted", "ended", "moved_some", "deleted_some")
ORDERS = ("newest", "value", "name", "number")
# The camera and the photo of the scan page; the kit's set has neither.
SHOOT = {"camera": '<path d="M9.4 4 7.6 6H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-3.6l-1.8-2zM12 8.5'
                   'a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9zm0 1.6a2.9 2.9 0 1 0 0 5.8 2.9 2.9 0 0 0 0-5.8z"/>',
         "library": '<path d="M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zm0 13.5V19h14v-3.5l-3.8-4.6'
                    '-4 4.9-2.7-3.1zM8.2 6.4a1.9 1.9 0 1 0 0 3.8 1.9 1.9 0 0 0 0-3.8z"/>'}


def icon(name: str) -> str:
    return (f'<svg class="ico" viewBox="0 0 24 24" width="20" height="20" fill="currentColor" '
            f'aria-hidden="true" focusable="false">{KIT_ICONS.get(name) or SHOOT[name]}</svg>')


def _e(s) -> str:
    return html.escape(str(s), quote=True)


class SessionLost(Exception):
    """A form post that arrived with no valid HMC token. It carries the page to answer with."""
    def __init__(self, response: HTMLResponse):
        self.response = response


def headers(app: FastAPI) -> None:
    @app.exception_handler(SessionLost)
    async def _session_lost(request: Request, exc: SessionLost):
        return exc.response

    @app.middleware("http")
    async def _csp(request: Request, call_next):
        resp = await call_next(request)
        if resp.headers.get("content-type", "").startswith("text/html"):
            resp.headers["Content-Security-Policy"] = CSP
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Referrer-Policy"] = "same-origin"
        return resp


def routes(r: APIRouter, own, base: str, person, src, data_dir: Path, eye=None) -> None:
    def url(path: str) -> str:
        return f"{base}/{path.lstrip('/')}"

    def bars(t) -> Bars:
        return Bars(icon, {"home": "HMC", "back": t("nav.back"), "sections": t("nav.sections"),
                           "search": t("search.go"), "close": t("search.close"), "options": t("nav.options")})

    def acct_menu(t) -> str:
        """Exactly Account, About, App settings (admins), Reload, Sign out (hmkit blocks/ui.md, "Behind the
        account button"). Reload is shown by bars.js."""
        b = bars(t)
        return b.menu("account", t("menu.label"), b.link(t("menu.account"), "/_hmc/account") + b.link(t("menu.about"), url("about"))
                      + (b.link(t("menu.app_settings"), f"/_hmc/registry/{mount.NAME}") if getattr(t, "admin", False) else "")
                      + f'<button type="button" role="menuitem" data-reload hidden>{_e(t("menu.reload"))}</button>'
                      f'<form method="post" action="/_hmc/logout" role="none"><button type="submit" role="menuitem">{_e(t("menu.signout"))}</button></form>', cls="acct")

    def quick(t) -> str:
        """The photo picker's form without its button, for a page whose own button opens it."""
        return camera(t).replace('class="b corner"', 'class="b corner" hidden', 1)

    def camera(t) -> str:
        """The corner of both sections (P8). A link to the scan page; app.js opens the photo picker at once instead,
        which offers the camera and the photos already taken, and sends what was chosen."""
        return bars(t).corner("camera", t("scan.new"), url("scan")) + (
            f'<form class="quick" id="quick" method="post" action="{url("scan")}" enctype="multipart/form-data" hidden><input type="hidden" name="place">'
            f'<input name="photo" type="file" accept="{",".join(scans.ACCEPTS)}" tabindex="-1" aria-label="{_e(t("scan.new"))}"></form>'
            f'<p class="busy-note" id="busy" role="status" hidden>{_e(t("scan.reading"))}</p>')

    def page(t, title: str, body: str, status: int = 200, back: str | None = None, msg: str = "", error: str = "",
             section: str = "cards", place: str = "", context: str = "", subjects=(), options: str = "", select: str = "",
             acts: str = "", find: str = "", corner: str = "") -> HTMLResponse:
        """The frame of every page. A section's page carries the app's name and `context` under it. `back`: the path of
        the page above; Back and this page's title then stand there."""
        head = bars(t).header(
            title if back is not None else mount.PRODUCT, context, back=url(back) if back is not None else "",
            sections=() if back is not None else [(t("nav.cards"), url(""), section == "cards", None), (t("nav.scans"), url("scans"), section == "scans", None)],
            subjects=subjects, subjects_label=t("children"), options=options, select=select, acts=acts, find=find, corner=corner, account=acct_menu(t))
        note = (f'<p class="notice" role="status">{_e(msg)}</p>' if msg else "") + \
               (f'<p class="notice error" role="alert">{_e(error)}</p>' if error else "")
        return HTMLResponse(f"""<!doctype html>
<html lang="{t.lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{_e(title)} · {_e(mount.DISPLAY)}</title>
<link rel="icon" href="{url(ICON)}">
<link rel="stylesheet" href="{url('static/tokens.css')}">
<link rel="stylesheet" href="{url('static/primitives.css')}">
<link rel="stylesheet" href="{url('static/hm-bar.css')}">
<link rel="stylesheet" href="{url('static/bars.css')}">
<link rel="stylesheet" href="{url('static/app.css')}">
<script type="module" src="{url('static/hm-bar.js')}"></script>
<script defer src="{url('static/bars.js')}"></script>
<script defer src="{url('static/app.js')}"></script>
</head><body data-app="{_e(mount.NAME)}"{f' data-place="{_e(place)}"' if place else ""}>
<hm-bar></hm-bar>
{head}
<main>{note}{body}</main>
</body></html>""", status_code=status, headers={"Vary": "Accept-Language", "Cache-Control": "no-store"})

    def lang(request: Request):
        t = i18n.translator(i18n.pick(request.headers.get("accept-language")))
        t.admin = getattr(request.state, "level", None) == "admin"
        return t

    def poster(request: Request) -> str:
        """`person` for a form post. Signed out, it answers a page with the way back; from another site it is
        refused (Origin on every cross-site post, Sec-Fetch-Site where it is supported)."""
        site, origin = request.headers.get("sec-fetch-site"), request.headers.get("origin")
        if (site and site not in ("same-origin", "none")) or (origin and urlsplit(origin).netloc != request.headers.get("host")):
            raise HTTPException(403, "cross-site form post")
        try:
            return person(request)
        except sso.SignedOut:
            pass
        t = lang(request)
        login = "/_hmc/login?next=" + quote(url(""), safe="")
        raise SessionLost(page(t, t("signin.lost_title"), f"<p>{_e(t('signin.lost_body'))}</p><div class=\"actions\">"
                               f'<a class="btn btn-primary" href="{_e(login)}">{_e(t("signin.lost_login"))}</a></div>', status=401, back=""))

    async def form(request: Request) -> dict[str, str]:
        raw = (await request.body()).decode("utf-8", "replace")
        return {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}

    def go(path: str, **q) -> RedirectResponse:
        qs = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in q.items() if v is not None)
        return RedirectResponse(url(path) + (("&" if "?" in path else "?") + qs if qs else ""), 303)

    def said(t, e: Exception) -> str:
        return t(e.key, **e.kw) if getattr(e, "key", None) else t("error.other")

    def message(t, request: Request) -> dict:
        """The line after a redirect: ?msg=<key> or ?error=<key>, only from the app's own words."""
        msg, err = request.query_params.get("msg", ""), request.query_params.get("error", "")
        return {"msg": t(f"msg.{msg}") if msg in MESSAGES else "",
                "error": t(err, n=request.query_params.get("n", "")) if err in i18n.tables()["en"] and "." in err else ""}

    def refused(path: str, e: Exception) -> RedirectResponse:
        return go(path, error=getattr(e, "key", None) or "error.other", **getattr(e, "kw", {}))

    def number(v: str | None) -> int:
        if not (v and v.isascii() and v.isdigit() and len(v) < 19):
            raise errors.NotFound("no such item")
        return int(v)

    def gone(t) -> HTMLResponse:
        return page(t, t("gone.title"), f"<p>{_e(t('gone.body'))}</p>"
                    f'<div class="actions"><a class="btn btn-primary" href="{url("scan")}">{_e(t("scan.new"))}</a>'
                    f'<a class="btn" href="{url("")}">{_e(t("nav.to_cards"))}</a></div>', 404, back="")

    # --- parts -----------------------------------------------------------------------------------

    def options(values: dict[str, str], chosen: str) -> str:
        return "".join(f'<option value="{_e(k)}"{" selected" if k == chosen else ""}>{_e(v)}</option>' for k, v in values.items())

    def select(name: str, label: str, values: dict[str, str], chosen: str) -> str:
        return (f'<div class="field"><label for="{name}">{_e(label)}</label>'
                f'<select id="{name}" name="{name}">{options(values, chosen)}</select></div>')

    def languages(t) -> dict[str, str]:
        return {x: t(f"lang.{x}") for x in source.LANGUAGES}

    def variants(t) -> dict[str, str]:
        return {x: t(f"variant.{x}") for x in scans.VARIANTS}

    def img(item: dict, large: bool = False) -> str:
        path = item["picture" if large else "thumb"]
        if not path:
            return '<span class="card-img none" aria-hidden="true"></span>'
        return f'<img class="card-img" src="{url(path)}" alt="" loading="lazy">'

    def button(t, action: str, key: str, cls: str = "btn", hidden: dict | None = None) -> str:
        extra = "".join(f'<input type="hidden" name="{_e(k)}" value="{_e(v)}">' for k, v in (hidden or {}).items())
        return f'<form method="post" action="{url(action)}">{extra}<button class="{cls}">{_e(t(key))}</button></form>'

    def strip(kids: list, at: int) -> list:
        """One entry per child the person may see; none for a child alone (P10)."""
        return [(k["name"], url(f"?child={k['id']}"), k["id"] == at, None) for k in kids]

    def last_child(request: Request) -> str:
        return request.cookies.get(f"{mount.NAME}_child", "")

    def told(t, x: dict) -> str:
        """The card in the game and its Pokémon in the series."""
        def block(key: str, names: tuple, cls: str = "facts") -> str:
            rows = "".join(f'<dt>{_e(t(f"field.{k}"))}</dt>' + "".join(f"<dd>{_e(line)}</dd>" for line in x[k].split("\n")) for k in names if x[k])
            return f'<h2>{_e(t(key))}</h2><dl class="{cls}">{rows}</dl>' if rows else ""
        return block("result.game", facts.CARD) + block("result.series", facts.SERIES, "facts long")

    def fold(t, key: str, body: str) -> str:
        return f'<details class="folditem"><summary>{_e(t(key))}</summary><div class="fold-body">{body}</div></details>'

    def details(t, x: dict, scanned: bool = False) -> str:
        """The one result: the name, what tells this card from others, and the price; the facts wait in a fold. `scanned`:
        the person holds the card, so its picture is folded too. A Pokémon that is no card has no price, and all of it is open."""
        rows = [(t(f"field.{k}"), x[k]) for k in ("kind", "types", "height", "weight", "evolution")]
        line = " · ".join(v for v in (x["set"], x["number"], x["_language"], x["_variant"]) if v)
        spot = "".join(f'<dt>{_e(t("field.place"))}</dt><dd><a href="https://www.openstreetmap.org/?mlat={p["lat"]}&amp;mlon={p["lon"]}#map=16/{p["lat"]}/'
                       f'{p["lon"]}" target="_blank" rel="noopener noreferrer">{p["lat"]:.4f}, {p["lon"]:.4f}</a></dd>' for p in [x["place"]] if p)
        facts_ = (f'<p class="about">{_e(x["description"] or t("describe.none"))}</p>'
                  f'<dl class="facts">{"".join(f"<dt>{_e(k)}</dt><dd>{_e(v)}</dd>" for k, v in rows if v)}{spot}</dl>' + told(t, x))
        card, art = bool(x["value"]), img(x, True)
        folded = scanned and card and bool(art)
        return (f'<div class="result">{"" if folded else art}<div class="grow"><h2 class="title">{_e(x["title"])}</h2>'
                + "".join(f'<p class="meta">{_e(s)}</p>' for s in (line, x["alongside"]) if s)
                + (f'<p class="notice">{_e(x["shown_as"])}</p>' if x["shown_as"] else "")
                + (f'<p class="worth{" old" if x["outdated"] else ""}">{_e(x["value"])}</p>' if card else "")
                + (f'<p class="hint">{_e(x["value_note"])}</p>' if x["value_note"] else "")
                + (f'<p class="notice" role="status">{_e(x["wear"])}</p>' if x.get("wear") else "")
                + (fold(t, "result.picture", art) if folded else "") + (fold(t, "result.about", facts_) if card else facts_) + "</div></div>")

    def shown(x: dict, row, t) -> dict:
        return x | {"_language": t(f"lang.{row['language']}"), "_variant": t(f"variant.{row['variant']}")}

    def photo_form(t) -> str:
        """Two squares, the camera and a photo already taken. Each is a file input inside its label: app.js
        sends the form once a photo is there, and without scripts a button under the square does."""
        def one(way: str, extra: str) -> str:
            return (f'<form method="post" action="{url("scan")}" enctype="multipart/form-data"><input type="hidden" name="place">'
                    f'<label class="shoot-btn {way}"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">{SHOOT[way]}</svg>'
                    f'<span data-busy="{_e(t("scan.reading"))}">{_e(t(f"scan.{way}"))}</span>'
                    f'<input name="photo" type="file" accept="{",".join(scans.ACCEPTS)}"{extra} required></label>'
                    f'<noscript><button class="btn">{_e(t("scan.send"))}</button></noscript></form>')
        return f'<div class="shoot">{one("camera", " capture=\"environment\"")}{one("library", "")}</div>'

    def condition(t, sid: str) -> str:
        """The look for wear (its answer stands under the value), only with a picture model and only when pressed. One button for both photos, so app.js does not
        send the form when the first is there."""
        if not (eye and eye.on()):
            return ""
        fields = "".join(f'<div class="field"><label for="{s}">{_e(t(f"wear.photo_{s}"))}</label>'
                         f'<input id="{s}" name="{s}" type="file" accept="{",".join(scans.ACCEPTS)}"></div>' for s in ("front", "back"))
        return (f'<section><h2>{_e(t("wear.title"))}</h2>'
                f'<form method="post" action="{url(f"scans/{sid}/wear")}" enctype="multipart/form-data">{fields}'
                f'<p class="hint">{_e(t("wear.lead"))}</p><button class="btn">{_e(t("wear.check"))}</button></form></section>')

    # --- scan ------------------------------------------------------------------------------------

    @r.get("/scan", response_class=HTMLResponse)
    def scan_page(request: Request, sub: str = Depends(person)):
        """The camera and a photo already taken, each a large tile: what the corner button opens without scripts."""
        t = lang(request)
        with own() as conn:
            ready = catalogue.ready(conn)
        return page(t, t("scan.title"), (photo_form(t) if ready else f'<p class="notice">{_e(t("scan.not_ready"))}</p>')
                    + f'<p class="meta">{_e(t("scan.lead"))}</p>'
                    + (f'<p class="meta">{_e(t("scan.lead_pokemon"))}</p>' if eye and eye.on() else ""), back="", **message(t, request))

    @r.get("/scans", response_class=HTMLResponse)
    def scans_page(request: Request, sub: str = Depends(person)):
        t = lang(request)
        with own() as conn:
            got = [views.scan(conn, x, t) for x in scans.recent(conn, sub) if x["state"] != "retake"]
        def group(key: str, some: list) -> str:
            name = t(key, n=len(some))
            rows = "".join(f'<li><a class="row-link" href="{url("scans/" + x["id"])}">{img(x)}<span class="grow"><strong>{_e(x["title"])}</strong>'
                           f'<span class="meta">{_e(x["message"])}</span></span>'
                           + (f'<span class="tile-worth">{_e(views.value.euro(x["cents"], t.lang))}</span>' if x["cents"] is not None else "") + "</a></li>" for x in some)
            return f'<section><h2 class="group" data-context="{_e(name)}">{_e(name)}</h2><ul class="list">{rows}</ul></section>' if some else ""
        waiting, added, seen = ([x for x in got if x["state"] not in ("saved", "pokemon")], [x for x in got if x["state"] == "saved"],
                                [x for x in got if x["state"] == "pokemon"])
        body = (group("scans.waiting", waiting) + group("scans.added", added) + group("scans.pokemon", seen) + f'<p class="hint">{_e(t("scan.recent_lead"))}</p>' if got
                else nothing(t, t("scans.none"), t("scan.lead")))
        b = bars(t)
        return page(t, t("nav.scans"), body, section="scans", place="scans", context=t("scans.last_day"), corner=camera(t),
                    find=b.find(url("search"), t("search.cards"), close=url("scans")), **message(t, request))

    def nothing(t, title: str, text: str) -> str:
        """An empty section: what to do, with the button for it."""
        return (f'<div class="nothing"><h2>{_e(title)}</h2><p>{_e(text)}</p>'
                f'<a class="btn btn-primary" href="{url("scan")}" data-camera>{_e(t("scan.new"))}</a></div>')

    @r.post("/scan")
    async def scan_post(request: Request, sub: str = Depends(poster)):
        if int(request.headers.get("content-length") or 0) > scans.MAX_BYTES + 64 * 1024:
            return go("scan", error="scan.too_large")
        sent = await request.form(max_part_size=scans.MAX_BYTES + 1)
        f, spot = sent.get("photo"), sent.get("place")
        data = b"" if f is None or isinstance(f, str) else await f.read()

        def run():
            with own() as conn:
                sid = scans.new(conn, src, data_dir, sub, data, place=photo.place(data) or scans.place(spot if isinstance(spot, str) else ""), eye=eye)
                got = scans.one(conn, sub, sid)
                together = scans.several(conn, sub, got["together"]) if got["together"] else []
                scans.ahead(own, src, got, together)
                return f"photos/{got['together']}" if together else f"scans/{sid}"
        try:
            return go(await run_in_threadpool(run))
        except (errors.Invalid, errors.Conflict) as e:
            return refused("scan", e)

    @r.get("/scans/{sid}", response_class=HTMLResponse)
    def scan_result(sid: str, request: Request, q: str = "", sub: str = Depends(person)):
        t = lang(request)
        with own() as conn:
            try:
                row = scans.one(conn, sub, sid)
            except errors.NotFound:
                return gone(t)
            x, q = views.scan(conn, row, t), q.strip()[:200]
            kids = collection.children(conn, request.state.only)
            found = views.matches(conn, row, q, t) if q or row["state"] not in ("confirmed", "saved", "pokemon") else []
            kinds = scans.species(conn, row) if row["state"] == "pokemon" and not q else []
            # the best match says at once what it is; its value waits until the person confirmed it
            best = found[0] if found and not q else None
            says = told(t, views.result(conn, number(best["id"].rpartition("-")[2]), views.code(views.LANGUAGES, best["language"]), None, t)) if best else ""
        back = f"photos/{row['together']}" if row["together"] else "scans"
        if row["state"] == "retake":
            return page(t, t("scan.retake"), f'<p class="notice">{_e(x["message"])}</p>{photo_form(t)}', back=back)
        if kinds:
            others = "".join(f'<button class="btn" name="dex" value="{k["id"]}">{_e(views.called(k, t))}</button>' for k in kinds[1:])
            after = (f'<section><h2>{_e(t("scan.others"))}</h2><form method="post" action="{url(f"scans/{sid}/species")}" class="inline">{others}</form></section>'
                     if others else "")
            after += (f'<div class="actions"><a class="btn" href="{url(f"scans/{sid}")}?q={quote(kinds[0]["names"]["en"])}">{_e(t("scan.is_card"))}</a>{button(t, f"scans/{sid}/end", "scan.end")}</div>')
            return page(t, x["title"], f'<p class="meta">{_e(t("state.pokemon"))}</p>' + details(t, x | {"_language": None, "_variant": None}) + after,
                        back=back, corner=quick(t), **message(t, request))
        if row["state"] in ("confirmed", "saved") and not q:
            end = button(t, f"scans/{sid}/end", "scan.end")
            if row["state"] == "saved":
                after = (f'<p class="notice" role="status">{_e(t("state.saved"))}</p><div class="actions">'
                         f'<a class="btn" href="{url("")}">{_e(t("nav.to_cards"))}</a></div>')
            else:
                # one press per child; a child has one collection and is not asked whose
                own_ = request.state.only is not None
                picks = "".join(f'<button class="btn btn-primary" name="child" value="{k["id"]}">{_e(t("scan.collect_mine") if own_ else k["name"])}</button>'
                                for k in kids)
                after = (f'<section><h2>{_e(t("scan.collect"))}</h2>'
                         + (f'<form method="post" action="{url(f"scans/{sid}/collect")}" class="inline">{picks}</form>' if kids
                            else f'<p>{_e(t("child.first"))}</p>')
                         + f'<div class="actions">{end}<a class="btn" href="{url(f"scans/{sid}")}?q={quote(x["title"])}">{_e(t("scan.other"))}</a></div></section>')
            return page(t, x["title"], details(t, shown(x, row, t), scanned=True) + after + condition(t, sid), back=back, corner=quick(t), **message(t, request))
        rows = "".join(f'<li><a class="row-link" href="{url(f"scans/{sid}/card/" + m["id"].rpartition("-")[2])}">{img(m)}<span><strong>{_e(m["title"])}</strong>'
                       f'<span class="meta">{_e(m["line"])}</span>' + (f'<br><span class="meta">{_e(m["alongside"])}</span>' if m["alongside"] else "")
                       + '</span></a></li>' for m in found)
        lead = t("search.found", q=q) if q else x["message"]
        search = (f'<h2>{_e(t("search.title"))}</h2><form class="inline" action="{url(f"scans/{sid}")}"><div class="field grow">'
                  f'<label for="q">{_e(t("search.label"))}</label><input id="q" name="q" type="search" value="{_e(q)}" required></div>'
                  f'<button class="btn">{_e(t("search.go"))}</button></form>')
        body = (f'<p class="{"notice" if row["state"] == "unsure" and not q else "meta"}">{_e(lead)}</p>'
                + (f'<ul class="list matches">{rows}</ul>' if rows else f'<p class="empty">{_e(t("search.nothing"))}</p>' if q else "")
                + (f'<section class="best"><p class="meta">{_e(t("scan.about", name=best["title"]))}</p>{says}</section>' if says else "")
                + search + f'<div class="actions">{button(t, f"scans/{sid}/end", "scan.end")}</div>')
        return page(t, t("scan.which"), body, back=back, **message(t, request))

    @r.get("/photos/{pid}", response_class=HTMLResponse)
    def photo_page(pid: str, request: Request, sub: str = Depends(person)):
        """A photo of several cards: a row per card, ticked where the match is certain, and one press adds the ticked
        ones to one collection. That press is the confirmation, so no value stands here before it."""
        t = lang(request)

        def one(conn, s) -> str:
            sid, x = s["id"], views.scan(conn, s, t)
            if s["state"] == "saved":
                worth = f'<span class="tile-worth">{_e(views.value.euro(x["cents"], t.lang))}</span>' if x["cents"] is not None else ""
                return (f'<li><a class="row-link" href="{url(f"scans/{sid}")}">{img(x)}<span class="grow"><strong>{_e(x["title"])}</strong>'
                        f'<span class="meta">{_e(x["message"])}</span></span>{worth}</a></li>')
            row = s["row"] or next(iter(json.loads(s["matches"])), 0)
            card = catalogue.one(conn, row)
            if card is None:
                return ""
            m = views.match(conn, s, card, t)
            have = [v for v in (scans.english(conn, None, card) or {}).get("variants", []) if v in scans.VARIANTS]
            sure = s["state"] != "unsure"
            return (f'<li class="pick"><label class="row-link"><input type="checkbox" name="take_{sid}" value="{row}"{" checked" if sure else ""}>{img(m)}'
                    f'<span class="grow"><strong>{_e(m["title"])}</strong><span class="meta">{_e(m["line"])}</span>'
                    + (f'<span class="meta">{_e(m["alongside"])}</span>' if m["alongside"] else "")
                    + (f'<span class="meta">{_e(t("photo.unsure"))}</span>' if not sure else "") + '</span></label><div class="inline">'
                    + select(f"language_{sid}", t("field.language"), languages(t), views.code(views.LANGUAGES, m["language"]))
                    + select(f"variant_{sid}", t("field.variant"), variants(t), s["variant"] or (have[0] if have else "normal"))
                    + f'<a class="btn" href="{url(f"scans/{sid}")}">{_e(t("photo.other"))}</a></div></li>')
        with own() as conn:
            try:
                got = scans.several(conn, sub, pid)
            except errors.NotFound:
                return gone(t)
            rows, kids = "".join(one(conn, s) for s in got), collection.children(conn, request.state.only)
        mine = request.state.only is not None
        picks = "".join(f'<button class="btn btn-primary" name="child" value="{k["id"]}">{_e(t("scan.collect_mine") if mine else k["name"])}</button>' for k in kids)
        if all(s["state"] == "saved" for s in got):
            after = f'<div class="actions"><a class="btn" href="{url("")}">{_e(t("nav.to_cards"))}</a></div>'
        else:
            after = f'<section><h2>{_e(t("photo.collect"))}</h2>' + (f'<div class="inline">{picks}</div>' if kids else f'<p>{_e(t("child.first"))}</p>') + "</section>"
        body = (f'<p class="meta">{_e(t("photo.lead"))}</p><form method="post" action="{url(f"photos/{pid}/collect")}">'
                f'<ul class="list matches">{rows}</ul>{after}</form>')
        return page(t, t("photo.title", n=len(got)), body, back="scans", corner=quick(t), **message(t, request))

    @r.post("/photos/{pid}/collect")
    async def photo_collect(pid: str, request: Request, sub: str = Depends(poster)):
        f = await form(request)
        picks = {k[5:]: (number(v), f.get(f"language_{k[5:]}", ""), f.get(f"variant_{k[5:]}", "")) for k, v in f.items() if k.startswith("take_")}

        def run():
            with own() as conn:
                scans.collect_all(conn, src, sub, pid, number(f.get("child")), picks, request.state.only)
        try:
            await run_in_threadpool(run)
        except (errors.Invalid, errors.Conflict, errors.NotFound) as e:
            return refused(f"photos/{pid}", e)
        return go(f"photos/{pid}")

    @r.get("/scans/{sid}/card/{row}", response_class=HTMLResponse)
    def confirm_page(sid: str, row: int, request: Request, sub: str = Depends(person)):
        """Which language, which variant: the last step before a value appears."""
        t = lang(request)
        with own() as conn:
            card = catalogue.one(conn, row)
            try:
                scan = scans.one(conn, sub, sid)
            except errors.NotFound:
                card = None
            if card is None:
                return gone(t)
            m = views.match(conn, scan, card, t)
            detail = scans.english(conn, None, card)
            says = told(t, views.result(conn, row, views.code(views.LANGUAGES, m["language"]), None, t))
        have = [v for v in (detail or {}).get("variants", []) if v in scans.VARIANTS]
        body = (f'<div class="result">{img(m, True)}<div class="grow"><h2 class="title">{_e(m["title"])}</h2><p class="meta">{_e(m["line"])}</p>'
                f'<form method="post" action="{url(f"scans/{sid}/confirm")}"><input type="hidden" name="row" value="{row}">'
                + select("language", t("field.language"), languages(t), views.code(views.LANGUAGES, m["language"]))
                + select("variant", t("field.variant"), variants(t), have[0] if have else "normal")
                + f'<p class="hint">{_e(t("variant.help"))}</p><button class="btn btn-primary">{_e(t("scan.confirm"))}</button></form>{says}</div></div>')
        return page(t, m["title"], body, back=f"scans/{sid}", **message(t, request))

    @r.post("/scans/{sid}/species")
    async def scan_species(sid: str, request: Request, sub: str = Depends(poster)):
        f = await form(request)
        try:
            with own() as conn:
                scans.choose(conn, sub, sid, number(f.get("dex")))
        except errors.NotFound:
            return gone(lang(request))
        return go(f"scans/{sid}")

    @r.post("/scans/{sid}/confirm")
    async def confirm(sid: str, request: Request, sub: str = Depends(poster)):
        f = await form(request)

        def run():
            with own() as conn:
                scans.confirm(conn, src, sub, sid, number(f.get("row")), f.get("language", ""), f.get("variant", ""))
        try:
            await run_in_threadpool(run)
        except (errors.Invalid, errors.Conflict, errors.NotFound) as e:
            return refused(f"scans/{sid}", e)
        return go(f"scans/{sid}")

    @r.post("/scans/{sid}/wear")
    async def scan_wear(sid: str, request: Request, sub: str = Depends(poster)):
        if int(request.headers.get("content-length") or 0) > 2 * scans.MAX_BYTES + 64 * 1024:
            return go(f"scans/{sid}", error="scan.too_large")
        sent = await request.form(max_part_size=scans.MAX_BYTES + 1)
        front, back = [b"" if f is None or isinstance(f, str) else await f.read() for f in (sent.get("front"), sent.get("back"))]
        if max(len(front), len(back)) > scans.MAX_BYTES:
            return go(f"scans/{sid}", error="scan.too_large")

        def run():
            with own() as conn:
                scans.inspect(conn, sub, sid, eye, front, back)
        try:
            await run_in_threadpool(run)
        except errors.NotFound:
            return gone(lang(request))
        except (errors.Invalid, errors.Conflict) as e:
            return refused(f"scans/{sid}", e)
        return go(f"scans/{sid}")

    @r.post("/scans/{sid}/collect")
    async def collect(sid: str, request: Request, sub: str = Depends(poster)):
        f = await form(request)
        try:
            with own() as conn:
                scans.collect(conn, src, sub, sid, number(f.get("child")), only=request.state.only)
        except (errors.Invalid, errors.Conflict, errors.NotFound) as e:
            return refused(f"scans/{sid}", e)
        return go(f"scans/{sid}")

    @r.post("/scans/{sid}/end")
    def end(sid: str, sub: str = Depends(poster)):
        with own() as conn:
            try:
                scans.drop(conn, sub, sid)
            except errors.NotFound:
                pass
        return go("scans", msg="ended")

    # --- collections -----------------------------------------------------------------------------

    @r.get("/collections")
    def collections(request: Request, _: str = Depends(person)):
        return RedirectResponse(url("") + (f"?{request.url.query}" if request.url.query else ""), 303)

    def tile(t, pic: dict, x, href: str, whose: str = "") -> str:
        line = f'{_e(t(f"lang.{x["language"]}"))} · {_e(t(f"variant.{x["variant"]}"))}' + (f' · ×{x["count"]}' if x["count"] > 1 else "")
        return (f'<li data-id="{x["id"]}" data-cents="{(x["cents"] or 0) * x["count"]}"><a href="{url(href)}">{img(pic)}<strong>{_e(x["name"])}</strong>'
                + (f'<span class="meta">{_e(whose)}</span>' if whose else "")
                + f'<span class="meta">{_e(x["set_name"])} · {_e(x["number"])}</span><span class="meta">{line}</span>'
                f'<span class="{"meta" if x["cents"] is None else "tile-worth"}">'
                f'{_e(t("value.none") if x["cents"] is None else t("value.about", euro=views.value.euro(x["cents"], t.lang)))}</span></a></li>')

    def pic(conn, x) -> dict:
        return views.pictures(catalogue.closest(conn, catalogue.one(conn, x["card_row"]), x["language"])[0])

    @r.get("/", response_class=HTMLResponse)
    def cards_page(request: Request, child: str | None = None, order: str = "newest", type: str = "", after: str = "0", sub: str = Depends(person)):
        """One child's collection: the one asked for, else the one this browser opened last."""
        t = lang(request)
        order = order if order in ORDERS else "newest"
        b = bars(t)
        with own() as conn:
            kids = collection.children(conn, request.state.only, empty=False)
            want = child or last_child(request)
            at = next((k for k in kids if str(k["id"]) == want), kids[0] if kids else None)
            if at is None:
                return page(t, t("nav.cards"), f'<p class="empty">{_e(t("child.first"))}</p>', corner=camera(t), **message(t, request))
            rows, types, more = collection.shelf(conn, at["id"], order, type, number(after) if after != "0" else 0)
            tiles = "".join(tile(t, pic(conn, x), x, f"cards/{x['id']}") for x in rows)
        def here(**q) -> str:
            q = {"child": at["id"], "order": order if order != "newest" else "", "type": type, **q}
            return url("?" + urlencode({k: v for k, v in q.items() if v}))
        menu = "".join(b.link(t(f"order.{o}"), here(order=o if o != "newest" else ""), on=o == order) for o in ORDERS)
        if types:
            menu += b.RULE + b.link(t("type.any"), here(type=""), on=not type) + "".join(
                b.link(describe.types({"types": [x]}, t.lang), here(type=x), on=x == type) for x in types)
        menu += b.RULE + b.link(t("act.export"), url(f"export?child={at['id']}"))
        others = [k for k in kids if k["id"] != at["id"]]
        acts = ((f'<button type="button" data-act="move" disabled>{_e(t("act.move"))}</button>' if others else "")
                + f'<button type="button" class="danger" data-act="remove" disabled>{_e(t("act.remove"))}</button>')
        asks = (f'<dialog class="ask" id="ask-move"><h2>{_e(t("card.move"))}</h2><form method="post" action="{url("selection/move")}" class="inline">'
                f'<input type="hidden" name="ids"><input type="hidden" name="from" value="{at["id"]}">'
                + "".join(f'<button class="btn" name="to" value="{k["id"]}">{_e(k["name"])}</button>' for k in others)
                + f'</form><button type="button" class="btn" data-close>{_e(t("cancel"))}</button></dialog>'
                f'<dialog class="ask" id="ask-remove"><h2>{_e(t("act.remove_ask"))}</h2><p>{_e(t("act.remove_body"))}</p>'
                f'<form method="post" action="{url("selection/delete")}" class="inline"><input type="hidden" name="ids"><input type="hidden" name="from" value="{at["id"]}">'
                f'<button class="btn btn-danger">{_e(t("act.remove"))}</button><button type="button" class="btn" data-close>{_e(t("cancel"))}</button></form></dialog>')
        body = (f'<ul class="tiles" data-counted="{_e(t("act.selected", n="{n}"))}" data-worth="{_e(t("value.about", euro="{euro}"))}" data-lang="{t.lang}">{tiles}</ul>'
                + (f'<div class="actions"><a class="btn" href="{_e(here(after=more))}">{_e(t("more"))}</a></div>' if more else "")
                + f'<p class="hint">{_e(views.total(at, t))}' + (f'. {_e(t("value.approximate"))}' if at["cents"] else "") + "</p>" + asks if tiles
                else f'<p class="empty">{_e(t("search.nothing"))}</p>' if at["cards"] else nothing(t, t("child.none_yet", name=at["name"]), t("scan.lead")))
        resp = page(t, at["name"], body, subjects=strip(kids, at["id"]), place=f"child-{at['id']}", context=views.brief(at, t), corner=camera(t),
                    options=b.menu("options", t("nav.options"), menu, dot=order != "newest" or bool(type)) if at["cards"] else "",
                    select=b.select(t("act.select"), t("act.done")) if tiles else "", acts=acts if tiles else "",
                    find=b.find(url("search"), t("search.cards"), close=url(f"?child={at['id']}"), hidden=[("child", at["id"])]), **message(t, request))
        resp.set_cookie(f"{mount.NAME}_child", str(at["id"]), max_age=365 * 86400, path=(base or "") + "/", httponly=True, samesite="lax")
        return resp

    @r.get("/export")
    def export_page(request: Request, child: str = "", sub: str = Depends(person)):
        """One collection as a CSV file, for whoever may see it."""
        t = lang(request)
        try:
            with own() as conn:
                at = collection.child(conn, number(child), request.state.only)
                data = export.table(collection.whole(conn, at["id"], request.state.only), t, lambda ts: views.iso(ts)[:10])
        except errors.NotFound:
            return gone(t)
        name = quote(f"{mount.DISPLAY} {at['name']}.csv", safe="")
        return Response(data, media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f"attachment; filename=\"collection.csv\"; filename*=UTF-8''{name}", "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"})

    @r.get("/search", response_class=HTMLResponse)
    def search_page(request: Request, q: str = "", child: str | None = None, sub: str = Depends(person)):
        """This child's cards first, then the other children's the person may see, then every known card."""
        t, q = lang(request), q.strip()[:200]
        with own() as conn:
            kids = collection.children(conn, request.state.only)
            at = next((k for k in kids if str(k["id"]) == (child or last_child(request))), kids[0] if kids else None)
            names = {k["id"]: k["name"] for k in kids}
            rows, _ = collection.cards(conn, None, q, only=request.state.only) if q else ([], None)
            mine = [x for x in rows if at is not None and x["child"] == at["id"]]
            other = [x for x in rows if x["child"] in names and x not in mine]
            own_tiles, other_tiles = ("".join(tile(t, pic(conn, x), x, f"cards/{x['id']}", "" if some is mine else names[x["child"]]) for x in some)
                                      for some in (mine, other))
            known = [(c, views.pictures(c)) for c in catalogue.search(conn, q, languages=tuple(dict.fromkeys((t.lang, "de", "en"))))] if q else []
        def group(title: str, inner: str) -> str:
            return f'<section><h2 class="group" data-context="{_e(title)}">{_e(title)}</h2>{inner}</section>' if inner else ""
        found = "".join(f'<li><a class="row-link" href="{url(f"known/{c["row"]}")}">{img(p)}<span class="grow"><strong>{_e(c["name"])}</strong>'
                        f'<span class="meta">{_e(c["set_name"])} · {_e(catalogue.printed_number(c))}</span></span></a></li>' for c, p in known)
        body = (group(t("search.has", name=at["name"]) if at is not None else "", f'<ul class="tiles">{own_tiles}</ul>' if own_tiles else "")
                + group(t("search.others"), f'<ul class="tiles">{other_tiles}</ul>' if other_tiles else "")
                + group(t("search.known"), f'<ul class="list">{found}</ul>' if found else ""))
        close = url(f"?child={at['id']}") if at is not None else url("")
        return page(t, t("search.go"), body or (f'<p class="empty">{_e(t("search.nothing"))}</p>' if q else ""), corner=camera(t), context=t("search.by"),
                    find=bars(t).find(url("search"), t("search.cards"), q=q, close=close, hidden=[("child", at["id"])] if at is not None else (), open_=True))

    @r.get("/known/{row}", response_class=HTMLResponse)
    def known_page(row: int, request: Request, _: str = Depends(person)):
        """A card nobody needs to own: what the app holds about it. No value: that belongs to a confirmed variant."""
        t = lang(request)
        with own() as conn:
            card = catalogue.one(conn, row)
            if card is None:
                return gone(t)
            x = views.result(conn, row, card["lang"], None, t)
            shown = x.pop("shown")
            x |= {"title": shown["name"], **views.pictures(shown), "_language": t(f"lang.{shown['lang']}"), "_variant": "",
                  "value": "", "value_note": None, "outdated": False, "place": None}
        return page(t, x["title"], details(t, x), back="", context=t("search.known_card"))

    async def chosen(request: Request) -> tuple[dict, list[int]]:
        f = await form(request)
        ids = [number(i) for i in f.get("ids", "").split(",") if i]
        if not 0 < len(ids) <= 500:
            raise HTTPException(400, "choose 1 to 500 cards")
        return f, ids

    @r.post("/selection/move")
    async def move_some(request: Request, sub: str = Depends(poster)):
        f, ids = await chosen(request)

        def fn(conn):
            with collection.tx(conn):
                for i in ids:
                    collection.move(conn, i, number(f.get("to")), request.state.only)
        return act(f"?child={number(f.get('from'))}", fn, "moved_some")

    @r.post("/selection/delete")
    async def delete_some(request: Request, sub: str = Depends(poster)):
        f, ids = await chosen(request)

        def fn(conn):
            for i in ids:
                collection.card(conn, i, request.state.only)
            with collection.tx(conn):
                for i in ids:
                    collection.remove(conn, i)
        return act(f"?child={number(f.get('from'))}", fn, "deleted_some")

    @r.get("/cards/{cid}", response_class=HTMLResponse)
    def card_page(cid: str, request: Request, sub: str = Depends(person)):
        t = lang(request)
        with own() as conn:
            try:
                row = collection.card(conn, number(cid), request.state.only)
            except errors.NotFound:
                return gone(t)
            x, kids = views.card(conn, row, t), collection.children(conn, request.state.only)
        at = next(k for k in kids if k["id"] == row["child"])
        others = {str(k["id"]): k["name"] for k in kids if k["id"] != at["id"]}
        edit = (f'<h2>{_e(t("edit"))}</h2><form method="post" action="{url(f"cards/{cid}/edit")}">'
                + select("language", t("field.language"), languages(t), row["language"]) + select("variant", t("field.variant"), variants(t), row["variant"])
                + f'<div class="field"><label for="count">{_e(t("field.count"))}</label><input id="count" name="count" type="number" inputmode="numeric" '
                f'min="1" max="{collection.COUNT_MAX}" value="{row["count"]}" required></div><button class="btn btn-primary">{_e(t("save"))}</button></form>')
        move = (f'<h2>{_e(t("card.move"))}</h2><form method="post" action="{url(f"cards/{cid}/move")}" class="inline">'
                + select("to", t("child"), others, "") + f'<button class="btn">{_e(t("card.move"))}</button></form>') if others else ""
        return page(t, x["title"], details(t, shown(x, row, t)) + edit + move
                    + f'<div class="actions"><a class="btn btn-danger" href="{url(f"cards/{cid}/delete")}">{_e(t("card.delete"))}</a></div>',
                    back=f"?child={at['id']}", context=at["name"], **message(t, request))

    def act(path: str, fn, msg: str):
        """A form's change: back to `path` with the word for it, or with the refusal."""
        try:
            with own() as conn:
                to = fn(conn)
        except (errors.Invalid, errors.Conflict, errors.NotFound) as e:
            return refused(path, e)
        return go(to or path, msg=msg)

    @r.post("/cards/{cid}/edit")
    async def card_edit(cid: str, request: Request, sub: str = Depends(poster)):
        f = await form(request)

        def fn(conn):
            collection.card(conn, number(cid), request.state.only)
            if f.get("language") not in source.LANGUAGES or f.get("variant") not in scans.VARIANTS:
                raise errors.Invalid("not a language or variant of this app", "scan.bad_choice")
            n = f.get("count", "")
            collection.edit(conn, number(cid), f["language"], f["variant"], int(n) if n.isascii() and n.isdigit() and len(n) < 6 else None,
                            scans.price)
        return act(f"cards/{cid}", fn, "saved")

    @r.post("/cards/{cid}/move")
    async def card_move(cid: str, request: Request, sub: str = Depends(poster)):
        f = await form(request)
        return act(f"cards/{cid}", lambda conn: collection.move(conn, number(cid), number(f.get("to")), request.state.only), "moved")

    @r.get("/cards/{cid}/delete", response_class=HTMLResponse)
    def card_delete_page(cid: str, request: Request, sub: str = Depends(person)):
        t = lang(request)
        with own() as conn:
            try:
                row = collection.card(conn, number(cid), request.state.only)
            except errors.NotFound:
                return gone(t)
        return page(t, t("card.delete"), f'<h2>{_e(t("card.delete_ask", name=row["name"]))}</h2><p>{_e(t("card.delete_body"))}</p>'
                    f'<div class="actions">{button(t, f"cards/{cid}/delete", "card.delete", "btn btn-danger")}'
                    f'<a class="btn" href="{url(f"cards/{cid}")}">{_e(t("cancel"))}</a></div>', back=f"cards/{cid}")

    @r.post("/cards/{cid}/delete")
    def card_delete(cid: str, request: Request, sub: str = Depends(poster)):
        def fn(conn):
            at = collection.card(conn, number(cid), request.state.only)["child"]
            collection.remove(conn, number(cid))
            return f"?child={at}"
        return act("", fn, "deleted")

    # --- about -----------------------------------------------------------------------------------

    @r.get("/about", response_class=HTMLResponse)
    def about_page(request: Request, _: str = Depends(person)):
        """About (hmkit design/webapp.md §7c): what this is, which build, installed or in a browser, and how
        to use it. app.js reads the version again `no-store` from `healthz`."""
        t = lang(request)
        with own() as conn:
            held = conn.execute("SELECT COUNT(*) AS n, (SELECT MIN(at) FROM cat_state) AS at FROM cat_card").fetchone()
        help_ = "".join(f"<li>{_e(t(f'about.help_{n}'))}</li>" for n in (1, 2, 3, 4))
        data = t("about.data_line", n=held["n"], date=views.day(views.iso(held["at"])[:10], t)) if held["n"] else t("scan.not_ready")
        # CC BY-SA asks for the source and the licence as links (THIRD-PARTY.md)
        sources = _e(t("about.sources")).replace("PokéWiki (CC BY-SA 3.0)", f'<a href="{WIKI}">PokéWiki</a> (<a href="{WIKI_LICENCE}">CC BY-SA 3.0</a>)')
        body = (f'<dl class="facts"><dt>{_e(t("about.version"))}</dt>'
                f'<dd id="about-version" data-health="{_e(url("healthz"))}">{_e(VERSION)}</dd><dt>{_e(t("about.running"))}</dt>'
                f'<dd id="about-mode" data-installed="{_e(t("about.installed"))}">{_e(t("about.browser"))}</dd>'
                f'<dt>{_e(t("about.data"))}</dt><dd>{_e(data)}</dd></dl>'
                f'<h2>{_e(t("about.help"))}</h2><ul class="help">{help_}</ul><p class="hint">{sources}</p><p class="hint">{_e(t("about.privacy"))}</p>'
                + (f'<p class="hint">{_e(t("about.model"))}</p>' if eye and eye.on() else f'<p class="hint">{_e(t("about.photos"))}</p>'))
        return page(t, t("about.title", app=mount.DISPLAY), body, back="")
