"""백엔드가 부르는 추천 함수. 입력·출력 모양은 03_형식.md 2장과 4장이다.

DB 없이 후보 상품(1장 형식의 dict 목록)을 인자로 받는다. 저장소가 정해지면 부르는 쪽이 후보를 읽어 넘긴다.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any, Iterable, Sequence

from .adapters.local import InMemoryVectorIndex
from .allergens import ALLERGENS, CONTAINS, MAY_CONTAIN, UNKNOWN, assess, normalize_code
from .contracts import CollectedProduct, ContractError, SafetyVerdict, UserProfile
from .embedders import HashEmbedder
from .food_types import food_type, is_edible, is_protein_powder, is_unnamed_supplement, names_food
from .medicine import MEDICINE, SUPPLEMENT, SUSPECT, classify, full_label, has_nutrition_facts, is_cosmetic, is_suspect, names_cosmetic
from .pipeline import Recommender
from .product_types import product_type
from .rankers import make_ranker
from .substitutes import alternative_to, is_kind

log = logging.getLogger(__name__)
MAX_ITEMS = 10
_DOMAINS = ("food", "product", "unknown")
_PRODUCT_FIELDS = ("source", "name", "price", "currency", "url", "image_url", "ingredients_raw", "allergen_notice_raw",
                   "cross_contact_raw", "allergens_declared")


def _external(code: str) -> str:
    return "soybean" if code == "soy" else code  # 클라이언트와 공통 형식의 철자


def supported_allergens() -> list[str]:
    return [_external(code) for code in ALLERGENS]


class _Memory:
    """후보 목록만으로 만든 카탈로그. pipeline 이 쓰는 메서드만 있다."""

    def __init__(self, products: Iterable[CollectedProduct]):
        self.items = {p.product_id: p for p in products}

    def get_many(self, ids: Sequence[str]) -> dict[str, CollectedProduct]:
        return {i: self.items[i] for i in ids if i in self.items}

    def all_ids(self) -> list[str]:
        return list(self.items)

    def name_matches(self, words: Sequence[str], limit: int, modifiers: Sequence[str] = ()) -> list[str]:
        low = [w.lower() for w in words]
        return [i for i, p in self.items.items() if any(w in p.name.lower() for w in low)][:limit]


def _to_product(row: dict[str, Any]) -> CollectedProduct:
    data = {k: row.get(k) for k in _PRODUCT_FIELDS}
    availability, name = row.get("availability"), row.get("name") or ""
    # 백엔드는 500자를 넘거나 제어 문자가 든 상품명의 성분표를 complete 로 받지 않는다(rules.catalog_complete)
    readable = len(name) <= 500 and not any(unicodedata.category(c) == "Cc" for c in name)
    return CollectedProduct.from_dict(data | {
        "source_listing_id": f"{row['source_listing_id']}#{row.get('variant_key') or 'default'}",
        "condition": row.get("condition") or "unknown",
        "availability": None if availability == "unknown" else availability,
        # 근거 상태를 모르면(null) 성분표 전체로 보지 않는다
        "evidence_status": (row.get("evidence_status") if readable else None) or "not_reported"})


def _kind(name: str | None, domain: str, texts: tuple[str | None, ...], category: str | None = None) -> str | None:
    """보고 있는 상품과 후보의 종류. category 는 03_형식.md 의 다섯 값이고 더 엄격한 쪽으로만 쓴다."""
    group = category.strip().lower() if isinstance(category, str) else ""
    if domain == "product" and is_cosmetic(name, texts, proven=group == "medicine"):  # 라벨에 Drug Facts 가 있어도 일반 상품이다
        kind = None
    elif group == "medicine":
        return MEDICINE
    else:
        kind = classify(name, texts)
        if kind is None and domain != "product" and is_unnamed_supplement(name):
            return SUPPLEMENT
        if kind is None and is_suspect(name, texts, domain == "product", names_food(name)):
            return SUSPECT
    return SUPPLEMENT if kind is None and group == "supplements" else kind


def _is_food(name: str | None, texts: tuple[str | None, ...]) -> bool:
    """일반 상품으로 왔지만 식품인가."""
    return has_nutrition_facts(texts) or is_edible(name) and not is_cosmetic(name, texts)


def _message(code: str, level: str, status: str, medicine: bool = False) -> str:
    name = _external(code).replace("_", " ")
    if level == CONTAINS:
        return f"Contains {name}."
    if level == MAY_CONTAIN:
        return f"May contain {name}."
    if level != UNKNOWN:
        return f"{name.capitalize()} not detected in the listed ingredients."
    why = "Medicine labels do not have to name food allergens." if medicine else {"complete": "The label does not settle this.", "partial": "We could not read the full ingredient list.",
           "not_applicable": "We did not check allergens for this product."}.get(status, "We found no ingredient list.")
    return f"{why} {name.capitalize()} is not ruled out."


def _block(verdict: SafetyVerdict, unsupported: list[str], status: str, medicine: bool = False) -> dict[str, Any]:
    """2장의 allergy 블록. profile_saved 는 백엔드가 채운다."""
    return {
        "ingredient_status": status, "applied": [_external(c) for c in verdict.levels], "unsupported": unsupported,
        "results": [{"allergen": _external(code), "evidence": level,
                     "basis": [dict(zip(("source", "text"), verdict.basis[code]))] if code in verdict.basis else [],
                     "message": _message(code, level, status, medicine)} for code, level in verdict.levels.items()]}


def _status(verdict: SafetyVerdict, product: CollectedProduct, domain: str, given: str) -> str:
    """부르는 쪽이 계산한 상태(given)보다 덜 조심스러운 상태를 내지 않는다(03_형식.md 2장, 백엔드 rules.ALLOWED_STATUS).
    'not_applicable'은 부르는 쪽이 그렇게 보았고, 일반 상품이고, 성분표·표시·신고가 하나도 없을 때만이다."""
    if given in ("error", "not_found"):
        return given
    label = (product.ingredients_raw, product.ingredients, product.allergen_notice_raw, product.cross_contact_raw, product.allergens_declared)
    return "not_applicable" if given == "not_applicable" and domain == "product" and not any(label) else verdict.ingredient_status


def recommend(query: str, domain: str = "unknown", ingredients_text: str | None = None, ingredients: Sequence[str] = (),
              ingredient_status: str = "not_found", allergen_notice_raw: str | None = None, cross_contact_raw: str | None = None,
              evidence_status: str | None = None, allergens_declared: Sequence[str] | None = None, allergies: Sequence[str] = (),
              *, category: str | None = None, candidates: Iterable[dict[str, Any]] = (), embedder=None) -> dict[str, Any]:
    """보고 있는 상품의 알레르기 판정과 대체 상품. candidates 에 보고 있는 상품은 넣지 않는다.
    category 는 상품 DB 의 분류(Food | Supplements | Medicine | Beauty | General)다. Medicine 이면 활성 성분과 용도를 모두 확인한 화장품 라벨이 있을 때만 약이 아니다. 약과 보충제는 더 엄격한 쪽으로만 가르고, Beauty 는 성분 글이 있는 화장품의 추천에만 쓴다. 모르는 값은 없는 것과 같다.
    약(medicine=True)이면 찾은 알레르기만 경고하고, 비교하지 않으므로 items 는 비고 excluded 는 None 이다."""
    if domain not in _DOMAINS:
        raise ValueError("domain 은 food | product | unknown")
    # 백엔드는 보낸 철자 그대로 applied + unsupported 에 있는지 검사한다. 별칭('soy')도 목록에 없으면 미지원으로 알린다.
    known = set(supported_allergens())
    supported = [normalize_code(a) for a in dict.fromkeys(allergies) if a in known]
    unsupported = [a for a in dict.fromkeys(allergies) if a not in known]
    profile = UserProfile("request", allergens=supported)

    texts = (ingredients_text, "\n".join(ingredients), allergen_notice_raw, cross_contact_raw)
    viewed_kind = _kind(query, domain, texts, category)
    medicine, drug = viewed_kind == MEDICINE, viewed_kind in (MEDICINE, SUSPECT)
    # 화장품은 성분 글이 있어도 일반 상품처럼 추천한다(사용자 결정 2026-12-30). Beauty 로 잘못 분류된 식품은 아니다
    beauty = domain == "product" and viewed_kind is None and (is_cosmetic(query, texts) or isinstance(category, str) and category.strip().lower() == "beauty")
    cosmetic = beauty and not _is_food(query, texts)
    if medicine:  # 우유가 아니라 수산화마그네슘이다
        query = re.sub(r"milk of magnesia", "magnesia", query or "", flags=re.I)
    # 부르는 쪽이 'complete'라고 해도 근거가 'reported'인 식품 원문이 아니면 '감지 안 됨'을 내지 않는다. 약은 9종 표시 의무가 없어 언제나 내지 않고, 약으로 의심되는 상품도 그렇다.
    complete = not drug and domain == "food" and ingredient_status == "complete" and evidence_status == "reported"
    if complete:
        label = full_label(query, viewed_kind, ingredients_text, is_protein_powder(query))
        complete, ingredients_text = label is not None, label or ingredients_text
    viewed = CollectedProduct("viewed", "viewed", query or "", ingredients_raw=ingredients_text, ingredients=list(ingredients) or None,
                              allergen_notice_raw=allergen_notice_raw, cross_contact_raw=cross_contact_raw,
                              allergens_declared=list(allergens_declared or []) or None,
                              evidence_status="reported" if complete else "not_reported")
    # 종류를 모르면 식품일 수 있으므로 상품명도 본다
    verdict = assess(viewed, profile, food=medicine or domain != "product")
    status = _status(verdict, viewed, "unknown" if drug else domain, ingredient_status)  # 약이거나 약일 수 있으면 '확인 대상 아님'이 아니다
    if cosmetic and status == "not_found" and ingredient_status in ("complete", "partial"):  # 글은 읽었지만 성분표로 볼 수 없다(활성 성분만). not_found 면 백엔드가 대안을 숨긴다
        status = "partial"
    result: dict[str, Any] = {"viewed": _block(verdict, unsupported, status, medicine), "items": [],
                              "excluded": None if medicine else {"allergen": 0, "unknown_ingredients": 0}, "domain": domain, "medicine": medicine}
    if medicine:
        return result

    kind = domain
    if kind == "unknown":  # '아몬드 우유 파우치'의 파우치는 액세서리가 아니라 포장이다
        kind = "food" if food_type(query) and not product_type(re.sub("파우치", "", query)) else "product"
    if viewed_kind == SUSPECT and kind == "product":  # 약일 수 있는 상품 대신 일반 상품을 권하지 않는다
        return result
    # 식품을 볼 때 보충제는 다른 종류다('Olive Oil' 과 'Fish Oil Softgels'). 단백질 음료와 가루는 서로 비교한다
    plain_food = kind == "food" and viewed_kind != SUPPLEMENT and food_type(query) not in ("영양식", "건강기능식품")
    goods = kind == "product" and viewed_kind != SUPPLEMENT
    rows: dict[str, tuple[dict[str, Any], CollectedProduct]] = {}
    same_id: dict[str, list[tuple[CollectedProduct, str] | None]] = {}  # 부르는 쪽의 product_id 가 같은 후보와 domain. 읽지 못한 것은 None 이다. 백엔드는 그 ID 하나로 상품을 찾는다
    for row in candidates:
        try:
            if not isinstance(row["product_id"], str) or not row["product_id"]:  # 백엔드는 문자열이 아닌 ID 하나로 분석 전체를 실패로 본다
                raise TypeError("product_id")
            twins = same_id.setdefault(row["product_id"], [])
            twins.append(None)
            product = _to_product(row if row["domain"] != "unknown" else row | {"evidence_status": None})
            texts = (row.get("ingredients_raw"), row.get("allergen_notice_raw"), row.get("cross_contact_raw"))
            row_kind = _kind(row["name"], row["domain"], texts, row.get("category"))
            # 화장품이 식품으로 잘못 왔거나('Coconut Oil Toothpaste'), 보충제나 종류를 모르는 상품('Oreo')을 보고 있으면 내지 않는다
            misplaced = (row["domain"] != "product" or viewed_kind == SUPPLEMENT or domain == "unknown" and not names_cosmetic(query)) and row_kind != SUPPLEMENT and (names_cosmetic(row["name"]) or names_cosmetic(row.get("category")))
            # 일반 상품 옆에는 보충제와 식품 표가 있는 상품을 내지 않는다. 화장품 옆에는 이름이나 분류가 식품인 것도 내지 않는다
            not_goods = goods and (row_kind == SUPPLEMENT or has_nutrition_facts(texts)) or beauty and (str(row.get("category")).strip().lower() == "food" or _is_food(row["name"], texts))
            if row_kind in (MEDICINE, SUSPECT) or misplaced or not_goods or plain_food and row_kind == SUPPLEMENT:  # 비교 대상이 아니라 세지 않는다. 같은 ID 의 다른 행도 추천하지 않는다
                continue
            if row["domain"] == "food":  # 보충제는 표까지 읽어야 전체를 읽은 것이다. 비슷한 상품, 대신 살 상품, 같은 ID 의 행에 모두 적용된다
                label = full_label(row["name"], row_kind, row.get("ingredients_raw"), is_protein_powder(row["name"]))
                product = _to_product(row | ({"evidence_status": None} if label is None else {"ingredients_raw": label}))
            twins[-1] = (product, row["domain"])
            # 대체 상품은 USD 가격이 있는 것만(1장). 종류를 모르는 상품은 식품일 수 있어 식품 쪽에서 확인 불가로 센다.
            if row.get("price") is None or row.get("currency") != "USD":
                continue
            if row["domain"] == kind or (kind == "food" and row["domain"] == "unknown"):
                rows[product.product_id] = (row, product)
        except (ContractError, KeyError, TypeError, AttributeError) as error:  # 잘못된 상품 1건이 분석 전체를 멈추지 않게
            log.warning("형식이 잘못된 후보 1건을 건너뜀: %s", type(error).__name__)
    embedder = embedder or HashEmbedder()  # shortcut: 글자 유사도라 의미 검색이 아님, 모델이 정해지면 embedder 를 넘긴다
    engine = Recommender(_Memory(p for _, p in rows.values()), InMemoryVectorIndex(None, embedder.name), embedder, make_ranker())
    engine.reindex()
    found = engine.recommend(profile, query or "", top_k=max(MAX_ITEMS, len(rows)), candidate_limit=100, domain=kind)

    # 지금 식품에 알레르기가 들어 있으면 비슷한 상품 뒤의 빈 자리를 대신할 종류로 채운다. 성분 검사와 판매 상태 검사는 같다
    instead = alternative_to(query or "") if domain == "food" and CONTAINS in verdict.levels.values() else None
    order: list[str] = []
    seen: set[str] = set()

    def add(product_ids: Iterable[str]) -> None:
        """같은 product_id 는 한 번만, 그 ID 의 후보가 모두 성분 검사와 판매 상태 검사를 통과할 때만 넣는다."""
        for i in product_ids:
            outer = rows[i][0]["product_id"]
            if outer in seen:
                continue
            seen.add(outer)
            twins = same_id[outer]
            if len(twins) > 1:
                # 일반 상품과 식품일 수 있는 행이 섞이면 내지 않는다. 식품으로 검사해 통과해도 백엔드는 일반 상품의 not_detected 를 거부한다(rules.check_block)
                if None in twins or len({row_domain == "product" for _, row_domain in twins}) > 1:
                    continue
                if not all(assess(p, profile, food=kind != "product").safe for p, _ in twins) or len(engine.sellable(profile, [(p, 0.0) for p, _ in twins], len(twins), [])[0]) < len(twins):
                    continue
            order.append(i)

    add(pick.product_id for pick in found.picks)
    if instead and len(order) < MAX_ITEMS:
        others = [p for i, (_, p) in rows.items() if i not in engine.verdicts and is_kind(instead[1], p.name)]
        for p in others:
            engine.verdicts[p.product_id] = assess(p, profile)
        found.excluded.extend(engine.verdicts[p.product_id] for p in others if not engine.verdicts[p.product_id].safe)
        add(p.product_id for p, _ in engine.sellable(profile, [(p, 0.0) for p in others if engine.verdicts[p.product_id].safe], len(rows), [])[0])

    clear = [_external(c).replace("_", " ") for c in supported]
    for product_id in order:
        row, product = rows[product_id]
        v = engine.verdicts[product_id]
        # 적용한 코드가 모두 not_detected 인 상품만 넣는다. 지금 상품도 대체 상품도 일반 상품일 때(03_형식.md 3.4)와 지금 상품이 화장품일 때만 unknown 을 남긴다
        both_products = row["domain"] == "product" and (status == "not_applicable" or cosmetic)
        unchecked = UNKNOWN in v.levels.values()
        if unchecked and not both_products:
            result["excluded"]["unknown_ingredients"] += 1
            continue
        if len(result["items"]) >= MAX_ITEMS:
            break
        reason = f"Alternative to {instead[0]}." if instead and is_kind(instead[1], product.name) else "Similar item in the same category."
        block = _block(v, unsupported, _status(v, product, row["domain"], "not_applicable"))
        if unchecked:
            reason += (" We did not check allergens for this product." if block["ingredient_status"] == "not_applicable"
                       else " Its label does not rule out your allergens.")
        elif clear:
            names = " or ".join(clear) if len(clear) <= 5 else "allergen you selected"  # 백엔드 한도 500자
            reason += f" No {names} detected in its listed ingredients."
        result["items"].append({"product_id": row["product_id"], "reason": reason, "allergy": block})
    for v in found.excluded:
        if v.detected:
            result["excluded"]["allergen"] += 1
        elif UNKNOWN in v.levels.values():
            result["excluded"]["unknown_ingredients"] += 1
    return result
