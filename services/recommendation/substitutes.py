"""보고 있는 식품에 사용자의 알레르기가 들어 있을 때 대신 살 종류(사용자 결정 2026-12-29).

여기서는 무엇을 찾을지만 정한다. 찾은 상품도 비슷한 상품과 똑같은 성분 검사(allergens.assess)를 통과해야 한다.
치즈는 두지 않는다: 비건 치즈를 우유 알레르기 사용자에게 추천하지 않기로 했다(02_결정.md).
"""
from __future__ import annotations

import re

from .food_types import is_headed_by

_PLANT = r"(?:oat|rice|soy|almond|cashew|coconut|hemp|pea|flax|macadamia|hazelnut)"
# (화면에 쓸 이름, 보고 있는 식품, 대신 살 종류). 상품명의 마지막 식품 말로 비교한다: 'Milk Chocolate' 는 우유가 아니다
_FOODS = [(label, *(re.compile(rf"(?<![a-z])(?:{p})(?:e?s)?(?![a-z])", re.I) for p in (viewed, instead))) for label, viewed, instead in (
    ("milk", r"(?:butter|soy|oat|almond|coconut)?milk(?: (?:drink|beverage))?|half (?:&|and) half|creamer",
     rf"{_PLANT}[ -]?(?:milk|(?:non-?dairy )?(?:drink|beverage))(?: (?:drink|beverage))?"),
    ("yogurt", r"yogh?urt", rf"{_PLANT}[ -]?(?:milk )?yogh?urt|apple ?sauce"),
    # 견과 버터를 먼저 본다. 그 밖의 '~ butter' 는 우유로 만든 버터가 아니다
    ("nut butter", r"(?:peanut|almond|cashew|hazelnut|walnut|pistachio|pecan|macadamia|nut) butter(?: spread)?", r"(?:sunflower|pumpkin)(?: seed)? butter|(?:almond|cashew|soy ?nut) butter|tahini"),
    ("butter", "".join(rf"(?<!{word} )" for word in "nut seed cookie apple sunflower pumpkin cocoa cacao shea mango body coconut".split()) + "butter", r"(?:coconut|olive|avocado) oil"),
    ("ice cream", r"ice cream", r"sorbet|(?:fruit|juice) (?:bar|pop)|popsicle"),
    ("nuts", r"(?:mixed |cocktail )?nuts|peanuts|almonds|cashews|walnuts|pecans|pistachios|hazelnuts|trail mix",
     r"(?:sunflower|pumpkin) (?:seed|kernel)|pepitas|(?:roasted|crunchy|crispy) (?:chickpea|edamame|broad bean)"),
    ("pasta", r"pasta|spaghetti|penne|macaroni|fettuccine|linguine|rigatoni|fusilli|orzo|noodle",
     r"(?:rice|corn|chickpea|lentil|quinoa|black bean|buckwheat|bean) (?:pasta|spaghetti|penne|macaroni|fettuccine|linguine|rigatoni|fusilli|orzo|rotini|elbow|noodle|vermicelli)"),
    ("bread", r"bread(?! ?crumb)|bagel|bun|(?:flour|wheat) tortilla", r"corn tortilla|(?:brown )?rice cake|corn cake|rice paper"),
    ("flour", r"flour", r"(?:rice|almond|oat|corn|coconut|tapioca|cassava|chickpea|buckwheat|potato) flour"),
    ("soy sauce", r"(?:soy|shoyu|tamari|teriyaki) sauce|tamari|shoyu", r"coconut aminos(?: sauce)?"),
    ("eggs", r"(?<!chocolate )(?<!creme )(?<!candy )eggs|egg white", r"egg (?:replacer|substitute)|apple ?sauce|(?:ground )?flax ?seed(?: meal)?|chia seed"),
    ("mayonnaise", r"mayo(?:nnaise)?", r"hummus|guacamole"),
)]


# 뒤에 오면 그 식품이 아니라 그것으로 만든 다른 음식인 말. shortcut: 자주 보이는 것만 적었다. 잘못 찾는 일이 잦으면 식품 말 뒤에 올 수 있는 말을 정한다
_MADE_INTO = re.compile(r"(?<![a-z])(?:fudge|pudding|toffee|truffle|frosting|latte|duds)s?(?![a-z])", re.I)


def is_kind(pattern: re.Pattern[str], name: str) -> bool:
    return is_headed_by(pattern, name) and not _MADE_INTO.search(name)


def alternative_to(name: str) -> tuple[str, re.Pattern[str]] | None:
    """보고 있는 식품의 (화면에 쓸 이름, 대신할 상품의 이름 규칙). 표에 없으면 None."""
    return next(((label, instead) for label, viewed, instead in _FOODS if is_kind(viewed, name)), None)
