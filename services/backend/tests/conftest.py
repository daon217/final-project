import pytest

from services.backend import app as api

CHEAP = {"n": 2**4, "r": 8, "p": 1}


@pytest.fixture(autouse=True)
def cheap_password_hashing(monkeypatch):
    """Real hashing takes about 0.4 s. test_12 checks the real parameters."""
    monkeypatch.setattr(api, "SCRYPT", CHEAP)
    monkeypatch.setattr(api, "DUMMY_HASH", api.hash_password("not a real password"))
