"""Interfaces from 03_형식.md ch.4. Implementations: adapters/ (adapter), DB (이다온), memory.py (local only)."""
from dataclasses import dataclass, field
from typing import Protocol


class Unavailable(Exception):
    """A dependency failed. Never turned into an empty or 'safe' result."""

    def __init__(self, retryable=True):
        super().__init__("unavailable")
        self.retryable = retryable


class LeaseLost(Exception):
    pass


class KeyConflict(Exception):
    pass


class TooMany(Exception):
    pass


class LoginIdTaken(Exception):
    pass


class StoreFull(Exception):
    """No room for another guest profile. Existing ones are never evicted."""


class Gone(Exception):
    """The member, or the password hash or session the request relied on, changed while it was in flight."""


@dataclass(frozen=True)
class Owner:
    type: str  # "member" | "guest"
    id: str    # member id, or sha256 of the guest key


@dataclass
class VisionReading:
    status: str                      # success | analysis_unavailable
    product_name: str | None = None
    category: str = "unknown"        # food | cosmetic | general_product | unknown
    ingredients: list = field(default_factory=list)
    ingredient_status: str = "partial"  # ignored by the backend: an image is never 'complete' (D5)


@dataclass
class RecoResult:
    viewed: dict       # allergy block without profile_saved
    items: list        # [{product_id, reason, allergy}]
    excluded: dict     # {allergen, unknown_ingredients}; not read when medicine
    domain: str
    medicine: bool     # no default, so an adapter cannot forget it; a drug: warnings only, no alternatives, never not_detected


class Vision(Protocol):
    def read_image(self, image: bytes, product_name: str | None) -> VisionReading: ...


class Catalog(Protocol):
    """Collected data. Products are dicts in the ch.1 shape."""

    def load_products(self, records) -> dict: ...
    def find_by_url(self, url: str) -> dict | None: ...


class Recommender(Protocol):
    def supported_allergens(self) -> list[str]: ...

    def recommend(self, *, query, domain, ingredients_text, ingredients, ingredient_status,
                  allergen_notice_raw, cross_contact_raw, evidence_status, allergens_declared,
                  allergies, category) -> RecoResult: ...  # category: the product DB's, or None


class Store(Protocol):
    def create_member(self, login_id, password_hash, consent, birth_date=None) -> str: ...  # "YYYY-MM-DD"
    def find_member(self, login_id) -> tuple[str, str] | None: ...
    def password_hash(self, member_id) -> str | None: ...
    # The next, change_password and delete_member check and write atomically, else raise Gone (empty hash too).
    def create_session(self, member_id, token_hash, expires_at, password_hash) -> None: ...
    def change_password(self, member_id, old_hash, new_hash, keep_token_hash) -> None: ...
    def find_session(self, token_hash) -> str | None: ...
    def delete_session(self, token_hash) -> None: ...
    def delete_member(self, member_id, password_hash, token_hash) -> None: ...
    # {height_in, weight_lb, shoe_size_us}, all None until saved; numbers as int/float. No member: Gone.
    def get_body(self, member_id) -> dict: ...
    def put_body(self, member_id, body: dict) -> None: ...  # replaces all three; atomic with delete_member
    def get_allergies(self, owner: Owner) -> dict | None: ...
    def put_allergies(self, owner: Owner, codes: list) -> dict: ...
    def delete_guest(self, owner: Owner) -> None: ...  # allergies, analyses and images
    def touch(self, owner: Owner) -> None: ...
    def create_analysis(self, owner, inp, snapshot, request_key, content_hash) -> tuple[dict, bool]: ...
    def lease_next(self) -> dict | None: ...
    def renew(self, job_id, lease) -> None: ...
    def complete(self, job_id, lease, result) -> None: ...
    def fail(self, job_id, lease, code, retryable) -> None: ...
    def get_analysis(self, owner, analysis_id) -> dict | None: ...
    def list_analyses(self, owner, limit) -> list[dict]: ...  # completed, < 30 days, newest (then id) first; members only
    def delete_analyses(self, owner) -> None: ...  # and images; a late complete raises LeaseLost
    def get_products(self, ids) -> dict: ...
    def purge(self) -> None: ...
    def ping(self) -> None: ...
