# CoolPick backend

The API in `03_형식.md`. Run from the repository root (Python 3.13):

    pip install -r services/backend/requirements-dev.txt
    python -m pytest services/backend
    python -m uvicorn services.backend.main:app --host 127.0.0.1 --port 8000 --no-access-log

- **Memory store only: restarting deletes all accounts, allergies and analyses.** Run one process
  (no `--workers`). The DB belongs to 이다온 and implements `ports.Store`.
- No adapters yet (`adapters/` implements `ports.py`), so allergy and analysis requests answer 503.
- Keep `--no-access-log`: uvicorn would log request paths, query strings and client addresses.
- `BACKEND_CORS_ORIGINS`: comma separated browser origins (exact; `*` refuses to start).
- `BACKEND_LINK_HOSTS`: comma separated shop/image hosts (subdomains included). **Empty: every product
  `url`/`image_url` is `null`.**
- Limits left in the memory store: many addresses (two that keep sending requests, or about 17 creating
  300 guests every 10 minutes) can still fill the 10,000 guest profiles, and new guests then get 503 until about
  five minutes after it stops. Remove that cap with the real DB.
  Several addresses guessing one login ID (usually four to keep it up; two can for a moment when the windows
  line up) can make its owner get 429, under a minute at a time, on a network the account has not signed in
  from. One address cannot.
- 50 new guest profiles per address per day: shared addresses (school, office) share it, and **without
  `--forwarded-allow-ips` behind a proxy the whole site gets 50 a day.**
- Behind a proxy, pass `--proxy-headers --forwarded-allow-ips <proxy ip>`, or every user shares one rate limit.
- `python -m services.backend.tests.run_fake_server`: port 8765 with **fake** adapters, for wiring checks only.
