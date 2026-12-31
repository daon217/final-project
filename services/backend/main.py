"""Entry point: python -m uvicorn services.backend.main:app --host 127.0.0.1 --port 8000 --no-access-log

No adapters exist yet, so allergy and analysis requests answer 503. The store is memory only:
RESTARTING THE SERVER DELETES ALL ACCOUNTS, ALLERGIES AND ANALYSES.
"""
import logging
import os

from .app import Deps, create_app
from .memory import MemoryStore

def listed(name):
    return [v.strip() for v in os.getenv(name, "").split(",") if v.strip()]


logging.getLogger("coolpick.backend").warning("memory store: all data is lost on restart")
app = create_app(Deps(store=MemoryStore()), cors_origins=listed("BACKEND_CORS_ORIGINS"),
                 link_hosts=listed("BACKEND_LINK_HOSTS"))
