"""최종 선별. 입력은 이미 알레르기 검사를 통과한 후보뿐입니다.

- CodeRanker(code_ranker.py): 기본. 검색어 의도(없는·안 짠·많은·싼)와 후보 사실로 고르고 이유를 씀.
- RuleRanker: 유사도 순. 랭커 실패 시 대체·모자란 추천 채우기에 씀.
"""
from __future__ import annotations

from .code_ranker import CodeRanker


class RuleRanker:
    name = "rule"

    def rank(self, profile, query, items, top_k):
        ordered = sorted(items, key=lambda x: -x[1])[:top_k]
        return [(p.product_id, f"검색어와 유사도 {s:.2f}") for p, s in ordered]


def make_ranker(kind: str = "code"):
    if kind in ("code", ""):
        return CodeRanker()
    if kind == "rule":
        return RuleRanker()
    raise ValueError("ranker 는 code | rule")
