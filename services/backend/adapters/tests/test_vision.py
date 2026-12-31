"""HttpVision against a fake HTTP server. kkulpick_vision itself is never imported or run."""
import json
import re
import socket
import struct
import threading
import time
from contextlib import contextmanager
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from services.backend import app as api
from services.backend.adapters.products import ProductCatalog
from services.backend.adapters.reco import CatalogRecommender
from services.backend.adapters.tests.fake_db import FakeDb
from services.backend.adapters import vision as vision_module
from services.backend.adapters.vision import HttpVision, _reading, _size, _tiles
from services.backend.memory import MemoryStore
from services.backend.ports import Unavailable
from services.backend.worker import process_one
from services.recommendation import api as api_reco
from services.recommendation import food_types, medicine

TOKEN = "test-token-not-a-real-one"


def png(width=800, height=600):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + b"\x08\x02\0\0\0" + b"0" * 16


class Fake:
    """Answers like the vision service; tests change the attributes."""

    def __init__(self):
        self.code, self.delay, self.headers, self.raw = 200, 0, {}, None
        self.reply = {"status": "success", "product_name": "Choco Bar", "price": 12.99, "currency": "USD",
                      "product_category": "food", "ingredients": ["sugar", "peanuts"]}
        self.requests, self.running, self.most = [], 0, 0

    def fields(self, i=-1):
        headers, body, _ = self.requests[i]
        parts = message_from_bytes(b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n" + body)
        return {p.get_param("name", header="content-disposition"): (p.get_filename(), p.get_payload(decode=True))
                for p in parts.get_payload()}


@contextmanager
def served():
    fake = Fake()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            fake.requests.append((self.headers, body, self.path))
            fake.running += 1
            fake.most = max(fake.most, fake.running)
            time.sleep(fake.delay)
            fake.running -= 1
            raw = fake.raw
            if raw is None:
                sent = fake.fields()["session_id"][1].decode()
                raw = json.dumps({"session_id": sent, **fake.reply}).encode()
            try:
                self.send_response(fake.code)
                for name, value in fake.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except OSError:
                pass  # the client gave up

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield fake, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def vision():
    with served() as (fake, url):
        yield fake, HttpVision(url + "/", TOKEN, timeout=5)


def failure(adapter, image=None):
    with pytest.raises(Unavailable) as e:
        adapter.read_image(image or png(), None)
    return e.value.retryable


def test_sends_only_a_random_id_and_the_photo(vision):
    fake, adapter = vision
    reading = adapter.read_image(png(), "My Secret Product")
    adapter.read_image(png(), None)
    headers, body, path = fake.requests[0]
    assert path == "/api/v1/vision/analyze" and headers["Authorization"] == "Bearer " + TOKEN
    assert set(fake.fields(0)) == {"session_id", "image"} and fake.fields(0)["image"] == ("image", png())
    assert fake.fields(0)["session_id"][1] != fake.fields(1)["session_id"][1]
    assert b"Secret" not in body
    assert (reading.status, reading.product_name, reading.category, reading.ingredients, reading.ingredient_status) == (
        "success", "Choco Bar", "food", ["sugar, peanuts", "sugar peanuts"], "partial")
    assert not hasattr(reading, "price")


@pytest.mark.parametrize("sent, category", [("general_product", "general_product"), ("unknown", "unknown"),
                                            ("cosmetic", "unknown"), (None, "unknown"), (["food"], "unknown")])
def test_category(vision, sent, category):
    fake, adapter = vision
    fake.reply.update(product_category=sent, ingredients=[])  # with ingredients a general product is not believed
    assert adapter.read_image(png(), None).category == category


def test_unreadable_keeps_the_name_and_category(vision):
    fake, adapter = vision
    fake.reply.update(status="analysis_unavailable", ingredients=[])
    reading = adapter.read_image(png(), None)
    assert (reading.status, reading.product_name, reading.category) == ("analysis_unavailable", "Choco Bar", "food")


@pytest.mark.parametrize("change", [
    {"status": "processing"}, {"status": None}, {"ingredients": "sugar"}, {"ingredients": ["sugar", 3]},
    {"ingredients": None}, {"product_name": 5}, {"session_id": "someone-else"},
    pytest.param({"ingredients": ["x" * 70_000]}, id="too-long")])
def test_reply_of_the_wrong_shape_is_a_failure(vision, change):
    fake, adapter = vision
    fake.reply.update(change)
    assert failure(adapter) is False


@pytest.mark.parametrize("raw", [b"<html>", b"[1]", b"", pytest.param(b"[" * 60_000, id="too-deep")])
def test_reply_that_is_not_an_object_is_a_failure(vision, raw):
    fake, adapter = vision
    fake.raw = raw
    assert failure(adapter) is False


@pytest.mark.parametrize("code, retryable", [(401, False), (403, False), (404, False), (429, True), (500, True),
                                             (503, True)])
def test_http_errors(vision, code, retryable, caplog):
    fake, adapter = vision
    fake.code = code
    assert failure(adapter) is retryable
    assert TOKEN not in caplog.text


@pytest.mark.parametrize("code", [400, 413, 415, 422])
def test_photo_vision_cannot_read(vision, code):
    fake, adapter = vision
    fake.code = code
    assert adapter.read_image(png(), None).status == "analysis_unavailable"


def test_redirect_is_not_followed(vision):
    fake, adapter = vision
    with served() as (other, url):
        fake.code, fake.headers = 302, {"Location": url + "/steal"}
        assert failure(adapter) is False
        assert not other.requests


def test_refused_connection_is_retryable():
    with served() as (fake, url):
        pass
    assert failure(HttpVision(url, TOKEN, timeout=5)) is True  # the server is gone


def test_timeout_is_not_retryable():
    with served() as (fake, url):
        fake.delay = 0.5
        assert failure(HttpVision(url, TOKEN, timeout=0.1)) is False


def test_a_photo_that_timed_out_is_sent_once():
    with served() as (fake, url):
        fake.delay = 0.5
        data = analyze(HttpVision(url, TOKEN, timeout=0.1))
        assert data["state"] == "failed" and data["error"]["retryable"] is False
        assert len(fake.requests) == 1


@contextmanager
def trickle(head, then):
    """A server that sends `head` at once and then one byte of `then` every 50 ms."""
    listener = socket.create_server(("127.0.0.1", 0))
    stop = threading.Event()

    def serve():
        try:
            connection = listener.accept()[0]
            connection.recv(65536)
            connection.sendall(head)
            for i in range(len(then)):
                if stop.wait(0.05):
                    break
                connection.sendall(then[i:i + 1])
            connection.close()
        except OSError:
            pass

    threading.Thread(target=serve, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        stop.set()
        listener.close()


@pytest.mark.parametrize("head, then", [(b"", b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 200),
                                        (b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n", b"a" * 200)],
                         ids=["headers", "body"])
def test_the_whole_reply_has_a_deadline(head, then):
    with trickle(head, then) as url:  # every single wait is short; all of it takes 10 s
        adapter = HttpVision(url, TOKEN, timeout=0.3)
        started = time.monotonic()
        assert failure(adapter) is False
        assert time.monotonic() - started < 2


def test_waiting_for_the_lock_is_short(vision, monkeypatch):
    fake, adapter = vision
    monkeypatch.setattr(vision_module, "LOCK_SECONDS", 0.05)
    with adapter._one:
        assert failure(adapter) is True
    assert not fake.requests
    assert adapter.read_image(png(), None).status == "success"


@pytest.mark.parametrize("token", [None, "", "  "])
def test_no_token_sends_nothing(token):
    with served() as (fake, url):
        assert failure(HttpVision(url, token)) is False
        assert not fake.requests


def test_bad_token_is_not_quoted(caplog):
    with served() as (fake, url):
        assert failure(HttpVision(url, "bad\ntoken-value")) is False
        assert "token-value" not in caplog.text and not fake.requests


def test_one_photo_at_a_time(vision):
    fake, adapter = vision
    fake.delay = 0.1
    threads = [threading.Thread(target=adapter.read_image, args=(png(), None)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(fake.requests) == 3 and fake.most == 1


def test_proxy_settings_are_ignored(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    with served() as (fake, url):
        assert HttpVision(url, TOKEN).read_image(png(), None).status == "success"


def jpeg(width, height):
    app0 = b"\xff\xe0\x00\x04ab"
    return b"\xff\xd8" + app0 + b"\xff\xff\xc2\x00\x11\x08" + struct.pack(">HH", height, width) + b"\0" * 10


def webp(chunk, payload):
    return b"RIFF" + b"\0\0\0\0" + b"WEBP" + chunk + b"\0\0\0\0" + payload


def test_size_from_the_header():
    assert _size(png(30, 20)) == (30, 20)
    assert _size(jpeg(30, 20)) == (30, 20)
    assert _size(webp(b"VP8X", b"\0\0\0\0" + (29).to_bytes(3, "little") + (19).to_bytes(3, "little"))) == (30, 20)
    assert _size(webp(b"VP8L", b"\x2f" + (29 | 19 << 14).to_bytes(4, "little"))) == (30, 20)
    assert _size(webp(b"VP8 ", b"\0\0\0\x9d\x01\x2a" + struct.pack("<HH", 30, 20))) == (30, 20)
    for junk in (b"", b"\x89PNG\r\n\x1a\n" + b"0" * 32, b"\xff\xd8\xff", b"RIFF0000WEBPjunk", b"\xff\xd8junk"):
        assert _size(junk) is None, junk


@pytest.mark.parametrize("image", [png(65535, 65535), jpeg(30_000, 30_000), b"\x89PNG\r\n\x1a\n" + b"0" * 32])
def test_oversized_or_unreadable_headers_never_reach_vision(vision, image):
    fake, adapter = vision
    assert adapter.read_image(image, None).status == "analysis_unavailable"
    assert not fake.requests


def test_from_env(monkeypatch):
    monkeypatch.delenv("VISION_SERVICE_URL", raising=False)
    assert HttpVision.from_env() is None
    monkeypatch.setenv("VISION_SERVICE_URL", "http://127.0.0.1:8100")
    monkeypatch.setenv("VISION_SERVICE_TOKEN", TOKEN)
    assert HttpVision.from_env().timeout == 150
    monkeypatch.setenv("VISION_TIMEOUT_SECONDS", "30")
    assert HttpVision.from_env().timeout == 30
    for bad in ("file:///etc/passwd", "http://user:pw@host", "127.0.0.1:8100", "http://vision:8100",
                "http://10.0.0.5:8100", "http://127.0.0.1:0", "http://127.0.0.1:70000", "http://127.0.0.1:81\n00",
                "http://127.0.0.1\\@evil.example"):
        with pytest.raises(ValueError):
            HttpVision(bad, TOKEN)
    for good in ("http://localhost:8100", "http://[::1]:8100", "https://vision.example.com"):
        HttpVision(good, TOKEN)
    for timeout in (float("inf"), float("nan"), 0, -1, 1e300):
        with pytest.raises(ValueError):
            HttpVision("http://127.0.0.1:8100", TOKEN, timeout=timeout)


def analyze(adapter, allergies=("peanut",)):
    """A photo-only analysis through the real backend and recommendation."""
    now = [1_800_000_000.0]
    store = MemoryStore(lambda: now[0])
    catalog = ProductCatalog(FakeDb().connect)
    store.get_products = catalog.get_products
    deps = api.Deps(store=store, vision=adapter, catalog=catalog, reco=CatalogRecommender(catalog))
    client = TestClient(api.create_app(deps, workers=0))
    guest = {"X-Guest-Key": "a" * 40}
    client.put("/guest/allergies", json={"allergies": list(allergies)}, headers=guest)
    r = client.post("/analyses", files=[("request_key", (None, "k1")), ("image", ("me.png", png(), "image/png"))],
                    headers=guest)
    assert r.status_code == 202, r.text
    for _ in range(3):
        process_one(deps)
        now[0] += 60
    return client.get(f"/analyses/{r.json()['data']['analysis_id']}", headers=guest).json()["data"]


def test_photo_to_warning(vision):
    data = analyze(vision[1])
    assert data["state"] == "completed", data["error"]
    assert data["product"] == {"name": "Choco Bar", "domain": "food", "medicine": False}
    assert data["allergy"]["results"][0]["evidence"] == "contains"
    assert data["allergy"]["ingredient_status"] == "partial"


def test_vision_down_fails_the_analysis_retryably(vision):
    fake, adapter = vision
    fake.code = 503
    data = analyze(adapter)
    assert data["state"] == "failed" and data["error"] == {
        "code": "DEPENDENCY_FAILED", "message": "Analysis failed. Allergens were not checked.", "retryable": True}
    assert len(fake.requests) == 3


def general_product(fake, name):
    fake.reply.update(product_name=name, product_category="general_product", ingredients=[])


@pytest.mark.parametrize("name", ["Skippy Peanut Butter", "Peanut Cookies"])
def test_food_taken_for_a_general_product_still_warns(vision, name):
    fake, adapter = vision
    general_product(fake, name)
    assert adapter.read_image(png(), None).category == "unknown"
    data = analyze(adapter)
    assert data["product"]["domain"] == "unknown" and data["allergy"]["ingredient_status"] == "not_found"
    assert data["allergy"]["results"][0]["evidence"] == "contains"


# "Skippy Super Chunk" is a known limit: a brand name alone says nothing.
@pytest.mark.parametrize("name", ["Apple iPhone 15", "LED Desk Lamp", "Coffee Maker", "Skippy Super Chunk", None])
def test_general_products_stay_general(vision, name):
    fake, adapter = vision
    general_product(fake, name)
    assert adapter.read_image(png(), None).category == "general_product"


def test_the_name_we_already_have_counts_too(vision):
    fake, adapter = vision
    general_product(fake, "Skippy Super Chunk")
    assert adapter.read_image(png(), "Peanut Butter").category == "unknown"


def test_cosmetic_words_from_recommendation_are_left_general(vision, monkeypatch):
    fake, adapter = vision
    general_product(fake, "Almond Body Lotion")
    monkeypatch.setattr(food_types, "_BODY_CARE", re.compile("Lotion"), raising=False)
    assert adapter.read_image(png(), None).category == "general_product"


@pytest.mark.parametrize("name", ["Almond Body Lotion", "Coconut Oil Shampoo", "Almond Oil SPF 30 Sunscreen"])
def test_cosmetics_stay_general_with_recos_words(vision, name):
    if not (hasattr(food_types, "_BODY_CARE") and hasattr(medicine, "names_cosmetic")):
        pytest.skip("reco's cosmetic words are not merged yet")
    fake, adapter = vision
    general_product(fake, name)
    assert adapter.read_image(png(), None).category == "general_product"


# --- AD-2: how many pieces vision would read ---

def test_tiles_are_counted_as_vision_cuts_them():
    assert [_tiles(1080, h) for h in (1600, 1601, 3000, 3001)] == [1, 2, 2, 3]
    assert _tiles(1080, 12000) == 9 and _tiles(4000, 3000) == 1 and _tiles(3000, 4000) == 2


@pytest.mark.parametrize("width, height", [(4000, 3000), (3000, 4000), (8000, 6000), (1080, 12000), (1080, 14000)])
def test_photos_and_long_screenshots_are_sent(vision, width, height):
    fake, adapter = vision
    for image in (png(width, height), jpeg(width, height)):
        assert adapter.read_image(image, None).status == "success"


@pytest.mark.parametrize("width, height", [
    (1, 50_000_000), (10, 5_000_000), (50, 1_000_000), (2000, 25_000), (2200, 22_000), (1080, 14_300),
    (16_001, 1000), (1, 16_000), (30_000, 1000)])  # the last: narrow enough after EXIF turns it
def test_pictures_vision_would_cut_into_too_many_pieces_are_not_sent(vision, width, height):
    fake, adapter = vision
    assert adapter.read_image(png(width, height), None).status == "analysis_unavailable"
    assert not fake.requests


# --- AD-3: vision cuts the label into words ---

# Lost before this adapter gets them: vision drops short words, digits, "and"/"of"/"protein" and repeated words.
LOST_IN_VISION = ["half and half", "half & half", "half n half", "dulce de leche", "textured vegetable protein",
                  "sim sim", *(f"e {n}" for n in range(220, 229))]
SPLIT = {
    "milk": ["white chocolate", "white baking chocolate", "half and half", "half & half", "half n half",
             "monterey jack", "pepper jack", "grana padano", "dulce de leche", "tres leches",
             "lactic acid starter culture"],
    "sulfite": ["sulfur dioxide", "sulphur dioxide", *(f"e {n}" for n in range(220, 229))],
    "fish": ["imitation crab", "john dory", "orange roughy", "nuoc mam", "nam pla"],
    "shellfish": ["shell fish", "sea cucumber", "sea urchin", "turban shell", "moreton bay bug"],
    "shrimp": ["sea bob"],
    "wheat": ["bread crumbs", "bread crumb", "cracker meal", "cereal extract"],
    "soybean": ["textured vegetable protein", "bean curd", "glycine max"],
    "sesame": ["sim sim"],
}


def vision_sends(words):
    """What is left of the words after vision's English filter (ocr_engine.extract_and_clean_ingredients), roughly."""
    stop = {"and", "of", "the", "or", "in", "with", "may", "contains", "made", "free", "protein"}
    kept, seen = [], set()
    for word in words:
        word = re.sub(r"[^A-Za-z0-9 -]", " ", word).strip(" -")
        if len(word) >= 3 and not word.isdigit() and word.lower() not in stop | seen:
            seen.add(word.lower())
            kept.append(word)
    return kept


def read(pieces):
    raw = json.dumps({"session_id": "s", "status": "success", "product_category": "food", "ingredients": pieces})
    return _reading(200, raw.encode(), "s").ingredients


def judged(pieces):
    result = api_reco.recommend("Snack", "food", ingredients=read(pieces), ingredient_status="partial",
                                allergies=api_reco.supported_allergens())
    return {r["allergen"]: r["evidence"] for r in result["viewed"]["results"]}, result["medicine"]


@pytest.mark.parametrize("allergen, phrase", [(a, p) for a, phrases in SPLIT.items() for p in phrases])
def test_split_phrases_are_read_again(allergen, phrase):
    assert judged(["sugar", *phrase.split(), "salt"])[0][allergen] == "contains"
    after_filter = judged(vision_sends(["sugar", *phrase.split(), "salt"]))[0][allergen]
    assert after_filter == ("unknown" if phrase in LOST_IN_VISION else "contains")


def test_words_cut_apart_inside_one_word_stay_missed():
    levels = judged(["buck", "wheat"])[0]
    assert levels["wheat"] == "contains" and levels["buckwheat"] == "unknown"


@pytest.mark.parametrize("phrase", ["processed in a facility with peanuts", "may contain peanuts", "peanuts may be present"])
def test_a_cross_contact_phrase_does_not_hide_single_words(phrase):
    levels = judged(["milk", *phrase.split(), "wheat"])[0]
    assert levels["milk"] == "contains" and levels["peanut"] in ("contains", "may_contain")
    assert levels["wheat"] in ("contains", "may_contain")


def test_medicine_labels_are_still_seen_and_food_labels_are_not_medicine():
    assert judged(["Drug", "Facts"])[1] is True
    assert judged(["Active", "ingredient", "Ibuprofen", "200mg"])[1] is True
    for label in (["sugar", "cocoa", "butter", "soy", "lecithin", "vanilla", "salt"],
                  ["water", "citric", "acid", "natural", "flavor", "vitamin", "potassium", "sorbate"],
                  ["enriched", "wheat", "flour", "niacin", "reduced", "iron", "thiamine", "folic", "acid", "oil"]):
        assert judged(label)[1] is False, label


def test_the_end_of_a_long_label_reaches_the_warning(vision):
    fake, adapter = vision
    words = [f"word{i}" for i in range(150)] + ["white", "chocolate", "Contains", "peanuts"]
    fake.reply["ingredients"] = words
    assert len(adapter.read_image(png(), None).ingredients) == 2
    data = analyze(adapter, ["peanut", "milk"])
    assert data["state"] == "completed", data["error"]
    assert {r["allergen"]: r["evidence"] for r in data["allergy"]["results"]} == {"peanut": "contains", "milk": "contains"}


def test_split_phrases_through_the_worker(vision):
    fake, adapter = vision
    fake.reply["ingredients"] = "white chocolate sulfur dioxide imitation crab shell fish bread crumbs bean curd".split()
    data = analyze(adapter, ["milk", "sulfite", "fish", "shellfish", "wheat", "soybean"])
    assert [r["evidence"] for r in data["allergy"]["results"]] == ["contains"] * 6


# --- AD-6 ---

@pytest.mark.parametrize("name", ["Apple Cider", "Apple Pie", "Apple Sauce", "Caramel Apple", "Baked Apple Crisp",
                                  "Dried Apple Rings", "Apple Turnovers"])
def test_apple_food_taken_for_a_general_product(vision, name):
    fake, adapter = vision
    general_product(fake, name)
    assert adapter.read_image(png(), None).category == "unknown"
    assert analyze(adapter, ["apple"])["allergy"]["results"][0]["evidence"] == "contains"


@pytest.mark.parametrize("name", ["Apple iPhone 15", "Apple MacBook Pro", "Apple AirPods"])
def test_apple_the_brand_stays_general(vision, name):
    fake, adapter = vision
    general_product(fake, name)
    assert adapter.read_image(png(), None).category == "general_product"


@pytest.mark.parametrize("name", ["Skippy Peanut Butter", "Desk Lamp", None])
def test_a_general_product_with_ingredients_is_unknown(vision, name):
    fake, adapter = vision
    fake.reply.update(product_name=name, product_category="general_product", ingredients=["sugar"])
    assert adapter.read_image(png(), None).category == "unknown"
