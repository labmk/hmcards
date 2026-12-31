"""The routes a phone reads and writes: the walk, the staged photo, the lists and items of the views and
their actions (carried.py, stage.py, views.py, idempotency.py).

Each runs on a connection of its own (`own`): a walk must not read inside a write another request has
open on the shared one.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import carried, collection, errors, i18n, lens, mount, photo, scans, stage, views


PAGE = 60


def routes(r: APIRouter, person, own, src, data_dir: Path, eye=None) -> None:
    looking = lens.Lens()

    def lang(request: Request) -> str:
        return i18n.pick(request.headers.get("accept-language"))

    @r.get("/api/hm/sync")
    def walk(request: Request, since: str | None = None, after: str | None = None, limit: str = "200", sub: str = Depends(person)):
        with own() as conn:
            status, body = carried.walk(conn, sub, lang(request), since, after, limit, request.state.only)
        return JSONResponse(body, status_code=status)

    # --- staged photos ---------------------------------------------------------------------------

    @r.put("/api/hm/stage/{uid}")
    async def stage_put(uid: str, request: Request, sub: str = Depends(person)):
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
            return JSONResponse({"error": "multipart/form-data only"}, status_code=415)
        if int(request.headers.get("content-length") or 0) > scans.MAX_BYTES + 64 * 1024:
            return JSONResponse({"error": "too_large"}, status_code=413)
        form = await request.form(max_part_size=scans.MAX_BYTES + 1)
        f = form.get("file")
        if f is None or isinstance(f, str):
            raise errors.Invalid("no file")
        data = await f.read()
        if len(data) > scans.MAX_BYTES:
            return JSONResponse({"error": "too_large"}, status_code=413)
        with own() as conn:
            status, body = stage.put(conn, data_dir, sub, uid, data, form.get("sha256"), f.content_type or "",
                                     str(form.get("filename") or f.filename or "photo"))
        return JSONResponse(body, status_code=status)

    @r.get("/api/hm/stage/{uid}")
    def stage_get(uid: str, sub: str = Depends(person)):
        with own() as conn:
            status, body = stage.get(conn, sub, uid)
        return JSONResponse(body, status_code=status)

    @r.delete("/api/hm/stage/{uid}")
    def stage_delete(uid: str, sub: str = Depends(person)):
        with own() as conn:
            status, body = stage.delete(conn, data_dir, sub, uid)
        return Response(status_code=204) if body is None else JSONResponse(body, status_code=status)

    # --- the lens ----------------------------------------------------------------------------------

    @r.post("/api/hm/lens")
    async def lens_look(request: Request, sub: str = Depends(person)):
        """One camera frame, the body itself. 200 `{"cards": [...]}`, or 204: a newer frame took its place."""
        if request.headers.get("content-type", "").split(";")[0].strip().lower() not in scans.ACCEPTS:
            return JSONResponse({"error": "a JPEG, PNG or WebP only"}, status_code=415)
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > lens.MAX_BYTES:
                return JSONResponse({"error": "too_large"}, status_code=413)
        got = await run_in_threadpool(looking.look, own, data_dir / "index", sub, bytes(data), lang(request))
        return Response(status_code=204) if got is None else {"cards": got}

    # --- the lists and items ---------------------------------------------------------------------

    def number(v: str) -> int:
        if not (v.isascii() and v.isdigit() and 0 < int(v) < 1000):
            raise errors.Invalid("limit is a number from 1")
        return int(v)

    def item_id(id_: str, kind: str) -> int:
        """`<kind>/<n>` as a ref, or `<n>`: an `item` input sends the id, a filter may send either."""
        id_ = id_.removeprefix(f"hm://{mount.NAME}/{kind}/")
        if not (id_.isascii() and id_.isdigit() and len(id_) < 19):
            raise errors.NotFound(f"no such {kind}")
        return int(id_)

    def one(conn, kind: str, id_: str, request: Request) -> dict:
        got = views.some(conn, kind, [item_id(id_, kind)], lang(request), request.state.only)
        if not got:
            raise errors.NotFound(f"no such {kind}")
        return got[0]

    @r.get("/api/hm/scans")
    def scan_list(request: Request, sub: str = Depends(person)):
        t = i18n.translator(lang(request))
        with own() as conn:
            return {"items": [views.scan_item(conn, x, t) for x in scans.recent(conn, sub)], "next": None}

    @r.get("/api/hm/scans/{sid}")
    def scan_item(sid: str, request: Request, sub: str = Depends(person)):
        with own() as conn:
            return views.scan_item(conn, scans.one(conn, sub, sid), i18n.translator(lang(request)))

    @r.get("/api/hm/matches")
    def match_list(request: Request, scan: str | None = None, q: str | None = None, sub: str = Depends(person)):
        """What the scan found, or with `q` what the catalogue has. A match is always one scan's, so without
        `scan` there is none."""
        if not scan:
            return {"items": [], "next": None}
        with own() as conn:
            row = scans.one(conn, sub, scan.removeprefix(f"hm://{mount.NAME}/scan/"))
            return {"items": views.matches(conn, row, (q or "").strip()[:200], i18n.translator(lang(request)), tell=True), "next": None}

    def match_of(conn, sub: str, mid: str):
        """(scan, catalogue card) of a match's id, `<scan>-<row>`."""
        m = re.fullmatch(r"([0-9a-f]{16})-(\d{1,12})", mid, re.ASCII)
        card = views.catalogue.one(conn, int(m[2])) if m else None
        if card is None:
            raise errors.NotFound("no such match")
        return scans.one(conn, sub, m[1]), card

    @r.get("/api/hm/matches/{mid}")
    def match_item(mid: str, request: Request, sub: str = Depends(person)):
        with own() as conn:
            return views.match(conn, *match_of(conn, sub, mid), i18n.translator(lang(request)), views.facts.ALL)

    @r.get("/api/hm/cards")
    def card_list(request: Request, child: str | None = None, q: str | None = None, after: str | None = None,
                  limit: str = str(PAGE), sub: str = Depends(person)):
        t = i18n.translator(lang(request))
        with own() as conn:
            rows, more = collection.cards(conn, item_id(child, "child") if child else None, q, after, number(limit), request.state.only)
            return {"items": [views.card(conn, x, t) for x in rows], "next": more}

    @r.get("/api/hm/cards/{cid}")
    def card_item(cid: str, request: Request, sub: str = Depends(person)):
        with own() as conn:
            return one(conn, "card", cid, request)

    @r.get("/api/hm/children")
    def children(request: Request, sub: str = Depends(person)):
        """The tabs over the cards, every child for an admin, their own for a child."""
        t = i18n.translator(lang(request))
        with own() as conn:
            return {"items": [views.choice(x) for x in collection.children(conn, request.state.only, empty=False)]}

    @r.get("/api/hm/items/child")
    def child_list(request: Request, sub: str = Depends(person)):
        t = i18n.translator(lang(request))
        with own() as conn:
            return {"items": [views.child(x, t) for x in collection.children(conn, request.state.only)], "next": None}

    @r.get("/api/hm/items/child/{cid}")
    def child_item(cid: str, request: Request, sub: str = Depends(person)):
        with own() as conn:
            return one(conn, "child", cid, request)

    # --- the actions -----------------------------------------------------------------------------

    async def form(request: Request, **kinds: type) -> dict:
        """A JSON object with exactly these keys. Its content type makes a browser ask first, so another
        site cannot send one."""
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "application/json only")
        try:
            body = json.loads(await request.body())
        except ValueError:
            body = None
        if not isinstance(body, dict) or set(body) - set(kinds):
            raise errors.Invalid(f"a JSON object with {', '.join(kinds)}")
        for k, v in body.items():
            if not isinstance(v, kinds[k]) or isinstance(v, bool):
                raise errors.Invalid(f"{k}: not a value of the form")
        return body

    def need(body: dict, key: str):
        if key not in body:
            raise errors.Invalid(f"{key} is missing")
        return body[key]

    def same_site(request: Request) -> None:
        if request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
            raise HTTPException(403, "cross-site write")

    def answer(conn, kind: str, id_: int, request: Request, status: int = 200) -> JSONResponse:
        made = {"Location": collection.uri(kind, id_)} if status == 201 else {}
        return JSONResponse(one(conn, kind, str(id_), request), status_code=status, headers={**carried.etag(conn, kind, id_), **made})

    def change(request: Request, kind: str, id_: str, act) -> Response:
        """An edit of a carried item: `If-Match` first, then `act(conn, id)`, then the item as it is now."""
        same_site(request)
        with own() as conn:
            refused = carried.guard(conn, request.headers.get("if-match"), kind, id_, lang(request), request.state.only)
            if refused is not None:
                return refused
            act(conn, int(id_))
            return answer(conn, kind, int(id_), request)

    def drop(request: Request, kind: str, id_: str, act) -> Response:
        same_site(request)
        with own() as conn:
            refused = carried.guard(conn, request.headers.get("if-match"), kind, id_, lang(request), request.state.only)
            if refused is not None:
                return refused
            act(conn, int(id_))
        return Response(status_code=204)

    def scan_new(request: Request, sub: str, uid, place) -> Response:
        with own() as conn:
            status, row, data = stage.take(conn, data_dir, sub, uid, scans.ACCEPTS, scans.MAX_BYTES)
            if status != 200:
                return JSONResponse(row, status_code=status)
            sid = scans.new(conn, src, data_dir, sub, data, lambda uri: stage.attach(conn, row, uri), place or photo.place(data), eye)
            stage.release(data_dir, row)
            got = scans.one(conn, sub, sid)
            scans.ahead(own, src, got)      # the matches are read next, with the best one's facts
            return JSONResponse(views.scan_item(conn, got, i18n.translator(lang(request))), status_code=201,
                                headers={"Location": collection.uri("scan", sid)})

    @r.post("/api/hm/items/scan")
    async def scan_post(request: Request, sub: str = Depends(person)):
        """The photo, by the UUID it was staged under, and where it was taken; without `place` the photo's own
        is used when it has one. Answers when it is read."""
        body = await form(request, photo=str, place=str)
        return await run_in_threadpool(scan_new, request, sub, need(body, "photo"), scans.place(body.get("place")))

    @r.delete("/api/hm/items/scan/{sid}")
    def scan_delete(sid: str, request: Request, sub: str = Depends(person)):
        same_site(request)
        with own() as conn:
            scans.drop(conn, sub, sid)
        return Response(status_code=204)

    @r.post("/api/hm/items/match/{mid}")
    async def match_confirm(mid: str, request: Request, sub: str = Depends(person)):
        """*This is my card*, in this language and variant. The value is on the scan afterwards."""
        body = await form(request, language=str, variant=str)

        def run():
            with own() as conn:
                scan, card = match_of(conn, sub, mid)
                scans.confirm(conn, src, sub, scan["id"], card["row"], views.code(views.LANGUAGES, need(body, "language")),
                              views.code(views.VARIANTS, need(body, "variant")))
                return views.match(conn, scans.one(conn, sub, scan["id"]), card, i18n.translator(lang(request)))
        return await run_in_threadpool(run)

    @r.post("/api/hm/items/collect/{sid}")
    async def scan_collect(sid: str, request: Request, sub: str = Depends(person)):
        body = await form(request, child=str)
        with own() as conn:
            only = request.state.only       # a child has one collection and need not name it
            to = only if only and "child" not in body else item_id(need(body, "child"), "child")
            scans.collect(conn, src, sub, sid, to, only=only)
            return views.scan_item(conn, scans.one(conn, sub, sid), i18n.translator(lang(request)))

    @r.patch("/api/hm/items/card/{cid}")
    async def card_edit(cid: str, request: Request, sub: str = Depends(person)):
        body = await form(request, language=str, variant=str, count=int)

        def act(conn, id_):
            c = collection.card(conn, id_)
            language = views.code(views.LANGUAGES, body["language"]) if "language" in body else c["language"]
            variant = views.code(views.VARIANTS, body["variant"]) if "variant" in body else c["variant"]
            collection.edit(conn, id_, language, variant, body.get("count", c["count"]), scans.price)
        return change(request, "card", cid, act)

    @r.post("/api/hm/items/move/{cid}")
    async def card_move(cid: str, request: Request, sub: str = Depends(person)):
        to = item_id(need(await form(request, to=str), "to"), "child")
        return change(request, "card", cid, lambda conn, id_: collection.move(conn, id_, to, request.state.only))

    @r.delete("/api/hm/items/card/{cid}")
    def card_delete(cid: str, request: Request, sub: str = Depends(person)):
        return drop(request, "card", cid, collection.remove)

    # --- HMC's search and links ------------------------------------------------------------------

    @r.get("/api/hm/search")
    def app_search(request: Request, q: str = "", limit: str = "20", sub: str = Depends(person)):
        """Contract §11 `search`: the cards in the collections."""
        if not q.strip():
            raise errors.Invalid("q is empty")
        t = i18n.translator(lang(request))
        with own() as conn:
            rows, more = collection.cards(conn, None, q.strip()[:200], None, min(number(limit), 100), request.state.only)
            return {"partial": more is not None, "rows": [
                {"from": {"app": mount.NAME, "uri": collection.uri("card", x["id"]), "label": x["name"]},
                 "snippet": f"{collection.child(conn, x['child'])['name']} · {views.card(conn, x, t)['line']}"[:300]} for x in rows]}

    @r.get("/api/hm/resolve")
    def resolve(request: Request, uri: str = "", sub: str = Depends(person)):
        """Contract §11 `resolve`: an item's name and its page."""
        m = re.fullmatch(rf"hm://{mount.NAME}/([a-z]+)/([\w.:-]{{1,64}})", uri, re.ASCII)
        if m is None:
            raise errors.Invalid(f"not an item of {mount.NAME}")
        kind, id_ = m[1], m[2]
        with own() as conn:
            if kind == "scan":
                label = views.scan(conn, scans.one(conn, sub, id_), i18n.translator(lang(request)))["title"]
            elif kind in ("card", "child"):
                item = one(conn, kind, id_, request)
                label = item.get("title") or item["name"]
            else:
                raise errors.NotFound(f"no such {kind}")
        path = {"scan": f"scans/{id_}", "card": f"cards/{id_}", "child": f"collections?child={id_}"}[kind]
        return {"uri": uri, "label": label, "url": path, "kind": kind}
