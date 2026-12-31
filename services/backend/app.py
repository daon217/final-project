"""HTTP API of 03_형식.md ch.3.

shortcut: Store calls run on the event loop (the memory store is instant); move to a threadpool with a real DB.
"""
import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException

from . import worker
from .ports import Gone, KeyConflict, LoginIdTaken, Owner, StoreFull, TooMany, Unavailable
from .rules import EVIDENCE_FIELDS, HOST, clean_text, safe_link, usd_price

log = logging.getLogger("coolpick.backend")
logging.getLogger("python_multipart").setLevel(logging.ERROR)  # its warnings quote request bytes

MB = 1024 * 1024
MAX_IMAGE = 2 * MB
MAX_UPLOAD = 3 * MB
MAX_JSON = 64 * 1024
SUBMITS_PER_MINUTE = 6
AUTH_PER_MINUTE = 10
# Password attempts from networks the account has not signed in from: one address is stopped well before the
# account total, so it cannot lock the owner out alone (at most 10 of the 20 can be its own).
ACCOUNT_PER_ADDRESS_MINUTE = 5
ACCOUNT_PER_MINUTE = 20
WITHDRAW_PER_MINUTE = 5
LOGOUTS_PER_MINUTE = 30
ID_CHECKS_PER_MINUTE = 30     # its own bucket: checking ids must not block signup or login
MIN_AGE = 13
TRUST_SECONDS = 7 * 86400
HASH_WORKERS = 2   # password hashing runs on its own threads, never on the shared pool
HASH_PENDING = 8   # running + waiting; above this answer 503 at once
ALLERGIES_PER_MINUTE = 120    # per address
READS_PER_MINUTE = 1200       # per address: screens poll every second and may share one address
MEMBER_READS_PER_MINUTE = 600
MAX_RATE_KEYS = 10000         # per bucket
# Per address. A guest lasts 5 idle minutes, so saving again counts as new. One address cannot fill the memory store
# (10000): keeping a guest alive takes a request every 5 minutes, and the request limits above allow under 8000.
NEW_GUESTS_PER_WINDOW = 300
NEW_GUESTS_WINDOW_SECONDS = 600
SUPPORTED_CACHE_SECONDS = 60
SCRYPT = {"n": 2**13, "r": 8, "p": 10}  # OWASP's lowest-memory (8 MiB) equivalent setting
ORIGIN = re.compile(r"https?://([A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(:[0-9]{1,5})?")
SECURITY_HEADERS = [(b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"), (b"x-frame-options", b"DENY"),
                    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")]
SESSION_SECONDS = 30 * 86400
CONDITIONS = ("new", "used", "unknown")
AVAILABILITIES = ("available", "out_of_stock", "ended", "unknown")
GUEST_KEY = re.compile(r"[A-Za-z0-9_-]{32,128}")
CODE = re.compile(r"[a-z0-9_]{1,64}")
LOGIN_ID = re.compile(r"[A-Za-z0-9]{4,16}")
BIRTH_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")  # fromisoformat alone also takes 20000101
SHOE_SIZE = re.compile(r"[0-9]{1,2}(\.[0-9])?")
BODY_RANGES = {"height_in": (1, 120), "weight_lb": (1, 1500)}
BODY_FIELDS = (*BODY_RANGES, "shoe_size_us")
FIELDS = {"product_name": 500, "ingredients_text": 4000, "page_url": 2048, "selected_domain": 7, "request_key": 180}
PUBLIC_PRODUCT = ("product_id", "name", "domain", "price", "currency", "condition", "availability", "url",
                  "image_url", "price_observed_at")


@dataclass
class Deps:
    store: object
    vision: object = None
    catalog: object = None
    reco: object = None
    heartbeat: float = worker.HEARTBEAT_SECONDS


class ApiError(Exception):
    def __init__(self, status, code, message, retry_after=None):
        super().__init__(code)
        self.status, self.code, self.message, self.retry_after = status, code, message, retry_after


def invalid(message="Invalid input."):
    return ApiError(422, "INVALID_INPUT", message)


def unavailable():
    return ApiError(503, "UNAVAILABLE", "Temporarily unavailable.", 5)


def too_large():
    return ApiError(413, "TOO_LARGE", "Request is too large.")


def auth_required():
    return ApiError(401, "AUTH_REQUIRED", "Sign in again.")


def envelope(data, request, status=200):
    return JSONResponse({"data": data, "request_id": request.scope["request_id"]}, status)


def error_response(e, request_id):
    headers = {"Retry-After": str(e.retry_after)} if e.retry_after else {}
    body = {"error": {"code": e.code, "message": e.message, "retryable": e.status in (429, 503)},
            "request_id": request_id}
    return JSONResponse(body, e.status, headers)


class Guard:
    """Request id, body size limit (before the body is fully read), and a safe 500."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = scope["request_id"] = "req_" + secrets.token_hex(8)
        limit = MAX_UPLOAD if scope["path"] == "/analyses" else MAX_JSON
        read, started = 0, False

        async def limited():
            nonlocal read
            message = await receive()
            read += len(message.get("body", b""))
            if read > limit:
                raise too_large()
            return message

        async def tagged(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            length = dict(scope["headers"]).get(b"content-length", b"")
            if length.isdigit() and int(length) > limit:
                raise too_large()
            await self.app(scope, limited, tagged)
        except Exception as e:
            if isinstance(e, Unavailable):  # a store (DB) or adapter outage on any route; its text stays private
                log.error("request %s unavailable", request_id)
                e = unavailable()
            elif not isinstance(e, ApiError):
                # The type only: exception messages and tracebacks can carry request values.
                log.error("request %s failed: %s", request_id, type(e).__name__)
                e = ApiError(500, "INTERNAL", "Internal error.")
            if not started:
                await error_response(e, request_id)(scope, receive, tagged)


class Headers:
    """Outermost, so CORS preflights get the security headers too."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def tagged(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], *SECURITY_HEADERS]
            await send(message)

        await self.app(scope, receive, tagged if scope["type"] == "http" else send)


def network(request):
    """The client address (IPv6 by /64, which one user holds whole). Never trusts forwarding headers itself."""
    host = request.client.host if request.client else ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if ip.version == 4:
        return str(ip)
    return str(ip.ipv4_mapped) if ip.ipv4_mapped else str(ipaddress.ip_network((int(ip) >> 64 << 64, 64)))


class RateLimit:
    """Fixed windows (one length per bucket), in memory, at most MAX_RATE_KEYS per bucket; constant work per request."""

    def __init__(self):
        self.hits = {}  # bucket -> OrderedDict(hashed key -> [window start, count]), oldest window first

    def check(self, request, bucket, per_window, now, key=None, seconds=60):
        key = sha(network(request) if key is None else key)
        hits = self.hits.setdefault(bucket, OrderedDict())
        while hits and next(iter(hits.values()))[0] <= now - seconds:
            hits.popitem(last=False)
        window = hits.get(key)
        if window is None:
            if len(hits) >= MAX_RATE_KEYS:
                hits.popitem(last=False)
            window = hits[key] = [now, 0]
        if window[1] >= per_window:
            raise ApiError(429, "RATE_LIMITED", "Too many requests.", max(1, int(window[0] + seconds - now)))
        window[1] += 1

    def undo(self, bucket, key):
        hits, key = self.hits.get(bucket, {}), sha(key)
        window = hits.get(key)
        if window:
            window[1] -= 1
            if window[1] <= 0:  # an empty entry must not push real ones out of a full bucket
                del hits[key]


def sha(text):
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def hash_password(password, salt=None, params=None):
    salt, params = salt or secrets.token_bytes(16), params or SCRYPT
    digest = hashlib.scrypt(password.encode("utf-8", "surrogatepass"), salt=salt, **params)
    settings = ",".join(f"{k}={v}" for k, v in params.items())
    return f"scrypt${settings}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def check_password(password, stored):
    _, settings, salt, _ = stored.split("$")
    params = {k: int(v) for k, v in (item.split("=") for item in settings.split(","))}
    return hmac.compare_digest(hash_password(password, base64.b64decode(salt), params), stored)


DUMMY_HASH = hash_password(secrets.token_hex(16))  # unknown ids cost the same as wrong passwords


def iso(seconds):
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


async def read_json(request, fields, optional=()):
    """These fields, maybe the optional ones, nothing else, no duplicates."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Use application/json.")

    def pairs(items):
        if len({k for k, _ in items}) != len(items):
            raise invalid("Duplicate field.")
        return dict(items)

    raw = await request.body()
    try:
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
    except (ValueError, RecursionError):
        raise invalid("Malformed JSON.") from None
    if not isinstance(body, dict) or not set(fields) <= set(body) <= {*fields, *optional}:
        raise invalid("Expected exactly: " + ", ".join(fields))
    return body


def text_of(body, key, low, high):
    value = body[key]
    if not isinstance(value, str) or not low <= len(value) <= high:
        raise invalid("Invalid field: " + key)
    return value


def check_birth_date(value, now):
    """422 for anything but a real past date from 1900 on, 403 under MIN_AGE. UTC days."""
    if value is None:
        return
    try:
        if not (isinstance(value, str) and BIRTH_DATE.fullmatch(value)):
            raise ValueError
        born = date.fromisoformat(value)
    except ValueError:
        raise invalid("Invalid field: birth_date") from None
    today = datetime.fromtimestamp(now, UTC).date()
    if born > today or born.year < 1900:
        raise invalid("Invalid field: birth_date")
    # A 29 February birthday counts from 1 March in common years.
    if today.year - born.year - ((today.month, today.day) < (born.month, born.day)) < MIN_AGE:
        raise ApiError(403, "AGE_RESTRICTED", f"You must be at least {MIN_AGE} to sign up.")


def image_kind_ok(data):
    return (data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"))


def page_url_ok(url):
    try:
        u = urlsplit(url)
        u.port  # raises on a bad port
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.hostname) and "@" not in u.netloc


async def read_submission(request):
    """multipart/form-data -> validated input dict. Empty text fields count as absent."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Use multipart/form-data.")
    inp = {key: None for key in (*FIELDS, "image")}
    async with request.form(max_files=1, max_fields=len(FIELDS) + 1) as form:
        seen = set()
        for key, value in form.multi_items():
            if key in seen or key not in inp:
                raise invalid("Unknown or duplicate field.")
            seen.add(key)
            if key == "image":
                if not isinstance(value, UploadFile):
                    raise invalid("Invalid field: image")
                data = await value.read(MAX_IMAGE + 1)
                if len(data) > MAX_IMAGE:
                    raise too_large()
                if not image_kind_ok(data):
                    raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Use a PNG, JPEG or WebP image.")
                inp["image"] = data
            else:
                if not isinstance(value, str) or len(value) > FIELDS[key]:
                    raise invalid("Invalid field: " + key)
                inp[key] = value.strip() or None
    if inp["selected_domain"] not in (None, "food", "product"):
        raise invalid("Invalid field: selected_domain")
    if inp["page_url"] and not page_url_ok(inp["page_url"]):
        raise invalid("Invalid field: page_url")
    if not inp["request_key"]:
        raise invalid("Invalid field: request_key")
    if not any(inp[k] for k in ("product_name", "ingredients_text", "image", "page_url")):
        raise invalid("Send product_name, ingredients_text, image or page_url.")
    return inp


def show_product(product, hosts):
    """Only well-formed public fields; None when the product cannot be offered at all."""
    if not (product and usd_price(product) and clean_text(product.get("name"), 500)
            and product.get("domain") in ("food", "product", "unknown")):
        return None
    shown = {k: product.get(k) for k in PUBLIC_PRODUCT}
    for key, known in (("condition", CONDITIONS), ("availability", AVAILABILITIES)):
        if shown[key] not in known:  # a tuple, so unhashable junk compares instead of raising
            shown[key] = "unknown"
    if not clean_text(shown["price_observed_at"], 64):
        shown["price_observed_at"] = None
    for key in ("url", "image_url"):
        shown[key] = safe_link(shown[key], hosts)
    return shown


def render(deps, job, hosts, products=None):
    """Price, link and availability are read now; a verdict made on older evidence is dropped."""
    data = {"analysis_id": job["id"], "owner_type": job["owner"].type, "state": job["state"],
            "created_at": iso(job["created_at"]), "product": None, "allergy": None, "alternatives": [],
            "allergy_excluded": None, "error": None}
    if job["state"] == "failed":
        data["error"] = {"code": job["error"]["code"], "message": "Analysis failed. Allergens were not checked.",
                         "retryable": job["error"]["retryable"]}
    if job["state"] != "completed":
        return data
    result, saved = job["result"], job["snapshot"]["saved"]
    if products is None:
        products = deps.store.get_products([a["product_id"] for a in result["alternatives"]])
    for alt in result["alternatives"]:
        product = products.get(alt["product_id"])
        shown = show_product(product, hosts)
        if not shown or alt["evidence"] != {k: product.get(k) for k in EVIDENCE_FIELDS}:
            continue
        data["alternatives"].append({"product": shown, "reason": alt["reason"],
                                     "allergy": {"profile_saved": saved, **alt["allergy"]}})
    data.update(product=result["product"], allergy={"profile_saved": saved, **result["allergy"]},
                allergy_excluded=result["allergy_excluded"])
    return data


def create_app(deps, *, workers=2, cors_origins=(), link_hosts=()):
    cors_origins = [o.strip() for o in cors_origins]
    # .port raises ValueError above 65535
    if not all(ORIGIN.fullmatch(o) and urlsplit(o).port != 0 for o in cors_origins):
        raise ValueError("CORS origins must be exact http(s) origins; '*' is not allowed")
    link_hosts = [h.strip().lower() for h in link_hosts]
    if not all(HOST.fullmatch(h) for h in link_hosts):
        raise ValueError("link hosts must be plain host names such as shop.example.com")

    @asynccontextmanager
    async def lifespan(app):
        stop = threading.Event()
        threads = [threading.Thread(target=worker.run, args=(deps, stop), daemon=True) for _ in range(workers)]
        for t in threads:
            t.start()
        yield
        stop.set()
        for t in threads:
            t.join(timeout=5)
        hashers.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.add_middleware(Guard)
    app.add_middleware(CORSMiddleware, allow_origins=cors_origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "X-Guest-Key", "Content-Type"])
    app.add_middleware(Headers)
    store, limits = deps.store, RateLimit()
    trusted = OrderedDict()  # (member_id, network) that signed in successfully -> when
    hashers = ThreadPoolExecutor(HASH_WORKERS, thread_name_prefix="password")
    hash_slots = threading.BoundedSemaphore(HASH_PENDING)
    refreshing = asyncio.Lock()
    cache = [None, 0.0, 0]   # supported allergens, valid until, failed refreshes

    @app.exception_handler(ApiError)
    async def on_api_error(request, e):
        return error_response(e, request.scope["request_id"])

    @app.exception_handler(HTTPException)
    async def on_http_error(request, e):
        if e.status_code == 400:  # multipart parser errors quote the input; replace them
            return error_response(invalid("Malformed request."), request.scope["request_id"])
        return error_response(ApiError(e.status_code, "NOT_FOUND", "Not found."), request.scope["request_id"])

    def bearer(request):
        """(member Owner, token hash). A bad token is never downgraded to a guest."""
        values = request.headers.getlist("authorization")
        scheme, _, token = values[0].partition(" ") if len(values) == 1 else ("", "", "")
        member_id = store.find_session(sha(token)) if scheme.lower() == "bearer" and token else None
        if not member_id:
            raise auth_required()
        return Owner("member", member_id), sha(token)

    def guest(request):
        values = request.headers.getlist("x-guest-key")
        if len(values) != 1 or not GUEST_KEY.fullmatch(values[0]):
            raise ApiError(401, "GUEST_KEY_REQUIRED", "A valid X-Guest-Key is required.")
        owner = Owner("guest", sha(values[0]))
        store.touch(owner)
        return owner

    def guest_only(request):
        if "authorization" in request.headers:
            raise invalid("Use /me with a signed-in account.")
        return guest(request)

    def anyone(request):
        return bearer(request)[0] if "authorization" in request.headers else guest(request)

    async def supported():
        if deps.reco is None:
            raise unavailable()
        failures = cache[2]
        async with refreshing:  # one refresh at a time; the others use its answer
            if cache[0] is None or store.clock() >= cache[1]:
                if cache[2] != failures:  # it failed while we waited: do not queue up behind a dead service
                    raise unavailable()
                try:
                    cache[0] = set(await run_in_threadpool(deps.reco.supported_allergens))
                except Unavailable:
                    cache[2] += 1
                    raise unavailable() from None
                cache[1] = store.clock() + SUPPORTED_CACHE_SECONDS
            return cache[0]

    async def hashing(function, *args):
        """Password work: a few dedicated threads, a short queue, then 503."""
        if not hash_slots.acquire(blocking=False):
            raise unavailable()
        future = hashers.submit(function, *args)
        future.add_done_callback(lambda _: hash_slots.release())
        return await asyncio.wrap_future(future)

    def limit(request, bucket, per_window, key=None, seconds=60):
        limits.check(request, bucket, per_window, store.clock(), key, seconds)

    async def allergies_view(request, owner, known):
        p = store.get_allergies(owner)
        codes = p["codes"] if p else []
        return envelope({"owner_type": owner.type, "saved": p is not None, "allergies": codes,
                         "unsupported": [c for c in codes if c not in known],
                         "updated_at": iso(p["updated_at"]) if p else None}, request)

    async def save_allergies(request, owner):
        codes = (await read_json(request, ["allergies"]))["allergies"]
        if not isinstance(codes, list) or len(codes) > 50 or not all(
                isinstance(c, str) and CODE.fullmatch(c) for c in codes):
            raise invalid("Invalid field: allergies")
        known = await supported()  # before saving: never store what we cannot report on
        if owner.type == "guest" and store.get_allergies(owner) is None:
            limit(request, "new-guest", NEW_GUESTS_PER_WINDOW, seconds=NEW_GUESTS_WINDOW_SECONDS)
        try:
            store.put_allergies(owner, list(dict.fromkeys(codes)))
        except Gone:
            raise auth_required() from None
        except StoreFull:
            raise unavailable() from None
        return await allergies_view(request, owner, known)

    @app.get("/guest/allergies")
    async def get_guest_allergies(request: Request):
        limit(request, "read", READS_PER_MINUTE)  # the screen's heartbeat: must not use up the saving limit
        owner = guest_only(request)
        return await allergies_view(request, owner, await supported())

    @app.put("/guest/allergies")
    async def put_guest_allergies(request: Request):
        limit(request, "allergies", ALLERGIES_PER_MINUTE)
        return await save_allergies(request, guest_only(request))

    @app.delete("/guest/allergies")
    async def delete_guest_allergies(request: Request):
        limit(request, "allergies", ALLERGIES_PER_MINUTE)
        store.delete_guest(guest_only(request))
        return Response(status_code=204)

    @app.get("/me/allergies")
    async def get_my_allergies(request: Request):
        limit(request, "allergies", ALLERGIES_PER_MINUTE)
        owner = bearer(request)[0]
        return await allergies_view(request, owner, await supported())

    @app.put("/me/allergies")
    async def put_my_allergies(request: Request):
        limit(request, "allergies", ALLERGIES_PER_MINUTE)
        return await save_allergies(request, bearer(request)[0])

    @app.get("/me/body")
    async def get_my_body(request: Request):
        limit(request, "allergies", ALLERGIES_PER_MINUTE)
        owner = bearer(request)[0]
        try:
            return envelope(store.get_body(owner.id), request)
        except Gone:
            raise auth_required() from None

    @app.put("/me/body")
    async def put_my_body(request: Request):
        limit(request, "allergies", ALLERGIES_PER_MINUTE)
        owner = bearer(request)[0]
        body = await read_json(request, BODY_FIELDS)
        for key, (low, high) in BODY_RANGES.items():
            # type(), not isinstance: true is not a number here. NaN and Infinity fail the range.
            if body[key] is not None and not (type(body[key]) in (int, float) and low <= body[key] <= high):
                raise invalid("Invalid field: " + key)
        shoe = body["shoe_size_us"]
        if shoe is not None and not (isinstance(shoe, str) and SHOE_SIZE.fullmatch(shoe)):
            raise invalid("Invalid field: shoe_size_us")
        try:
            store.put_body(owner.id, {k: body[k] for k in BODY_FIELDS})
            return envelope(store.get_body(owner.id), request)
        except Gone:
            raise auth_required() from None

    @app.post("/analyses")
    async def submit(request: Request):
        limit(request, "submit", SUBMITS_PER_MINUTE)
        owner = anyone(request)
        if deps.reco is None:
            raise unavailable()
        inp = await read_submission(request)
        profile = store.get_allergies(owner)
        snapshot = {"saved": profile is not None, "codes": profile["codes"] if profile else []}
        content = {**inp, "image": hashlib.sha256(inp["image"]).hexdigest() if inp["image"] else None}
        content_hash = sha(json.dumps([content, snapshot], sort_keys=True))
        try:
            job, created = store.create_analysis(owner, inp, snapshot, inp["request_key"], content_hash)
        except KeyConflict:
            raise ApiError(409, "REQUEST_KEY_CONFLICT", "request_key was used for different content.") from None
        except TooMany:
            raise ApiError(429, "RATE_LIMITED", "Too many analyses in progress.", 5) from None
        except Gone:
            raise auth_required() from None
        return envelope({"analysis_id": job["id"], "state": job["state"], "status_url": "/analyses/" + job["id"]},
                        request, 202 if created else 200)

    @app.get("/analyses/{analysis_id}")
    async def get_analysis(analysis_id: str, request: Request):
        limit(request, "read", READS_PER_MINUTE)
        owner = anyone(request)
        if owner.type == "member":
            limit(request, "member-read", MEMBER_READS_PER_MINUTE, owner.id)
        job = store.get_analysis(owner, analysis_id)
        if not job:
            raise ApiError(404, "NOT_FOUND", "Not found.")
        return envelope(render(deps, job, link_hosts), request)

    @app.get("/v2/me/analyses")
    async def list_my_analyses(request: Request):
        limit(request, "read", READS_PER_MINUTE)
        owner = bearer(request)[0]
        limit(request, "member-read", MEMBER_READS_PER_MINUTE, owner.id)
        query = request.query_params.multi_items()
        if len(query) > 1 or any(k != "limit" or not re.fullmatch(r"[1-9]|[1-4][0-9]|50", v) for k, v in query):
            raise invalid("Invalid field: limit")
        jobs = store.list_analyses(owner, int(query[0][1]) if query else 20)
        products = store.get_products(list({a["product_id"] for j in jobs for a in j["result"]["alternatives"]}))
        p = store.get_allergies(owner)
        now = (p is not None, set(p["codes"] if p else ()))
        items = []
        for job in jobs:
            data = render(deps, job, link_hosts, products)
            changed = (job["snapshot"]["saved"], set(job["snapshot"]["codes"])) != now
            # A verdict made for other allergies is not offered: the screen asks for a new analysis.
            alternative = None if changed or not data["alternatives"] else data["alternatives"][0]
            items.append({"analysis_id": data["analysis_id"], "created_at": data["created_at"],
                          "product": data["product"], "alternative": alternative, "allergies_changed": changed})
        return envelope(items, request)

    @app.post("/v2/me/data-deletions")
    async def delete_my_data(request: Request):
        limit(request, "allergies", ALLERGIES_PER_MINUTE)
        owner = bearer(request)[0]
        if (await read_json(request, ["scope"]))["scope"] != "history":
            raise invalid("Invalid field: scope")
        store.delete_analyses(owner)
        return Response(status_code=204)

    @app.get("/v2/auth/login-id-availability")
    async def login_id_availability(request: Request):
        limit(request, "id-check", ID_CHECKS_PER_MINUTE)
        query = request.query_params.multi_items()
        if len(query) != 1 or query[0][0] != "login_id" or not LOGIN_ID.fullmatch(query[0][1]):
            raise invalid("Invalid field: login_id")
        return envelope({"available": store.find_member(query[0][1]) is None}, request)  # not a reservation

    @app.post("/v2/auth/signup")
    async def signup(request: Request):
        limit(request, "auth", AUTH_PER_MINUTE)
        body = await read_json(request, ["login_id", "password", "consent_version", "consent_accepted"], ["birth_date"])
        login_id = text_of(body, "login_id", 4, 16)
        if not LOGIN_ID.fullmatch(login_id):
            raise invalid("Invalid field: login_id")
        password = text_of(body, "password", 8, 128)
        version = text_of(body, "consent_version", 1, 64)
        if body["consent_accepted"] is not True:
            raise invalid("Invalid field: consent_accepted")
        birth_date = body.get("birth_date")
        check_birth_date(birth_date, store.clock())
        if store.find_member(login_id):  # before hashing; create_member still refuses a concurrent duplicate
            raise ApiError(409, "LOGIN_ID_TAKEN", "That ID is taken.")
        hashed = await hashing(hash_password, password)
        try:
            member_id = store.create_member(login_id, hashed, {"version": version, "accepted": True}, birth_date)
        except LoginIdTaken:
            raise ApiError(409, "LOGIN_ID_TAKEN", "That ID is taken.") from None
        return envelope({"user_id": member_id}, request, 201)

    @app.post("/v2/auth/login")
    async def login(request: Request):
        limit(request, "auth", AUTH_PER_MINUTE)
        body = await read_json(request, ["login_id", "password"])
        login_id, password = text_of(body, "login_id", 1, 16), text_of(body, "password", 1, 128)
        # Unknown ids take exactly the same path. Counted before hashing, given back on success.
        account, here = login_id.lower(), network(request)
        found = store.find_member(login_id)
        known = bool(found) and trusted.get((found[0], here), 0) > store.clock() - TRUST_SECONDS
        counted = []
        if not known:
            limit(request, "account-address", ACCOUNT_PER_ADDRESS_MINUTE, f"{account} {here}")
            counted.append(("account-address", f"{account} {here}"))
            limit(request, "account", ACCOUNT_PER_MINUTE, account)
            counted.append(("account", account))

        def give_back():
            for bucket, key in counted:
                limits.undo(bucket, key)

        try:
            ok = await hashing(check_password, password, found[1] if found else DUMMY_HASH)
        except ApiError:
            give_back()  # nothing was checked
            raise
        token = secrets.token_urlsafe(32)
        try:
            if not (found and ok):
                raise Gone()
            store.create_session(found[0], sha(token), store.clock() + SESSION_SECONDS, found[1])
        except Gone:
            raise ApiError(401, "INVALID_CREDENTIALS", "Wrong ID or password.") from None
        give_back()
        trusted[found[0], here] = store.clock()
        trusted.move_to_end((found[0], here))
        if len(trusted) > MAX_RATE_KEYS:
            trusted.popitem(last=False)
        return envelope({"token": token}, request)

    @app.post("/v2/auth/logout")
    async def logout(request: Request):
        limit(request, "logout", LOGOUTS_PER_MINUTE)
        store.delete_session(bearer(request)[1])
        return Response(status_code=204)

    def refused(request):
        """401 if the session (or account) vanished meanwhile, else 403: clients treat 401 as "signed out"."""
        bearer(request)
        return ApiError(403, "INVALID_CREDENTIALS", "Wrong password.")

    async def reauth(request, fields):
        """A signed-in request that repeats the password."""
        limit(request, "auth", AUTH_PER_MINUTE)
        owner, token_hash = bearer(request)
        body = await read_json(request, fields)
        return owner, token_hash, body, text_of(body, "current_password", 1, 128)

    async def checked(request, member_id, work):
        """(stored hash, work(stored)). One shared guess limit per member, counting only passwords looked at."""
        # Reserved before the await, so concurrent wrong guesses cannot pass the limit together.
        limit(request, "withdraw", WITHDRAW_PER_MINUTE, member_id)
        try:
            stored = store.password_hash(member_id)
            result = stored and await hashing(work, stored)
        except (ApiError, Unavailable):
            limits.undo("withdraw", member_id)  # busy or store down: nothing was checked
            raise
        if not result:
            raise refused(request)
        return stored, result

    def forget_networks(member_id, keep=None):
        for key in [k for k in trusted if k[0] == member_id and k != keep]:
            del trusted[key]

    @app.patch("/v2/me/password")
    async def change_password(request: Request):
        owner, token_hash, body, current = await reauth(
            request, ["current_password", "new_password", "new_password_confirmation"])
        new = text_of(body, "new_password", 8, 128)
        if body["new_password_confirmation"] != new:
            raise invalid("Invalid field: new_password_confirmation")
        if new == current:
            raise invalid("Invalid field: new_password")
        # One job, so a full queue cannot stop between the check and the new hash.
        stored, hashed = await checked(
            request, owner.id, lambda stored: hash_password(new) if check_password(current, stored) else None)
        try:
            store.change_password(owner.id, stored, hashed, token_hash)
        except Gone:
            raise refused(request) from None
        limits.undo("withdraw", owner.id)
        forget_networks(owner.id, keep=(owner.id, network(request)))
        return Response(status_code=204)

    @app.delete("/me")
    async def delete_me(request: Request):
        owner, token_hash, _, password = await reauth(request, ["current_password"])
        stored, _ = await checked(request, owner.id, lambda stored: check_password(password, stored))
        try:
            store.delete_member(owner.id, stored, token_hash)
        except Gone:
            raise refused(request) from None
        limits.undo("withdraw", owner.id)
        forget_networks(owner.id)
        return Response(status_code=204)

    @app.get("/health")
    async def health(request: Request):
        try:
            store.ping()
        except Exception:
            raise unavailable() from None
        return envelope({"status": "ok"}, request)

    return app
