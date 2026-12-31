"""In-memory Store for tests and local runs ONLY. EVERYTHING IS LOST ON RESTART.

shortcut: one lock and linear scans, single process; replaced by 이다온's DB.
"""
import copy
import json
import secrets
import threading
import time

from .ports import Gone, KeyConflict, LeaseLost, LoginIdTaken, Owner, StoreFull, TooMany

LEASE_SECONDS = 120
DEADLINE_SECONDS = 600
MAX_ATTEMPTS = 3
BACKOFF = (5, 20)
MAX_ACTIVE = 3
KEEP_SECONDS = 30 * 86400  # members
GUEST_KEEP_SECONDS = 300   # guests: allergies since last use, analyses since they finished
IMAGE_KEEP_SECONDS = 3600
ACTIVE = ("queued", "running")
MAX_GUESTS = 10000


def _locked(method):
    def run(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return run


class MemoryStore:
    def __init__(self, clock=time.time, max_guests=MAX_GUESTS):
        self.clock, self.max_guests = clock, max_guests
        self._lock = threading.RLock()
        self._members = {}    # id -> {login_id, password_hash, consent, birth_date, body}
        self._sessions = {}   # token_hash -> (member_id, expires_at)
        self._allergies = {}  # Owner -> {codes, updated_at, used_at}
        self._guest_count = 0  # guest entries in _allergies
        self._jobs = {}       # id -> job
        self._products = {}

    def _alive(self, owner):
        if owner.type == "member" and owner.id not in self._members:
            raise Gone()

    # members
    @_locked
    def create_member(self, login_id, password_hash, consent, birth_date=None):
        if self.find_member(login_id):
            raise LoginIdTaken()
        member_id = "m_" + secrets.token_urlsafe(16)
        self._members[member_id] = {"login_id": login_id, "password_hash": password_hash,
                                    "consent": {**consent, "at": self.clock()}, "birth_date": birth_date,
                                    "body": {"height_in": None, "weight_lb": None, "shoe_size_us": None}}
        return member_id

    @_locked
    def find_member(self, login_id):
        for member_id, m in self._members.items():
            if m["login_id"].lower() == login_id.lower():  # ids are ASCII (app.LOGIN_ID)
                return member_id, m["password_hash"]
        return None

    @_locked
    def password_hash(self, member_id):
        return (self._members.get(member_id) or {}).get("password_hash")

    @_locked
    def create_session(self, member_id, token_hash, expires_at, password_hash):
        if not password_hash or self.password_hash(member_id) != password_hash:
            raise Gone()
        self._sessions[token_hash] = (member_id, expires_at)

    @_locked
    def find_session(self, token_hash):
        member_id, expires_at = self._sessions.get(token_hash, (None, 0))
        return member_id if expires_at > self.clock() else None

    @_locked
    def change_password(self, member_id, old_hash, new_hash, keep_token_hash):
        if (not old_hash or not new_hash or self.password_hash(member_id) != old_hash
                or self.find_session(keep_token_hash) != member_id):
            raise Gone()
        self._members[member_id]["password_hash"] = new_hash
        self._sessions = {k: v for k, v in self._sessions.items() if v[0] != member_id or k == keep_token_hash}

    @_locked
    def delete_session(self, token_hash):
        self._sessions.pop(token_hash, None)

    @_locked
    def delete_member(self, member_id, password_hash, token_hash):
        if (not password_hash or self.password_hash(member_id) != password_hash
                or self.find_session(token_hash) != member_id):
            raise Gone()
        del self._members[member_id]
        self._sessions = {k: v for k, v in self._sessions.items() if v[0] != member_id}
        mine = lambda o: o.type == "member" and o.id == member_id
        self._allergies = {o: v for o, v in self._allergies.items() if not mine(o)}
        self._jobs = {k: j for k, j in self._jobs.items() if not mine(j["owner"])}

    # body info: kept in the member's record, so withdrawal removes it in the same step
    @_locked
    def get_body(self, member_id):
        self._alive(Owner("member", member_id))
        return dict(self._members[member_id]["body"])

    @_locked
    def put_body(self, member_id, body):
        self._alive(Owner("member", member_id))
        self._members[member_id]["body"] = dict(body)

    # allergies
    def _profile(self, owner):
        p = self._allergies.get(owner)
        if p and owner.type == "guest" and self.clock() - p["used_at"] >= GUEST_KEEP_SECONDS:
            self._drop_guest(owner)
            return None
        return p

    @_locked
    def get_allergies(self, owner):
        p = self._profile(owner)
        return p and {"codes": list(p["codes"]), "updated_at": p["updated_at"]}

    @_locked
    def put_allergies(self, owner, codes):
        self._alive(owner)
        now = self.clock()
        if owner.type == "guest" and owner not in self._allergies:
            # shortcut: a memory-only cap, expired entries leave with purge(); remove it with the real DB
            if self._guest_count >= self.max_guests:
                raise StoreFull()
            self._guest_count += 1
        self._allergies[owner] = {"codes": list(codes), "updated_at": now, "used_at": now}
        return self.get_allergies(owner)

    def _drop_guest(self, owner):
        if self._allergies.pop(owner, None):
            self._guest_count -= 1

    @_locked
    def delete_guest(self, owner):
        """Removing the jobs also makes any late result of a running one fail with LeaseLost."""
        self._drop_guest(owner)
        self.delete_analyses(owner)

    @_locked
    def touch(self, owner):
        p = self._profile(owner)
        if p:
            p["used_at"] = self.clock()

    # jobs
    def _finish(self, job, state, **kw):
        job.update(state=state, finished_at=self.clock(), **kw)
        job["input"]["image"] = None

    def _expire(self):
        now = self.clock()
        for job in self._jobs.values():
            if job["state"] not in ACTIVE:
                continue
            lapsed = job["state"] == "running" and job["lease_until"] <= now
            if now >= job["deadline"] or (lapsed and job["attempts"] >= MAX_ATTEMPTS):
                self._finish(job, "failed", error={"code": "TIMEOUT", "retryable": True})
            elif lapsed:
                job.update(state="queued", lease=None)
        # Here and not only in purge(), so an expired analysis is gone even before the next purge.
        self._jobs = {k: j for k, j in self._jobs.items() if j["state"] in ACTIVE or now - j["finished_at"]
                      < (GUEST_KEEP_SECONDS if j["owner"].type == "guest" else KEEP_SECONDS)}

    @_locked
    def create_analysis(self, owner, inp, snapshot, request_key, content_hash):
        self._alive(owner)
        self._expire()
        mine = [j for j in self._jobs.values() if j["owner"] == owner]
        for job in mine:
            if job["request_key"] == request_key:
                if job["content_hash"] != content_hash:
                    raise KeyConflict()
                return self._copy(job), False
        if sum(j["state"] in ACTIVE for j in mine) >= MAX_ACTIVE:
            raise TooMany()
        now = self.clock()
        job = {"id": "an_" + secrets.token_urlsafe(16), "owner": owner, "input": dict(inp), "snapshot": snapshot,
               "request_key": request_key, "content_hash": content_hash, "state": "queued", "created_at": now,
               "attempts": 0, "available_at": now, "deadline": now + DEADLINE_SECONDS, "lease": None,
               "lease_until": 0, "result": None, "error": None, "finished_at": None, "done": None}
        self._jobs[job["id"]] = job
        return self._copy(job), True

    def _copy(self, job):
        return {**job, "input": dict(job["input"])}

    @_locked
    def lease_next(self):
        self._expire()
        now = self.clock()
        ready = [j for j in self._jobs.values() if j["state"] == "queued" and j["available_at"] <= now]
        if not ready:
            return None
        job = min(ready, key=lambda j: j["created_at"])
        job.update(state="running", attempts=job["attempts"] + 1, lease=secrets.token_hex(16),
                   lease_until=min(now + LEASE_SECONDS, job["deadline"]))
        return self._copy(job)

    def _held(self, job_id, lease):
        self._expire()
        job = self._jobs.get(job_id)
        if not job or job["state"] != "running" or job["lease"] != lease:
            raise LeaseLost()
        return job

    @_locked
    def renew(self, job_id, lease):
        job = self._held(job_id, lease)
        job["lease_until"] = min(self.clock() + LEASE_SECONDS, job["deadline"])

    @_locked
    def complete(self, job_id, lease, result):
        digest = json.dumps(result, sort_keys=True)
        job = self._jobs.get(job_id)
        if job and job["state"] == "completed" and job["done"] == (lease, digest):
            return
        self._finish(self._held(job_id, lease), "completed", result=copy.deepcopy(result), done=(lease, digest))

    @_locked
    def fail(self, job_id, lease, code, retryable):
        job = self._held(job_id, lease)
        if retryable and job["attempts"] < MAX_ATTEMPTS:
            job.update(state="queued", lease=None, available_at=self.clock() + BACKOFF[job["attempts"] - 1])
        else:
            self._finish(job, "failed", error={"code": code, "retryable": retryable})

    @_locked
    def get_analysis(self, owner, analysis_id):
        self._expire()
        job = self._jobs.get(analysis_id)
        return self._copy(job) if job and job["owner"] == owner else None

    @_locked
    def list_analyses(self, owner, limit):
        self._expire()
        since = self.clock() - KEEP_SECONDS  # purge() may not have run yet
        done = [j for j in self._jobs.values()
                if j["owner"] == owner and j["state"] == "completed" and j["finished_at"] > since]
        done.sort(key=lambda j: (j["created_at"], j["id"]), reverse=True)
        return [self._copy(j) for j in done[:limit]]

    @_locked
    def delete_analyses(self, owner):
        self._jobs = {k: j for k, j in self._jobs.items() if j["owner"] != owner}

    # products (file/adapter loaded)
    @_locked
    def put_products(self, products):
        for p in products:
            self._products[p["product_id"]] = copy.deepcopy(p)

    @_locked
    def get_products(self, ids):
        return {i: copy.deepcopy(self._products[i]) for i in ids if i in self._products}

    @_locked
    def purge(self):
        self._expire()
        now = self.clock()
        for job in self._jobs.values():
            if now - job["created_at"] >= IMAGE_KEEP_SECONDS:
                job["input"]["image"] = None
        for owner in list(self._allergies):
            self._profile(owner)
        self._sessions = {k: v for k, v in self._sessions.items() if v[1] > now}

    def ping(self):
        pass
