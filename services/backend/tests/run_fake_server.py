"""Local smoke server with FAKE vision, catalog and recommendation. Never use for real allergy checks.

    python -m services.backend.tests.run_fake_server
"""
import uvicorn

from services.backend.app import Deps, create_app
from services.backend.memory import MemoryStore
from services.backend.tests.fakes import FakeCatalog, FakeReco, FakeVision, product

store = MemoryStore()
store.put_products([product("safe"), product("milky", "Oats, whey powder")])
deps = Deps(store, FakeVision(), FakeCatalog({"https://shop.example.com/viewed": product("viewed", "Flour, whey")}),
            FakeReco(store, ["safe", "milky"]))

if __name__ == "__main__":
    uvicorn.run(create_app(deps, link_hosts=["shop.example.com"]), host="127.0.0.1", port=8765, access_log=False)
