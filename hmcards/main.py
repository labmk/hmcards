"""HMCards' HTTP surface.

Every route except health, the contract document and static files authenticates itself with an
hm-access/1 token, from `Authorization: Bearer` or HMC's `hm_access` cookie. Never move this into the
reverse proxy: a Cloudflare Tunnel delivers WAN traffic on localhost, past Traefik (hmkit
blocks/architecture.md).

It runs only under HMC: the token's `apps` claim says who may open it. The app answers at `/` and at
`/<name>` mounted (HMCARDS_BASE_PATH, hmcards/mount.py); every route is registered under that base. The
card data and the prices are fetched by one thread in this process (hmcards/worker.py).
"""
from __future__ import annotations

import json
import os
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import carried, catalogue, db, errors, eye, hmstate, idempotency, mount, people, reader, recognize, source, sso, sync, views, web
from .worker import Worker

VERSION = web.VERSION   # one reader of the file (web.py), so About and the contract state the same number
CONTRACT = "2.36"
REGRANT = "hm_regrant"


def create_app(data_dir: str | Path | None = None, jwks: dict | None = None, aud: str | None = None,
               base_path: str | None = None, src=None, worker: bool = True, state=None, ai=None) -> FastAPI:
    data_dir = Path(data_dir or os.environ.get("HMCARDS_DATA", "/data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    if jwks is None and os.environ.get("HMCARDS_HMC_JWKS"):
        jwks = json.loads(os.environ["HMCARDS_HMC_JWKS"])
    aud = aud or os.environ.get("HMCARDS_HMC_AUD")
    base = mount.BASE if base_path is None else base_path.rstrip("/")
    if base not in ("", f"/{mount.NAME}"):
        raise SystemExit(f"the base path must be empty or /{mount.NAME}")
    if not jwks or not aud:
        raise SystemExit("HMCARDS_HMC_JWKS and HMCARDS_HMC_AUD are required: HMCards runs only under HMC")
    path = data_dir / "hmcards.db"
    conn = db.connect(path)
    db.migrate(conn)
    carried.install(conn)
    src = src or source.make(f"HMCards/{VERSION}")

    @contextmanager
    def own():
        """A connection of the caller's own (sync.py, web.py, idempotency.py, the worker)."""
        c = db.connect(path)
        try:
            yield c
        finally:
            c.close()

    state = state or hmstate.from_env("HMCARDS", mount.NAME)
    house = people.Household(state)
    sees = eye.Eye(state, ai)
    job = Worker(own, src, data_dir, reader.warm)

    @asynccontextmanager
    async def lifespan(_):
        if worker:
            job.start()
        state.start()
        yield
        state.stop()
        job.stop()

    app = FastAPI(title="HMCards", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.conn, app.state.own, app.state.worker = conn, own, job
    r = APIRouter()

    def person(request: Request) -> str:
        """The signed-in person's `sub`, on every request: no token is 401, a token without an HMCards entry
        in its `apps` claim is refused, and the governor's token (sub "hmc") is no person."""
        tok = sso.token_of(request)
        if not tok:
            raise sso.SignedOut("sign in through HMC")
        verdict, claims = sso.verify(tok, jwks, aud, int(time.time()))
        if verdict != "valid":
            raise sso.SignedOut(f"token {verdict}")
        if claims["sub"] == sso.GOVERNOR_SUB:
            raise HTTPException(403, "the governor's token is not a person's")
        request.state.level = hmstate.level(claims, mount.NAME)   # web reads it: App settings is for admins only
        if request.state.level is None:
            raise Refused()
        request.state.only = house.enter(own, claims["sub"], request.state.level == "admin")
        return claims["sub"]

    class Refused(Exception):
        """A valid token without HMCards in its `apps` claim."""

    @app.exception_handler(Refused)
    async def _refused(request: Request, _e: Refused):
        """Sign in once more, then 403 (hmkit governance.md). The `apps` claim is as old as `hm_access`, so
        a grant made in HMC after it was minted is not in it. A page GET drops the token, sets the one-shot
        `hm_regrant` marker and goes through `/_hmc/login`; refused again with the marker present is the 403,
        so it never loops. The API, a post and a bearer call keep the plain 403."""
        path = request.scope["path"]
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        bearer = request.headers.get("authorization", "")[:7].lower() == "bearer "
        page = (request.method in ("GET", "HEAD") and not path.startswith(f"{base}/api/")
                and "text/html" in request.headers.get("accept", ""))
        if page and not bearer and REGRANT not in request.cookies:
            here = path + ("?" + request.url.query if request.url.query else "")
            resp = RedirectResponse("/_hmc/login?next=" + quote(here, safe="/"), 303)
            resp.set_cookie(REGRANT, "1", max_age=60, path=f"{base}/", httponly=True, secure=secure, samesite="lax")
            resp.delete_cookie("hm_access", path="/", secure=secure, httponly=True, samesite="lax")
            return resp
        resp = JSONResponse({"detail": f"HMC has not given you access to {mount.DISPLAY}"}, status_code=403)
        resp.delete_cookie(REGRANT, path=f"{base}/", secure=secure, httponly=True, samesite="lax")
        return resp

    @app.exception_handler(sso.SignedOut)
    async def _signed_out(request: Request, e: sso.SignedOut):
        """No valid token. A page goes to HMC's sign-in and comes back; everything else is 401. A form post
        gets a page of its own (web.routes' `poster`)."""
        path = request.scope["path"]
        if (not path.startswith(f"{base}/api/") and request.method in ("GET", "HEAD")
                and "text/html" in request.headers.get("accept", "")):
            here = path + ("?" + request.url.query if request.url.query else "")
            return RedirectResponse("/_hmc/login?next=" + quote(here, safe="/"), 303)
        return JSONResponse({"detail": str(e)}, status_code=401)

    def refusal(status: int):
        async def answer(request: Request, e: Exception):
            """The API's refusal; a page catches its own (web.py) and shows it in words."""
            return JSONResponse({"error": str(e)}, status_code=status)
        return answer

    for kind, status in ((errors.NotFound, 404), (errors.Invalid, 400), (errors.Conflict, 409)):
        app.add_exception_handler(kind, refusal(status))

    @r.get("/healthz")
    def healthz():
        with own() as c:
            c.execute("SELECT count(*) FROM child").fetchone()
        return {"ok": True, "version": VERSION}

    @r.get("/.well-known/hm-app.json")
    def contract():
        return {
            "contract": CONTRACT,
            "app": mount.NAME,
            "name": "HMCards",
            "version": VERSION,
            "base_path": base or "/",
            "icon": web.ICON,
            "health": "healthz",
            "managed_by": "hmc",
            "anonymous": False,
            "sso": {"accepts": "hm-access/1"},
            "storage": {"data": "/data"},
            "settings": eye.settings(),
            # The household's picture model, through HMC's gateway (eye.py); the app holds no key.
            "ai": {"purposes": [eye.PURPOSE], "gateway": True},
            "entities": ["scan", "match", "card", "child"],
            "views": "api/hm/views",
            # The collections, carried by the phone (hmcards/carried.py), and the staged photo of a scan.
            "sync": carried.declaration(),
            "search": "api/hm/search",
            "resolve": "api/hm/resolve",
        }

    @r.get("/api/hm/views")
    def views_doc(_: str = Depends(person)):
        return views.doc()

    @r.get("/api/pictures/{row}/{size}")
    def picture(row: int, size: str, _: str = Depends(person)):
        """A card's picture, fetched from the source once and kept (the worker bounds the folder). The
        browser never asks the source itself, so the source never sees who looks at what."""
        if size not in ("low", "high"):
            raise errors.NotFound("no such size")
        with own() as c:
            card = catalogue.one(c, row)
        if card is None or not card["image"]:
            raise errors.NotFound("no picture of this card")
        file = recognize.picture(src, data_dir / "pictures", card["image"], size == "high")
        if file is None:
            raise HTTPException(502, "the picture could not be fetched")
        return FileResponse(file, media_type="image/webp", headers={"Cache-Control": "private, max-age=604800"})

    sync.routes(r, person, own, src, data_dir, sees)

    def caller(request: Request) -> str | None:
        try:
            return person(request)
        except (sso.SignedOut, Refused, HTTPException):
            return None

    app.add_middleware(idempotency.Idempotency, base=base, own=own, person=caller)
    web.routes(r, own, base, person, src, data_dir, sees)
    app.include_router(r, prefix=base)
    app.mount(f"{base}/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    web.headers(app)
    return app
