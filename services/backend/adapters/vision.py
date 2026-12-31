"""ports.Vision over HTTP. 이다온's kkulpick_vision runs on its own; one photo goes to POST /api/v1/vision/analyze.

Sent: a random session_id and the photo. Never a user id, allergies or a price, and not the product name either:
vision would answer with that name instead of reading the photo, and classify by it.
The token and the photo are never logged or put in an error.
"""
import json
import logging
import math
import os
import queue
import secrets
import threading
import urllib.error
import urllib.request
from http.client import HTTPException
from urllib.parse import urlsplit

from services.recommendation import api, food_types, medicine
from services.recommendation.product_types import product_type

from ..ports import Unavailable, VisionReading
from ..worker import _name

log = logging.getLogger("coolpick.backend")

PATH = "/api/v1/vision/analyze"
TIMEOUT_SECONDS = 150  # for the whole exchange
LOCK_SECONDS = 10  # then the worker tries again later instead of standing in line
MAX_REPLY = 64 * 1024
# Vision decodes the whole picture: a 2 MiB upload can declare gigabytes of pixels (security 1차 #11).
MAX_PIXELS = 50_000_000
MAX_SIDE = 16_000
MAX_TILES = 10  # vision reads a tall picture in pieces, with no limit of its own (security AD-2)
CATEGORIES = ("food", "general_product", "unknown")
UNREADABLE = (400, 413, 415, 422)  # the photo's fault
# JPEG frame headers, which carry the size (not DHT C4, JPG C8, DAC CC).
SOF = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def _size(data):
    """(width, height) as the file header declares them, or None when it cannot be told (PNG, JPEG, WebP)."""
    def number(start, size, order="big"):
        part = data[start:start + size]
        return int.from_bytes(part, order) if len(part) == size else 0

    width = height = 0
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        width, height = number(16, 4), number(20, 4)
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        if data[12:16] == b"VP8X" and len(data) >= 30:
            width, height = number(24, 3, "little") + 1, number(27, 3, "little") + 1
        elif data[12:16] == b"VP8L" and data[20:21] == b"\x2f" and len(data) >= 25:
            bits = number(21, 4, "little")
            width, height = (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        elif data[12:16] == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            width, height = number(26, 2, "little") & 0x3FFF, number(28, 2, "little") & 0x3FFF
    elif data.startswith(b"\xff\xd8"):
        at = 2
        while at + 4 <= len(data) and data[at] == 0xFF:
            marker = data[at + 1]
            if marker in SOF:
                width, height = number(at + 7, 2), number(at + 5, 2)
                break
            if marker == 0xFF:  # fill byte
                at += 1
            elif marker == 0x01 or 0xD0 <= marker <= 0xD8:  # no length
                at += 2
            else:
                at += 2 + number(at + 2, 2)
    return (width, height) if width and height else None


def _tiles(width, height):
    """How many pieces vision reads: it narrows anything over 2,200 px to 2,000, then cuts 1,600 px tiles every 1,400."""
    if width > 2200:
        height = int(round(height * (2000 / width)))
    return 1 if height <= 1600 else 1 + math.ceil((height - 1600) / 1400)


def _small_enough(data):
    size = _size(data)
    if size is None:
        return False
    width, height = size
    # Both ways round: the decoder turns a JPEG as its EXIF tag says, which the frame header does not show.
    return (width * height <= MAX_PIXELS and max(size) <= MAX_SIDE
            and max(_tiles(width, height), _tiles(height, width)) <= MAX_TILES)


def _names_an_allergen(name):
    """Does the name itself say an allergen is in it? Judged by recommendation; cosmetics are left out (2026-12-29)."""
    name = _name(name)
    if not name:
        return False
    # reco's cosmetic words: six kinds, and lotion/soap/...; both arrive with reco's branch.
    cosmetic = getattr(medicine, "names_cosmetic", None)
    body_care = getattr(food_types, "_BODY_CARE", None)
    if cosmetic and cosmetic(name) or body_care and body_care.search(name):
        return False
    results = api.recommend(name, "unknown", allergies=api.supported_allergens())["viewed"]["results"]
    # 'apple' is also a brand: it does not count on what recommendation knows as a general product ("Apple iPhone").
    goods = product_type(name) is not None
    return any(r["evidence"] in ("contains", "may_contain") and not (goods and r["allergen"] == "apple") for r in results)


def _within(seconds, call):
    """call()'s result or error, TimeoutError when it takes longer in all: urllib's timeout is only per socket wait."""
    done = queue.Queue(1)

    def run():
        try:
            done.put((call(), None))
        except Exception as e:
            done.put((None, e))

    threading.Thread(target=run, daemon=True).start()
    try:
        result, error = done.get(timeout=seconds)
    except queue.Empty:
        raise TimeoutError from None
    if error:
        raise error
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _reading(status, raw, session_id):
    """The reply is not trusted: anything but the agreed shape is a failure, never a partly filled reading."""
    try:
        data = json.loads(raw) if status == 200 and len(raw) <= MAX_REPLY else None
    except (ValueError, RecursionError):
        data = None
    if not (isinstance(data, dict)
            and data.get("session_id") == session_id
            and data.get("status") in ("success", "analysis_unavailable")
            and isinstance(data.get("product_name"), str | None)
            and isinstance(data.get("ingredients"), list)
            and all(isinstance(x, str) for x in data["ingredients"])):
        log.warning("vision reply did not have the expected shape")
        raise Unavailable(retryable=False)
    category = data.get("product_category")
    # Vision cuts a label into words. Recommendation reads each item apart, so it gets the pieces twice: kept apart,
    # and run together for "white chocolate". Two items also stay under the worker's cut at 100 (security AD-3).
    # The kept-apart one goes first: a cross-contact phrase reads on into what follows it.
    pieces = [x.strip() for x in data["ingredients"] if x.strip()]
    # price and currency are dropped. "May contain" items arrive mixed into the ingredients and stay there.
    return VisionReading(data["status"], (data.get("product_name") or "")[:500] or None,
                         category if category in CATEGORIES else "unknown",
                         [", ".join(pieces), " ".join(pieces)] if pieces else [])


class HttpVision:
    def __init__(self, url, token, timeout=TIMEOUT_SECONDS):
        clean = url.isprintable() and not any(c.isspace() or c == "\\" for c in url)
        parts = urlsplit(url)
        if (not clean or parts.scheme not in ("http", "https") or not parts.hostname or parts.port == 0
                or "@" in parts.netloc or parts.query or parts.fragment):
            raise ValueError("VISION_SERVICE_URL must be a plain http(s) address")
        if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("VISION_SERVICE_URL must use https outside this machine")  # token and photo in the clear
        if not 0 < timeout <= 3600:
            raise ValueError("VISION_TIMEOUT_SECONDS must be between 0 and 3600")
        self.url = url.rstrip("/") + PATH
        self.token = (token or "").strip()
        self.timeout = timeout
        self._one = threading.Lock()  # vision reads on the CPU, one photo at a time
        # No proxy (it would see the token and the photo) and no redirect (the token would follow it).
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    @classmethod
    def from_env(cls):
        """None when VISION_SERVICE_URL is not set: image analyses then stay 503."""
        url = os.getenv("VISION_SERVICE_URL", "").strip()
        if not url:
            return None
        return cls(url, os.getenv("VISION_SERVICE_TOKEN"),
                   float(os.getenv("VISION_TIMEOUT_SECONDS") or TIMEOUT_SECONDS))

    def read_image(self, image, product_name):  # product_name is deliberately not sent, only looked at here
        if not self.token:
            log.warning("vision: VISION_SERVICE_TOKEN is not set")
            raise Unavailable(retryable=False)
        if not _small_enough(image):
            return VisionReading("analysis_unavailable")
        session_id = "cp_" + secrets.token_hex(16)
        reply = self._post(session_id, image)
        if reply is None:
            return VisionReading("analysis_unavailable")
        reading = _reading(*reply, session_id)
        # Vision reads no ingredients on what it takes for a general product, and the worker would then not look at
        # the name either: a food taken for one would pass without a warning.
        # Ingredients on a "general product" contradict it: not believed.
        if reading.category == "general_product" and (reading.ingredients or reading.status == "success" and any(
                map(_names_an_allergen, (reading.product_name, product_name)))):
            reading.category = "unknown"
        return reading

    def _post(self, session_id, image):
        """(status, body), or None when vision could not read the photo."""
        boundary = secrets.token_hex(16)
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="session_id"\r\n\r\n{session_id}\r\n'
                f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="image"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode() + image + f"\r\n--{boundary}--\r\n".encode()
        headers = {"Authorization": "Bearer " + self.token,
                   "Content-Type": "multipart/form-data; boundary=" + boundary}

        def send():
            with self._opener.open(urllib.request.Request(self.url, body, headers), timeout=self.timeout) as response:
                return response.status, response.read(MAX_REPLY + 1)

        if not self._one.acquire(timeout=LOCK_SECONDS):
            raise Unavailable(retryable=True)
        try:
            return _within(self.timeout, send)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code in UNREADABLE:
                return None
            log.warning("vision request failed: HTTP %d", e.code)
            raise Unavailable(retryable=e.code >= 500 or e.code in (408, 429)) from None
        except TimeoutError:  # delivered, no answer in time. Vision goes on working on it: never send it again
            log.warning("vision request timed out")
            raise Unavailable(retryable=False) from None
        except (OSError, HTTPException) as e:  # refused, cut off; a URLError while connecting or sending
            log.warning("vision request failed: %s", type(e).__name__)
            raise Unavailable(retryable=True) from None
        except ValueError:  # e.g. a token that cannot be a header; the message would quote it
            log.warning("vision request could not be built")
            raise Unavailable(retryable=False) from None
        finally:
            self._one.release()
