"""약과 보충제 구분(medicine.py, 사용자 결정 2026-12-29). 상품은 시험용이다."""
import re
import time

import pytest

from services.recommendation import medicine
from services.recommendation.api import _kind, recommend, supported_allergens
from services.recommendation.food_types import food_type, is_protein_powder
from services.recommendation.medicine import _MACROS, _PROTEIN_SOURCE, MEDICINE, SUPPLEMENT, SUSPECT, _states, classify
from services.recommendation.tests.test_api import COOKIES, row

DRUGS = ["Tylenol Extra Strength Caplets", "Ibuprofen Tablets 200 mg", "Pain Reliever & Fever Reducer", "Children's Pain and Fever Liquid", "Aspirin 81mg",  # 진통제
         "Cough Syrup", "Cold & Flu Relief", "DayQuil", "Nighttime Cold Medicine", "Sinus Relief", "24 Hour Allergy Relief", "Allergy Tablets", "Cetirizine",  # 감기약, 알레르기약
         "Antacid Chews", "Acid Reducer", "Stomach Relief Liquid", "Milk of Magnesia", "Gas-X Softgels", "Laxative Tablets",  # 위장약
         "Eye Drops", "Lubricant Eye Drops", "Triple Antibiotic Ointment", "Hydrocortisone Cream", "Anti-Itch Cream",  # 안약, 연고
         "Honey Lemon Cough Drops", "Throat Lozenges", "Medicated Throat Drops", "Menthol Lozenges",  # 약용 사탕
         "Nighttime Sleep Aid", "Vitamin C Cough Drops", "Extra Strength Caplets", "Caffeine Tablets 200 mg",
         "Nighttime Cold Syrup", "Children's Cold Syrup", "Chest Congestion Syrup", "Tussin DM Syrup", "Throat Syrup", "Castor Oil", "Mineral Oil", "Epsom Salt", "Senna Tea", "Mucus Relief",  # 식품 이름처럼 보이는 약
         "Tylenol, Free 2-Day Shipping", "Tylenol Free Shipping", "Children's Tylenol Dye-Free", "Aspirin-Free Pain Reliever", "Sugar-Free Cough Drops", "Cough DM", "Cough-DM Syrup", "Cough & Cold",
         "Baby Gas Drops", "Severe Cold Multi-Symptom", "Fever Reducing Liquid"]  # 어느 쪽인지 애매한 것
SUPPLEMENTS = ["Vitamin D3 Softgels", "Vitamin C Gummies", "Daily Multivitamin", "Omega-3 Fish Oil Softgels", "Cod Liver Oil", "Probiotic Capsules", "Melatonin Gummies 5mg", "Melatonin Sleep Aid",
               "Magnesium Glycinate Capsules 400 mg", "Coconut Oil Softgels 1000 mg", "Turmeric Capsules", "Calcium Chews", "Elderberry Gummies",
               "Joint Support Capsules", "Immune Support Gummies", "Sleep Gummies", "Pre-Workout Fruit Punch", "Kids Multi Gummies", "Magnesium Drink Mix",
               "Coconut Oil 1000 mg", "Flaxseed Oil 1,000 mg", "Apple Cider Vinegar 500 mg", "Turmeric 500 mg", "Garlic 1000mg"]
NEITHER = ["Maple Syrup", "Ginger Chews", "Root Beer", "Dr Pepper", "Pain au Chocolat", "Tablet Candy", "Pain de Campagne", "Cold Brew Coffee", "Cold Pressed Olive Oil", "Allergy-Friendly Cookies",
           "Lemon Drops", "Fever-Tree Tonic Water", "Espresso Capsules", "Vitamin D Whole Milk", "Probiotic Yogurt", "Omega-3 Eggs", "Digestive Biscuits", "Painkiller Cocktail Mix", "Garlic Powder",
           "No Antibiotics Chicken Broth", "Sardines in Fish Oil", "Energy Drink with BCAA", "Peppermint Lozenges Candy", "Flaxseed Oil", "Whey Protein Powder", "Protein Shake", "",
           "Deck the Halls Cookies", "Cranberry Juice 120 mg Vitamin C", "Garlic Salt 590 mg sodium", "Olive Oil 500 ml", "Mineral Water", "Cold Smoked Salmon", "Cutting Board Mineral Oil",
           "Aspirin-Free Tea", "Aspirin Free Tea", "Kids Cough-ee Cake", "Nicotine-Free Gum",
           "Samsung Galaxy Tablet", "Dishwasher Tablets", "Medicine Ball 10 lb", "Pain Relief Heating Pad", "Pill Organizer", "Vicks Humidifier"]


def table(rows, other="Other Ingredients: olive oil, gelatin, glycerin, water."):
    return (f"Supplement Facts\nServing Size: 1 Softgel\nServings Per Container: 90\nAmount Per Serving % Daily Value\nCalories 10\nTotal Fat 1 g 1%\n{rows}\n"
            f"* Percent Daily Values are based on a 2,000 calorie diet.\n† Daily Value not established.\n{other}")


D3 = "Vitamin D3 (as cholecalciferol) 50 mcg (2,000 IU) 250%"


@pytest.mark.parametrize("want,names", [(MEDICINE, DRUGS), (SUPPLEMENT, SUPPLEMENTS), (None, NEITHER)])
def test_names(want, names):
    assert {n: classify(n) for n in names if classify(n) != want} == {}


@pytest.mark.parametrize("name,label,want", [
    ("Elderberry Cough Syrup", "Supplement Facts Serving Size 1 tsp", SUPPLEMENT), ("Vitamin C Gummies", "DRUG FACTS", MEDICINE), ("Relief", "Drug\nFacts", MEDICINE),
    ("Relief", "Active ingredient (in each tablet) Calcium carbonate 500 mg", MEDICINE), ("Relief", "Active ingre-\ndients: zinc", MEDICINE), ("Relief", "<b>Drug</b> Facts", MEDICINE), ("Relief", "Dr\u200bug&nbsp;Facts", MEDICINE), ("Relief", "&#" + "9" * 5000 + "; Drug Facts", MEDICINE),
    ("Zinc", "Supplement Facts. Active ingredients: zinc", MEDICINE),
    ("Store Brand", "Acetaminophen 500 mg, corn starch", MEDICINE), ("Store Brand", "Inactive ingredients: corn starch", MEDICINE), ("Vitamin C", "Inactive ingredients: corn starch", MEDICINE),
    ("Maple Syrup", "Pure maple syrup", None), ("Chocolate", "Sugar, magnesium hydroxide, simethicone", None), ("Pain Relief Heating Pad", "Drug Facts", MEDICINE)])
def test_label_words_win_over_the_name(name, label, want):
    assert classify(name, (label,)) == want == classify(name, (None, label))


def test_category():
    for domain in ("food", "product", "unknown"):
        assert _kind("Store Brand", domain, (), "Medicine") == _kind("Digital Thermometer", domain, (), " medicine ") == MEDICINE
        assert _kind("Granola", domain, (), "Food") is _kind("Granola", domain, (), "Grocery") is _kind("Granola", domain, (), 3) is None


@pytest.mark.parametrize("domain", ["food", "product", "unknown"])
@pytest.mark.parametrize("status", ["complete", "partial", "not_found", "error", "not_applicable"])
@pytest.mark.parametrize("allergies", [[], ["milk", "peanut", "sesame", "nickel"], supported_allergens()])
def test_medicine_only_warns(domain, status, allergies):
    for name in DRUGS:
        for text in (None, "Lactose, salt. May contain peanuts.", "Water, salt"):
            r = recommend(name, domain, text, ingredient_status=status, evidence_status="reported", allergies=allergies, candidates=COOKIES + [row(50, "Cough Syrup", "Water, salt")])
            assert r["medicine"] is True and r["items"] == [] and r["excluded"] is None and r["domain"] == domain
            block = r["viewed"]
            assert block["ingredient_status"] in ("partial", "not_found", "error") and "not_detected" not in {x["evidence"] for x in block["results"]}
            found = {x["allergen"]: x["evidence"] for x in block["results"]}
            if text and "Lactose" in text and allergies:
                assert found["milk"] == "contains" and found["peanut"] == "may_contain" and found["sesame"] == "unknown"
            assert name != "Milk of Magnesia" or text or found.get("milk") in (None, "unknown")


def test_vision_ingredients_and_notices_are_label_text():
    assert recommend("Store Brand", "food", ingredients=["Drug", "Facts", "corn starch"])["medicine"] is True
    assert recommend("Store Brand", "food", allergen_notice_raw="Active ingredient: zinc")["medicine"] is True
    assert recommend(None, "food")["medicine"] is False


def ids(name, rows, allergies=(), domain="food"):
    r = recommend(name, domain, allergies=list(allergies), candidates=rows)
    assert r["medicine"] is False
    return {i["product_id"] for i in r["items"]}, r["excluded"]


@pytest.mark.parametrize("allergies", [[], ["milk"]])
def test_foods_do_not_get_medicine_or_supplements(allergies):
    none = {"allergen": 0, "unknown_ingredients": 0}
    good = "Water, salt"
    assert ids("Maple Syrup", [row(1, "Cough Syrup", good), row(2, "Honey Syrup", good), row(3, "Berry Syrup", "Drug Facts Active ingredient: zinc"), row(4, "Elderberry Syrup", "Supplement Facts"), row(5, "Nighttime Cold Syrup", good)], allergies) == ({"p_2"}, none)
    assert ids("Olive Oil", [row(1, "Fish Oil Softgels", good), row(2, "Cod Liver Oil", good), row(3, "Canola Oil", good), row(4, "Castor Oil", good), row(5, "Flaxseed Oil 1000 mg", good)], allergies) == ({"p_3"}, none)
    assert ids("Gummy Bears", [row(1, "Melatonin Gummies", good), row(2, "Vitamin C Gummies", good), row(3, "Fruit Gummies", good), row(4, "Honey Cough Drops Candy", good)], allergies) == ({"p_3"}, none)
    # 대신 살 상품 경로
    assert ids("Salted Butter", [row(1, "Coconut Oil Softgels", good), row(2, "Olive Oil", good), row(3, "Coconut Oil 1000 mg", good)], ["milk"]) == ({"p_2"}, none)


def test_supplements_are_checked_and_recommended_like_food():
    rows = [row(1, "Vitamin C Gummies", table("Vitamin C (as ascorbic acid) 90 mg 100%", "Other Ingredients: Sugar, sunflower oil, salt")), row(6, "Vitamin D3 Gummies", "Sugar, salt"), row(2, "Vitamin D3 Softgels", "Milk, salt"), row(3, "Vitamin B12 Tablets"), row(4, "Allergy Tablets", "Sugar, salt"), row(5, "Gummy Bears", "Sugar, salt")]
    assert ids("Melatonin Gummies", rows, ["milk"]) == ({"p_1"}, {"allergen": 1, "unknown_ingredients": 2})
    r = recommend("Vitamin C Gummies", "food", table("Vitamin C (as ascorbic acid) 90 mg 100%", "Other Ingredients: Sugar, sunflower oil, salt"), ingredient_status="complete", evidence_status="reported", allergies=["milk"])
    assert r["viewed"]["results"][0]["evidence"] == "not_detected" and r["viewed"]["ingredient_status"] == "complete"
    # 단백질 음료와 가루는 라벨에 Supplement Facts 가 있어도 서로 비교한다. 초콜릿 맛 단백질은 초콜릿이 아니다
    protein = [row(1, "Whey Protein Powder Chocolate", "Supplement Facts"), row(2, "Milk Chocolate", "Sugar")]
    assert ids("Vanilla Protein Shake", protein)[0] == {"p_1"} and ids("Dark Chocolate", protein)[0] == {"p_2"}
    assert food_type("Whey Protein Bar") == "간식바" and food_type("Cough Syrup") == food_type("Fish Oil") == "건강기능식품"


@pytest.mark.parametrize("domain", ["food", "product", "unknown"])
def test_one_medicine_row_blocks_the_whole_product_id(domain):
    pair = [row(1, "Berry Syrup", "Water, salt"), row(2, "Cough Syrup", "Water, salt", product_id="p_1")]
    for rows in (pair, pair[::-1]):
        assert ids("Maple Syrup", rows, domain=domain)[0] == set()
    assert ids("Heating Pad", [row(1, "Pain Relief Cream", domain="product"), row(2, "Electric Heating Pad", domain="product")], domain="product")[0] == {"p_2"}


# --- 보충제는 표와 성분 목록을 둘 다 읽어야 전체다 (FDA Q&A 5판 E.2) ---
ASKED = ["milk", "shellfish", "fish"]


def levels(name, text, allergies=ASKED):
    """지금 보는 상품, 비슷한 상품, 대신 살 상품의 {알레르기: 판정}. 추천된 것은 모두 not_detected 여야 한다."""
    r = recommend(name, "food", text, ingredient_status="complete", evidence_status="reported", allergies=allergies)["viewed"]
    found = {x["allergen"]: x["evidence"] for x in r["results"]}
    for viewed in (name, "Melatonin Gummies", "Farm Whole Milk", "Salted Butter"):
        items = recommend(viewed, "food", allergies=allergies, candidates=[row(1, name, text)])["items"]
        assert not items or set(found.values()) == {"not_detected"}, viewed
    assert (r["ingredient_status"] == "complete") or "not_detected" not in found.values()
    return found


@pytest.mark.parametrize("text", [
    "Cellulose, magnesium stearate, silica", "Olive oil, gelatin, water", "Other ingredients: olive oil, gelatin, water", "Supplement Facts", "Supplement Facts. Other ingredients: olive oil, gelatin",
    "Supplement Facts Serving Size 1 Softgel Other ingredients: olive oil, gelatin", table(""), table("Protein 1 g 2%"), table(D3, ""), table(D3, "Other Ingredients:"), table(D3, "Other Ingredients: None."), table(D3, "Other ingredients none"), table(D3, "Other Ingredients: N/A"),
    table("Glucosamine 500 mg †"), table("Proprietary Blend 500 mg †"), table(D3) + " " * 4000])
def test_supplement_without_a_readable_table_is_unknown(text):
    for name in ("Vitamin D3 Softgels", "Joint Support Capsules", "Joint Support", "Omega Brain Health", "Store Brand Capsules", "Vitamin C 1000 mg Orange"):
        assert set(levels(name, text).values()) == {"unknown"}, name


def test_supplement_with_a_table_is_read():
    for text in (table(D3), table(D3).replace("\n", " "), table(D3, "Ingredients: olive oil, gelatin"), table(D3 + "\nZinc (as zinc gluconate) 11 mg 100%")):
        assert set(levels("Vitamin D3 Softgels", text).values()) == {"not_detected"}, text
    rows = [row(1, "Vitamin D3 Softgels", table(D3)), row(2, "Vitamin C Softgels", "Olive oil, water")]
    assert ids("Melatonin Gummies", rows, ASKED) == ({"p_1"}, {"allergen": 0, "unknown_ingredients": 1}) and ids("Melatonin Gummies", rows)[0] == {"p_1", "p_2"}
    # 표를 읽은 행과 못 읽은 행이 같은 ID 면 추천하지 않는다
    assert ids("Melatonin Gummies", [rows[0], rows[1] | {"product_id": "p_1"}], ASKED)[0] == set()


@pytest.mark.parametrize("word,code", [("whey", "milk"), ("(from milk)", "milk"), ("milk protein 5 g", "milk"), ("sodium caseinate 5 mg", "milk"), ("shrimp", "shellfish"), ("oyster shell", "shellfish"),
                                       ("fish oil 500 mg", "fish"), ("glucosamine 500 mg", None), ("lait", None), ("omega blend 1 g", None)])
def test_no_word_in_the_table_is_lost(word, code):
    text = table(D3)
    for at in (i + 1 for i, c in enumerate(text) if c in " \n"):
        r = recommend("Vitamin D3 Softgels", "food", text[:at] + word + " " + text[at:], ingredient_status="complete", evidence_status="reported", allergies=ASKED)["viewed"]
        found = {x["allergen"]: x["evidence"] for x in r["results"]}
        assert found[code] != "not_detected" if code else "not_detected" not in found.values(), text[:at]


def test_a_cut_table_is_never_complete():
    text = table(D3)
    for end in range(text.index("Other")):
        assert recommend("Vitamin D3 Softgels", "food", text[:end], ingredient_status="complete", evidence_status="reported", allergies=["milk"])["viewed"]["ingredient_status"] != "complete"


def test_supplement_names_without_a_nutrient_or_a_form():
    names = ["Zinc 50 mg", "B Complex", "Collagen Peptides Powder", "Probiotic 50 Billion Apple Flavor", "Hair Skin & Nails", "Super Greens Powder", "Quercetin", "Milk Thistle", "NAC 600 mg", "Kids Immune Support Berry", "Bone Strength", "Men's Multi", "Centrum Silver",
             "High Potency Vitamin C 1000 mg", "High Absorption Magnesium Glycinate", "High Strength Zinc 50 mg", "Low Dose Iron 18 mg", "Vitamin D3 5000 IU in Olive Oil", "Green Tea Extract 500 mg"]
    assert [n for n in names if "not_detected" in levels(n, "Rice flour, salt").values()] == []


@pytest.mark.parametrize("name", ["Peanut Butter Protein Bar", "High Fiber Cereal", "Vitamin Water", "Collagen Bar", "Immune Support Orange Juice", "Heart Healthy Oatmeal", "Vanilla Protein Shake", "Energy Drink", "Peppermint Mints",
                                  "Vitamin D Mushrooms", "Infant Formula with Iron", "Fiber One Bars", "Dark Chocolate Tablets", "Probiotic Kombucha", "Garlic Powder",
                                  "Low Acid Coffee", "Cranberry Juice 120 mg Vitamin C", "Iced Tea 50 mg Caffeine", "Almond Extract"])
def test_plain_foods_need_no_table(name):
    text = "Sugar, salt, magnesium stearate"
    r = recommend(name, "food", text, ingredient_status="complete", evidence_status="reported", allergies=["shellfish"])
    assert r["medicine"] is False and r["viewed"]["ingredient_status"] == ("partial" if name in ("Peanut Butter Protein Bar", "Almond Extract") else "complete")  # 이름의 원료가 성분표에 없는 것은 전부터 partial 이다


def test_protein_powder_must_name_its_protein():
    assert set(levels("Pea Protein Powder", "Pea protein, cocoa, salt").values()) == {"not_detected"}
    for text in ("Cocoa, salt, stevia", "Other ingredients: pea protein, cocoa", "Supplement Facts. Pea protein, cocoa"):
        assert set(levels("Vanilla Protein Powder", text).values()) == {"unknown"}
    # 다른 성분 줄이 있어도 원료를 밝히지 않은 Protein 줄은 읽은 것이 아니다
    scoop = table("Protein 20 g 40%\nCalcium 100 mg 8%", "Other Ingredients: cocoa, salt, stevia.")
    assert set(levels("Vanilla Protein Powder", scoop).values()) == set(levels("Vitamin D3 Softgels", scoop).values()) == {"unknown"}
    assert levels("Vanilla Protein Powder", scoop.replace("Protein 20", "Protein (from whey) 20"))["milk"] == "contains"
    assert set(levels("Vanilla Protein Powder", scoop.replace("Protein 20", "Pea Protein 20")).values()) == {"not_detected"}


@pytest.mark.parametrize("unit", ["cough", "a-", "x free ", "1 ", "5 mg (", "supplement facts x 5 mg ", "protein \n", "serving size 1 ", "total fat 1 g\n", "and a free ", "a and ", "1."])
def test_long_input_stays_fast(unit):
    text = ("Supplement Facts " + unit * 4000)[:3990]
    start = time.perf_counter()
    for name, label in (("Vitamin C Tablets", text), ("Vanilla Protein Powder", (unit * 4000)[:3970] + "; olive oil")):
        recommend(name, "food", label, ingredient_status="complete", evidence_status="reported", allergies=["milk"], candidates=[row(1, unit * 50, label)])
    assert time.perf_counter() - start < 1


# --- security 검사 R-1~R-6 (보고/security_약구분.md) 의 입력 ---
SURE_DRUGS = """Advil Dispenser Box 50 Packets|Tylenol Extra Strength Dispenser Box|Excedrin Migraine Dispenser Pack|Halls Honey Lemon Cough Drops Dispenser|Vicks VapoSteam Liquid for Vaporizers|Biofreeze Roll-On Ball 3 oz
Tylenol Free of Dyes|Advil Free of Gluten|Motrin Free from Artificial Dyes|Benadryl Free of Alcohol|Zyrtec Free of Dyes|Tums Free of Artificial Dyes|Ibuprofen Free of Dyes|Diphenhydramine Free Base|Lidocaine free base
ExLax Maximum Strength Chocolate|PeptoBismol Cherry Liquid|AlkaSeltzer Original|GasX Extra Strength|Ben-Gay Ultra Strength Cream|IcyHot Balm|Day Quil Severe
Iodine Tincture 2%|Povidone-Iodine Solution 10%|Magnesium Citrate Oral Solution|Zinc Oxide Cream 40%
Allegra|Bayer|Prevacid|Tagamet|Zegerid|Coricidin|Dimetapp|Triaminic|Mylicon|Emetrol|Kaopectate|Phazyme|Astepro|Rhinocort|Chlor-Trimeton|Alavert|NasalCrom|Sinex|BC Powder|Pamprin|Bufferin|Anacin|Doan's|Ecotrin|Tiger Balm|Sominex|Nytol|Tinactin|Anbesol
Allegra 24HR Non-Drowsy 180 mg|Bayer Genuine Low Dose 81 mg|Prevacid 24HR 15 mg|Zegerid OTC 20 mg|Emetrol Cherry Liquid|Goody's Extra Strength Headache Powders|Infants' Mylicon Original|Astepro Allergy 24HR Spray|Chlor-Trimeton 4 Hour Allergy
Alavert 24 Hour Orally Disintegrating|Bufferin Coated Tablets|Doan's Extra Strength Backache|Ecotrin Safety Coated 81 mg|Phazyme Maximum Strength 250 mg|Fleet Saline Enema|Sominex Original Formula 25 mg|Nytol QuickCaps 25 mg|Tiger Balm Ultra Strength
Anbesol Maximum Strength Liquid|Clear Eyes Redness Relief|Refresh Tears Lubricant|Plan B One-Step|Levonorgestrel|Opill|Norgestrel|Narcan|Naloxone|Primatene|Epinephrine|Bronkaid|Ephedrine|Differin|Adapalene|Nizoral|Ketoconazole|Desitin|Debrox
Carbamide Peroxide|Betadine|Hibiclens|Chlorhexidine|AZO Urinary Pain Relief|Phenazopyridine|Cimetidine|Azelastine|Docosanol|Butenafine|Tioconazole|Permethrin""".replace("\n", "|").split("|")
SUSPECTS = """Goody's|St. Joseph|Clear Eyes|Refresh|Fleet|Tucks|Plan B|AZO
Zorvex Maximum Strength|Zorvex 24HR|Zorvex Non-Drowsy|Zorvex 25 mg|Zorvex Cherry 25 mg|Zorvex Cherry Liquid|Zorvex Headache|Zorvex Chocolate for Constipation|Children's Zorvex Grape|Zorvex Tablets|Zorvex Oral Suspension|Zorvex Drops|Peppermint Lozenges|Food Grade Mineral Oil""".replace("\n", "|").split("|")
UNTABLED = """Turmeric Gummies|Turmeric Curcumin Gummies|Curcumin Gummies|Ashwagandha Gummies|Beet Root Gummies|Cranberry Gummies|Ginger Gummies|Mushroom Gummies|Lion's Mane Gummies|Valerian Gummies|Berberine Gummies|Sea Moss Gummies|Oregano Oil Drops|Chlorophyll Drops
Viactiv Calcium Chocolate Chews|Calcium + D Chocolate Soft Chews|Collagen Chocolate Powder|Super Greens Chocolate Powder|Vitamin C 1000 mg Honey Lemon|Magnesium Honey Lemon Powder|Vitamin B12 Berry Liquid|Omega-3 Orange Liquid|Creatine Fruit Punch|BCAA Fruit Punch
Vitamin D3 in Olive Oil|L-Glutamine Powder|L-Carnitine Liquid|Beta-Alanine Powder|Taurine Powder|GABA|SAM-e|DHEA|Astaxanthin|Ubiquinol|Psyllium Husk Powder|Spirulina Powder|Moringa Powder|Maca Root Powder|AG1 Athletic Greens|OLLY Sleep|Benefiber Powder|Beano
Lactaid Fast Act""".replace("\n", "|").split("|")
POWDERS = ["Orgain Organic Plant-Based Protein, Creamy Chocolate Fudge", "Vega Sport Premium Protein, Mocha", "Garden of Life Raw Organic Protein", "Pea Protein", "Hemp Protein", "Brown Rice Protein", "Bone Broth Protein", "Vegan Protein", "Plant Protein", "Protein Blend",
           "Meal Replacement Powder", "Quest Protein Powder, Oatmeal Chocolate Chip", "Optimum Nutrition Gold Standard 100% Whey Protein Powder, Chocolate Mint Chip", "Optimum Nutrition Whey Protein Powder, Chocolate Brownie", "Ghost Whey Protein Powder, Chips Ahoy",
           "Dymatize ISO100 Whey Protein Isolate, Fruity Pebbles Cereal", "Protein Powder Drink Mix", "Vanilla Protein Powder"]
PLAIN = """Halls Original Beer Cheese|Painkiller Mocktail|Sinus Clearing Horseradish|Pain au Chocolat|Cold Brew Coffee|Allergy-Friendly Granola|Fever-Tree Ginger Beer|Throat Coat Herbal Tea|Flu Fighter Ginger Shot|Painkiller Cocktail Mix|Ground Coffee|Ginger Chews|Ginger Candy
Clover Honey|Turmeric Powder|Ground Turmeric|Dried Cranberries|Cranberry Juice Cocktail|Lemon Drops|Peppermint Candy|Liquid Egg Whites|Liquid Smoke|Liquid Aminos|Cooking Spray|Baking Powder|Food Coloring Drops|Fast Acting Instant Yeast|24 Hour Fermented Sourdough Bread
Kids Cereal|Infant Cereal|Greek Yogurt High Protein|High Protein Pasta|Whey Protein Bar|Plant Protein Pasta|Textured Vegetable Protein|Granola 12g Protein|Iced Tea 50 mg Caffeine|All Purpose Flour|Chlorophyll Water|Taurine Energy Drink|Lactaid Whole Milk|Calcium Fortified Chocolate Milk""".replace("\n", "|").split("|")
GOODS = ["Extra Strength Glue", "Maximum Strength Duct Tape", "24 Hour Deodorant", "Refresh Rate Monitor", "Fleet Truck Toy", "Vicks Humidifier", "Pain Relief Heating Pad", "Dishwasher Tablets 60 Count", "Hand Cream", "Clear Eyes Glasses", "Headache Relief Cap", "Back Pain Relief Cushion", "Lice Comb", "Cream Bar Stool", "Pink Eye Shadow Palette"]
LOOKED_AT = ["Milk Chocolate", "Cherry Syrup", "Gummy Bears", "Vanilla Protein Powder", "Vitamin C Gummies", "Farm Whole Milk", "Salted Butter", "Hand Cream", "Room Vaporizer", "Dispenser Box"]


def test_report_names():
    assert {n: classify(n) for n in SURE_DRUGS if classify(n) != MEDICINE} == {}
    assert {n: _kind(n, "food", ()) for n in SUSPECTS if _kind(n, "food", ()) != SUSPECT} == {}
    assert {n: _kind(n, "food", ()) for n in UNTABLED if _kind(n, "food", ()) != SUPPLEMENT} == {}
    assert {n: _kind(n, "food", ()) for n in PLAIN if _kind(n, "food", ()) is not None} == {} == {n: _kind(n, "product", ()) for n in GOODS if _kind(n, "product", ()) is not None}


@pytest.mark.parametrize("allergies", [[], ASKED])
def test_sure_and_suspected_drugs_are_never_recommended(allergies):
    for domain in ("food", "product", "unknown"):
        rows = [row(i, n, "Water, salt", domain=domain) for i, n in enumerate(SURE_DRUGS + (SUSPECTS if domain != "product" else SUSPECTS[:8]))]
        for viewed in LOOKED_AT:
            assert recommend(viewed, domain, allergies=allergies, candidates=rows)["items"] == [], (viewed, domain)


def test_packaging_words_do_not_hide_a_brand():
    names = ["Pepto Bismol Original 8 oz, Case of 12", "Tums Assorted Fruit, Case of 12", "Aleve Easy Open Arthritis Cap 100 Count", "Nix Lice Treatment with Comb", "Allergy Relief Tablets, Case of 12"]
    assert {n: classify(n) for n in names if classify(n) != MEDICINE} == {}
    assert {n for n in SUSPECTS[:8] + ["Zorvex Lice Treatment with Comb"] if _kind(n, "product", ()) != SUSPECT} == set()


def test_suspected_drugs_are_not_medicine_and_not_cleared():
    for name in SUSPECTS:
        r = recommend(name, "food", "Milk, water, salt", ingredient_status="complete", evidence_status="reported", allergies=["milk", "egg"], candidates=COOKIES)
        assert r["medicine"] is False and r["excluded"] is not None and r["viewed"]["ingredient_status"] == "partial"
        assert {x["allergen"]: x["evidence"] for x in r["viewed"]["results"]} == {"milk": "contains", "egg": "unknown"}
    # 의심되는 행과 같은 ID 의 행도 추천하지 않는다
    assert ids("Cherry Syrup", [row(1, "Maple Syrup", "Water, salt"), row(2, "Zorvex Cherry Liquid", "Water, salt", product_id="p_1")])[0] == set()


def test_supplements_without_a_table_never_reach_foods():
    for text in ("Rice flour, water, salt", "Sugar, pectin, water, salt"):
        for name in UNTABLED:
            assert set(levels(name, text).values()) == {"unknown"}, name
        for viewed in ("Gummy Bears", "Milk Chocolate"):
            assert recommend(viewed, "food", candidates=[row(i, n, text) for i, n in enumerate(UNTABLED)])["items"] == []


def test_protein_powders_must_name_their_source():
    calcium = "Supplement Facts\nServing Size: 1 Scoop (30 g)\nCalories 120\nCalcium 100 mg 8%\nIron 2 mg 11%\nOther Ingredients: cocoa, water, salt."
    for name in POWDERS:
        for text in ("Cocoa, water, salt", "Protein, cocoa, water, salt", calcium):
            assert "not_detected" not in levels(name, text).values(), (name, text)
            assert recommend("Vanilla Protein Shake", "food", allergies=["milk"], candidates=[row(1, name, text)])["items"] == [], name
        assert levels(name, "Pea protein, cocoa, water, salt")["milk"] == ("contains" if "Whey" in name else "not_detected"), name


@pytest.mark.parametrize("name,text", [
    ("Fiber Gummies", "Supplement Facts\nServing Size: 2 Gummies\nCalories 15\nTotal Carbohydrates 4 g 1%\nDietary Fiber 3 g 11%\nVitamin C 10 mg 11%\nOther Ingredients: sugar, water, salt."),
    ("Vitamin E Softgels", "Supplement Facts\nServing Size: 1 Softgel\nTotal Fat 1 g 1%\nVitamin E 15 mg 100%\nOther Ingredients: gelatin, glycerin, water."),
    ("Vitamin E Softgels", "Supplement Facts\nServing Size: 1 Softgel\nCholesterol 5 mg 2%\nVitamin E 15 mg 100%\nOther Ingredients: olive oil, gelatin, water.")])
def test_a_nutrition_row_needs_its_source(name, text):
    assert set(levels(name, text, ["milk", "fish", "wheat"]).values()) == {"unknown"}
    zero = text.replace("Dietary Fiber 3 g 11%", "Dietary Fiber 0 g 0%").replace("Total Fat 1 g 1%", "Total Fat 0 g 0%").replace("Cholesterol 5 mg 2%", "Cholesterol 0 mg 0%")
    assert set(levels(name, zero, ["milk", "fish"]).values()) == {"not_detected"}


def test_a_drug_with_a_supplement_table_is_medicine():
    for name, text in (("Tylenol Extra Strength", "Supplement Facts\nVitamin C 90 mg 100%\nOther Ingredients: water, salt"), ("Store Brand", "Supplement Facts\nIbuprofen 200 mg\nOther Ingredients: water, salt"), ("Ibuprofen Tablets", "Supplement Facts")):
        assert recommend(name, "food", text, ingredient_status="complete", evidence_status="reported", allergies=["milk"])["medicine"] is True
    assert classify("Fish Oil Softgels", ("Supplement Facts Fish Oil 1000 mg. Ask a doctor before use if you take aspirin or other blood thinners.",)) == SUPPLEMENT


@pytest.mark.parametrize("text", ["Active lngredient: simethicone 125 mg", "Active Ingredlents: calcium carbonate 500 mg", "Druq Facts", "Drug Fact5", "Purpose: Pain reliever\nUses: temporarily relieves minor aches", "Purpose Antacid Uses relieves heartburn"])
def test_misread_drug_labels(text):
    assert classify("Store Brand", (text,)) == MEDICINE
    assert classify("All Purpose Flour", ("Enriched wheat flour. Uses: baking",)) is None and classify("Yogurt", ("Milk, active cultures. Ingredients: milk",)) is None


# 처음 보는 이름으로 잰 시험(보고/reco.md)에서 샌 것
def test_names_missed_by_the_blind_measurements():
    drugs = ["Percogesic Backache", "Lanacane Maximum Strength", "Nix Lice Killing Creme Rinse", "Diurex Water Pills", "Similasan Pink Eye Relief", "Nauzene Chewables Wild Cherry", "Fisherman's Friend Original", "Blink Tears", "Kirkland Signature AllerClear"]
    unlisted = ["Zorvex Backache", "Zorvex Maximum Strength", "Zorvex Lice Killing Rinse", "Zorvex Water Pills", "Zorvex Pink Eye Relief", "Zorvex Pinworm Medicine", "Zorvex Rubbing Alcohol"]
    for domain in ("food", "product"):
        assert {n for n in drugs + unlisted if _kind(n, domain, ()) not in (MEDICINE, SUSPECT)} == set(), domain
    supplements = ["Solgar Gentle Iron", "Country Life Zinc Picolinate", "Tongkat Ali Extract", "Liquid I.V. Hydration Multiplier Lemon Lime", "FreshCap Reishi Mushroom Extract", "Balance of Nature Fruits", "Carlson Elite Omega Lemon", "One A Day Women's 50+"]
    assert {n for n in supplements if _kind(n, "food", ()) != SUPPLEMENT} == set()
    foods = ["Ocean Spray Craisins", "Pam Original Spray", "Pure Vanilla Extract", "Garden of Life Protein Bar", "Omega-3 Eggs", "Malt Extract", "Mushroom Soup"]
    assert {n for n in foods if _kind(n, "food", ()) is not None} == set()


def test_supplement_category():
    assert _kind("Zorvex", "product", (), "Supplements") == _kind("Zorvex", "food", (), "supplements") == SUPPLEMENT


# --- security 재검사 RR-1~RR-4 (2026-12-29) ---
RR_LABELS = {"Aurophen Anti-Gas": "Anti-gas. Simethicone 125 mg, croscarmellose sodium, povidone, D&C Yellow #10", "Aurophen Eye Wash": "Tetrahydrozoline HCl, benzalkonium chloride, boric acid, edetate disodium, purified water",
             "Aurophen Daily": "Sodium starch glycolate, crospovidone, cellulose", "Aurophen Relief": "Pain reliever, fever reducer."}
SURE_ACTIVES = ["Tetrahydrozoline HCl", "Naphazoline", "Pheniramine maleate", "Selenium sulfide 1%"]
SHARED_ACTIVES = ["Hydrogen peroxide", "Isopropyl alcohol 70%", "Simethicone", "Salicylic acid 2%", "Camphor", "Methyl salicylate", "Pyrithione zinc 1%", "Zinc pyrithione", "Calamine"]  # 화장품에도 쓴다
PACKED = """Vicks VapoSteam for Vaporizers|Biofreeze Gel Roller Ball|Afrin No Drip Pump Dispenser|Store Brand Non-Drowsy 24HR Bottle|Store Brand Enema Kit|Store Brand Lice Treatment Kit|Tums, 12-Pack Case|Tums Flip-Top Cap
Antacid with Flip Cap|Nasal Spray with Protective Cap|Heartburn Relief, 6-Pack Case|Pain Relief Cream with Child-Resistant Cap|Stool Softener|Stool Softener 100 Count""".replace("\n", "|").split("|")
BRANDS = ["Advil", "Tums", "Tylenol", "Afrin", "Vicks VapoRub", "Biofreeze", "Pepto-Bismol", "ExLax", "Claritin", "Icy Hot"]
OBJECTS = ["Pocket Dispenser", "Pump Dispenser", "Bottle", "Kit", "Roller Ball", "Case of 12", "Easy Open Cap", "Pack Case", "Dispenser Box", "Mug", "Organizer", "Pillow", "for Vaporizers", "with Thermometer", "Comb", "Machine"]
DRUGGY = ("medicine", "suspect")


def looked_at(name, text=None):
    r = recommend(name, "product", text, ingredient_status="complete" if text else "not_applicable", evidence_status="reported" if text else None, allergies=["milk"], candidates=[row(77, "Desk Lamp", None, domain="product")])
    return r["viewed"]["ingredient_status"], r["items"], r["viewed"]["results"][0]["evidence"]


@pytest.mark.parametrize("domain", ["food", "product", "unknown"])
def test_label_evidence_counts_in_every_domain(domain):
    texts = list(RR_LABELS.items()) + [("Aurophen Desk Pillow Kit", t + ", water") for t in SURE_ACTIVES + SHARED_ACTIVES]
    assert {(n, t) for n, t in texts if _kind(n, domain, (t,)) not in DRUGGY} == set()
    assert {t for t in SURE_ACTIVES if classify("Aurophen", (t,)) != MEDICINE} == set() == {t for t in SHARED_ACTIVES if _kind("Aurophen", domain, (t,)) != SUSPECT}
    for n, t in texts:
        assert recommend("Hand Cream" if domain == "product" else "Cherry Syrup", domain, candidates=[row(1, n, t, domain=domain)])["items"] == [], n
        assert all(x["evidence"] != "not_detected" for x in recommend(n, domain, t, ingredient_status="complete", evidence_status="reported", allergies=["milk", "peanut"])["viewed"]["results"]), n


def test_object_words_never_clear_a_drug():
    names = PACKED + [f"{b} {o}" for b in BRANDS for o in OBJECTS] + [f"{o} {b}" for b in BRANDS for o in OBJECTS]
    assert {(n, d) for n in names for d in ("food", "product") if _kind(n, d, ()) not in DRUGGY} == set()
    assert {n for n in ["Hot & Cold Syrup Dispenser", "Medicine Dropper", "Motion Sickness Bands", "Vicks Digital Thermometer", "Migraine Relief Ice Cap", "Weekly Pill Dispenser", "Essential Oil Roller Bottles", "First Aid Kit Bag", "Bar Stool"]
            if _kind(n, "product", ()) is not None} == set()


def test_packaging_words_do_not_hide_a_use():
    uses = ["Cold Medicine", "Cough Medicine", "Cold & Flu Medicine", "Allergy Medicine", "Pain Relief Cream", "Antacid", "Anti-Itch Gel", "Sore Throat Spray", "Hemorrhoid Ointment"]
    packs = [", Case of 12", " Bottle", " Box", " Kit", " Cups", " Dispenser", ", 6-Pack Case", " with Thermometer", " Twin Pack"]
    names = [u + p for u in uses for p in packs] + ["Band-Aid Antiseptic Wash", "Band-Aid Anti-Itch Gel"]
    assert {n for n in names if classify(n) != MEDICINE} == set()
    assert {n for n in ["Medicine Bottle", "Medicine Ball", "Pill Case", "Pill Bottle Opener", "Weekly Pill Dispenser", "Headache Relief Cap"] if _kind(n, "product", ()) is not None} == set()
    assert classify("Weekly Pill Dispenser") is None


def test_a_suspect_in_view_is_unknown_and_gets_no_goods():
    for name in ["UnknownBrand 24HR Non-Drowsy", "Fleet", "Refresh", "Advil Mug"]:
        assert looked_at(name) == ("unknown", [], "unknown") or looked_at(name)[0] in ("partial", "not_found") and looked_at(name)[1:] == ([], "unknown"), looked_at(name)
        assert recommend(name, "unknown", candidates=[row(77, "Desk Lamp", None, domain="product")])["items"] == []
    assert looked_at("Acne Face Cream", "Water, salicylic acid")[2] == "unknown"  # 일반 상품의 이름에 있는 cream 은 우유가 아니다
    status, items, _ = looked_at("Desk Lamp Shade")
    assert status == "not_applicable" and items


ABSENT = ["{0}-free.", "{0} free.", "Contains no {0}.", "Contains no salt, water, or {0}.", "Contains no salt,\nwater, or {0}.", "Does not contain {0}.", "Made without {0}.", "Free from {0}.", "Free of salt and {0}.", "Salt, water and {0} free.",
          "Doesn't contain {0}.", "Zero {0}.", "Non-{0}.", "No added {0}.", "{0}-\nfree.", "Contains less salt, no {0}.", "May contain {0}.", "Made in a facility that also processes {0}."]
SOURCES = {"fat": ["fish oil", "milk", "nuts", "coconut oil", "krill"], "cholesterol": ["eggs", "fish", "milk", "lanolin"], "carbohydrate": ["sugar", "corn syrup", "honey", "lactose"],
           "fiber": ["inulin", "psyllium", "fiber", "wheat bran"], "protein": ["whey", "casein", "pea protein", "collagen", "soy protein"]}


def test_an_absent_source_is_not_a_source():
    patterns = {kind: next(source for macro, source in _MACROS if source and macro.search(f"\n{row_name}\ue002")) for kind, row_name in
                (("fat", "Total Fat "), ("cholesterol", "Cholesterol "), ("carbohydrate", "Total Carbohydrate "), ("fiber", "Dietary Fiber "))} | {"protein": _PROTEIN_SOURCE}
    for kind, names in SOURCES.items():
        for name in names:
            assert _states(patterns[kind], f"Water, {name}, salt. Gluten-free. Contains no peanuts."), name
            leaks = [form for form in ABSENT if (" " not in name or not form.startswith("Non-")) and _states(patterns[kind], "Water, salt. " + form.format(name))]
            assert leaks == [], (kind, name)
    assert not _states(_PROTEIN_SOURCE, "Hemp oil, cocoa, water") and not _states(_PROTEIN_SOURCE, "Hemp seed oil, cocoa, water") and _states(_PROTEIN_SOURCE, "Hemp protein, cocoa") and _states(_PROTEIN_SOURCE, "Hemp seeds, cocoa")
    assert _states(_PROTEIN_SOURCE, "Whey protein isolate, cocoa, and gluten-free oat flour") and _states(_PROTEIN_SOURCE, "Red No. 40, whey") and _states(_PROTEIN_SOURCE, "Cocoa. Contains: Milk (whey)")


def test_tables_and_powders_with_an_absent_source_are_not_cleared():
    head = "Supplement Facts\nServing Size: 1 Softgel\n{}\nVitamin D3 (as cholecalciferol) 50 mcg 250%\nOther Ingredients: water, salt{}"
    def cleared(name, text):
        view = recommend(name, "food", text, ingredient_status="complete", evidence_status="reported", allergies=["peanut", "wheat"])["viewed"]["results"]
        return any(x["evidence"] == "not_detected" for x in view) or bool(recommend("Melatonin Gummies" if "Softgels" in name else "Vanilla Protein Shake", "food", allergies=["peanut"], candidates=[row(1, name, text)])["items"])
    assert cleared("Vitamin D3 Softgels", head.format("Total Fat 1 g 1%", ", olive oil.")) and cleared("Vanilla Protein Powder", "Whey protein isolate (milk), cocoa, salt")
    rows = [("Total Fat 1 g 1%", x) for x in (". Milk-free.", ". Nut-free.", ". Contains no milk or eggs.", ". May contain milk.")] + [
        ("Cholesterol 5 mg 2%", ". Contains no fish, eggs, or milk."), ("Total Carbohydrates 4 g 1%", ". Contains no sugar."),
        ("Total Fat \ue003\nDietary Fiber \ue003", "."), ("Total Fat &#xe003;", "."), ("Total Fat \ue002", "."), ("Total Fat 1 g &#xe002;", ", olive oil.")]
    assert [r for r in rows if cleared("Vitamin D3 Softgels", head.format(*r))] == []
    texts = ["Cocoa, water, salt. Whey-free.", "Cocoa, water, salt. Contains no whey or casein.", "Hemp oil, cocoa, water, salt", "Supplement Facts\nServing Size: 1 Scoop\nCalcium 100 mg 8%\nOther Ingredients: cocoa, water, salt. Contains no whey."]
    assert [t for t in texts if cleared("Vanilla Protein Powder", t)] == []


def test_protein_powder_names_in_any_order():
    powders = """Vega Sport Premium Protein 29.2 oz|Orgain Organic Protein Vanilla 1.02 lb|Orgain Organic Protein Superfoods|Vega Protein & Greens Vanilla 26.8 oz|2 lb Vanilla Organic Protein by Orgain|Protein Organic Vanilla Powder 2 lb
Isopure Unflavored Powder 25g Protein|Gold Standard 100% Whey, Double Rich Chocolate 5 lb|Orgain Protein Cookies & Cream 2 lb|Premium Protein, Iced Coffee 2 lb|Egg White Protein Vanilla 1 lb|Premium Protein, Chocolate Chip Cookie|Pea Protein, Great for Shakes and Smoothies|Whey Protein for Shakes|Plant Protein - Mix with Water or Milk""".replace("\n", "|").split("|")
    foods = """Protein Chocolate Chip Cookie|Premier Protein Chocolate 11 fl oz|Protein Pancake Mix|Core Power Protein Milk Shake 14 fl oz|Protein Water|Protein Coffee|Greek Yogurt Protein|Peanut Butter Powder 8g Protein|Whey Butter|Protein Bagels|Quest Protein Chips Nacho
Protein Brownie Bites|High Protein Tofu|Whey Protein Bar|Beef Jerky 10g Protein|Protein Ice Cream Vanilla""".replace("\n", "|").split("|")
    assert [n for n in powders if not is_protein_powder(n)] == [] == [n for n in foods if is_protein_powder(n)]
    assert _kind("Choline", "food", ()) == SUPPLEMENT and _kind("Eggs with Choline", "food", ()) is None


# --- 화장품처럼 쓰는 상품은 Drug Facts 가 있어도 약이 아니다 (사용자 결정 2026-12-29). '이름=활성 성분' ---
def pairs(text):
    return [tuple(x.split("=")) for x in text.replace("\n", "|").split("|")]


COSMETICS = pairs("""Neutrogena Ultra Sheer Dry-Touch Sunscreen SPF 55=Avobenzone 3%, Homosalate 10%|Banana Boat Sport Sunscreen Spray SPF 50=Octocrylene|Coppertone Pure & Simple Zinc Oxide Mineral Sunscreen Lotion SPF 50=Zinc oxide 24%
Burt's Bees Lip Balm SPF 15=Zinc oxide|Blistex Medicated Lip Balm SPF 15=Octinoxate, Octisalate|Maybelline Dream BB Cream SPF 30=Titanium dioxide 9%
CeraVe AM Facial Moisturizing Lotion SPF 30=Homosalate, zinc oxide|L'Oreal Age Perfect Foundation Makeup SPF 17=Octinoxate|Eczema-Friendly Baby Sunblock Stick=Zinc oxide 20%|Allergy Tested Sunscreen SPF 40=Zinc oxide 20%
Head & Shoulders Classic Clean Dandruff Shampoo=Pyrithione zinc 1%|Head & Shoulders 2-in-1 Dry Scalp Care=Pyrithione zinc 1%|Selsun Blue Medicated Dandruff Shampoo=Selenium sulfide 1%
Neutrogena T/Gel Therapeutic Dandruff Shampoo=Coal tar 0.5%|Dove DermaCare Anti-Dandruff Shampoo & Conditioner=Pyrithione zinc|Jason Dandruff Relief Shampoo=Salicylic acid 2%, sulfur
Dandruff Shampoo Itchy Scalp Relief=Pyrithione zinc|Neutrogena Oil-Free Acne Wash=Salicylic acid 2%|CeraVe Acne Foaming Cream Cleanser=Benzoyl peroxide 4%
PanOxyl Acne Foaming Wash 10%=Benzoyl peroxide 10%|Clean & Clear Acne Control Cleanser=Benzoyl peroxide|Bioré Blemish Fighting Ice Cleanser=Salicylic acid
St. Ives Acne Control Apricot Scrub=Salicylic acid 2%|La Roche-Posay Effaclar Medicated Acne Face Wash=Salicylic acid 2%|Acne Treatment Facial Cleanser=Benzoyl peroxide 5%
Dove Advanced Care Antiperspirant Deodorant Stick=Aluminum zirconium tetrachlorohydrex gly|Old Spice High Endurance Deodorant=|Secret Clinical Strength Antiperspirant=Aluminum zirconium
Certain Dri Prescription Strength Anti-Perspirant Roll-On=Aluminum chloride 12%|Degree Men 72H Antiperspirant=Aluminum zirconium|Gillette Clear Gel Antiperspirant=Aluminum zirconium
Colgate Total Whitening Toothpaste=Stannous fluoride 0.454%|Crest 3D White Toothpaste=Sodium fluoride 0.243%|Sensodyne Rapid Relief Sensitive Toothpaste=Stannous fluoride, potassium nitrate 5%
Tom's of Maine Children's Fluoride Toothpaste=Sodium monofluorophosphate|Arm & Hammer Peroxide Care Toothpaste=Sodium fluoride|Chewable Toothpaste Tablets Mint=Sodium fluoride
Listerine Cool Mint Antiseptic Mouthwash=Eucalyptol, menthol, methyl salicylate 0.06%, thymol|Crest Pro-Health Mouthwash=Cetylpyridinium chloride 0.07%|ACT Anticavity Fluoride Mouthwash=Sodium fluoride 0.05%
Colgate Optic White Mouthwash=|Colgate Optic White Hydrogen Peroxide Toothpaste=Sodium fluoride|Biotene Dry Mouth Oral Rinse=|TheraBreath Fresh Breath Oral Rinse=|Effaclar Medicated Gel Acne Cleanser=Salicylic acid 2%|Acne Cleanser Gel=Salicylic acid|Acne Gel Face Wash=Salicylic acid""")
STILL_DRUGS = pairs("""Cortizone-10 Maximum Strength Cream=Hydrocortisone 1%|Hydrocortisone Anti-Itch Cream=Hydrocortisone|Lotrimin Antifungal Cream=Clotrimazole
Lamisil AT Cream=Terbinafine|Aspercreme Pain Relief Cream=Trolamine salicylate|Bengay Ultra Strength Pain Cream=Methyl salicylate, menthol
Icy Hot Patch=Menthol|Capsaicin Pain Relief Cream=Capsaicin|Acne Treatment Gel=Benzoyl peroxide 10%
Differin Acne Gel=Adapalene|Hydrocolloid Acne Patches=Salicylic acid|Acne Spot Treatment Cream=Salicylic acid
Clearasil Rapid Rescue Spot Treatment Cream=Benzoyl peroxide|Purell Hand Sanitizer Gel=Ethyl alcohol 70%|Antibacterial Hand Sanitizer=Ethyl alcohol
Isopropyl Rubbing Alcohol 70%=Isopropyl alcohol|Hydrogen Peroxide 3% Topical Solution=Hydrogen peroxide|First Aid Antiseptic Spray=Benzalkonium chloride
Betadine Antiseptic Solution=Povidone-iodine|Hibiclens Antiseptic Skin Cleanser=Chlorhexidine gluconate|Orajel Toothache Gel=Benzocaine
Dentemp Toothache Drops=Eugenol|Rogaine Hair Regrowth Foam=Minoxidil|Kirkland Minoxidil Solution=Minoxidil
Nizoral A-D Anti-Dandruff Shampoo=Ketoconazole 1%|Ketoconazole Dandruff Shampoo=Ketoconazole 1%|Nix Lice Treatment Shampoo=Permethrin
Dry Mouth Lozenges=Xylitol|Canker Sore Mouth Rinse=Hydrogen peroxide|Colgate Peroxyl Mouth Sore Rinse=Hydrogen peroxide
Chlorhexidine Mouthwash=Chlorhexidine|Compound W Wart Remover=Salicylic acid 17%|Tylenol Extra Strength Caplets=Acetaminophen
Children's Cough Syrup=Dextromethorphan|Preparation H Ointment=Phenylephrine|Desitin Diaper Rash Cream=Zinc oxide 40%
MG217 Psoriasis Shampoo=Coal tar|SPF Pain Relief Cream=Menthol|Medicated Shampoo for Lice=Pyrethrins
Acne Treatment Cream SPF 30=Salicylic acid|Hydrocortisone Cream with SPF 30=Hydrocortisone|Hair Regrowth Dandruff Shampoo=Minoxidil|Nighttime Sleep Aid Toothpaste=Diphenhydramine|Menthol Lozenges Mouthwash=Menthol
Tinactin Deodorant Powder Spray=Tolnaftate|Internal Deodorant Tablets=Chlorophyllin copper|Sunscreen Pills=Polypodium
Lidocaine Toothpaste=Lidocaine|Toothache Relief Toothpaste=Benzocaine|Antifungal Foot Deodorant=Miconazole
Acne Cleanser Kit with Benzoyl Peroxide Gel=Benzoyl peroxide|Hand Sanitizer Lotion SPF 15=Ethyl alcohol|Cold Sore Lip Balm SPF 30=Docosanol
Advil Sunscreen SPF 30=Zinc oxide|Mouthwash for Sore Throat Pain=Phenol|Acne Wash & Spot Treatment Set=Benzoyl peroxide
Sunburn Relief Gel SPF=Lidocaine|Deodorant SPF Aurophen=Acetaminophen 500 mg|First Aid Antiseptic Mouthwash=Hydrogen peroxide
Antibacterial Deodorant Bar Soap=Benzalkonium chloride|Acne Treatment Gel and Cleanser Duo=Benzoyl peroxide|Acne Treatment Lotion, Apply After Face Wash=Benzoyl peroxide|Benzoyl Peroxide Acne Cream, Use After Cleanser=Benzoyl peroxide|Acne Lotion After Wash=Salicylic acid|Hydrogen Peroxide 3% Antiseptic Mouthwash=Hydrogen peroxide|Hydrogen Peroxide Topical Solution Mouth Rinse=Hydrogen peroxide|Skin Lightening Fade Cream SPF 15=Hydroquinone 2%""")


def drug_facts(active):
    return f"Drug Facts\nActive ingredient {active}\nWarnings For external use only. Stop use and ask a doctor if rash occurs."


def panel(label):
    """실제 약 라벨처럼 제목마다 줄을 바꾼다(21 CFR 201.66)."""
    return re.sub(r" (?=(?:Uses?|Warnings|Directions|Inactive ingredients)\b)", "\n", label)


def test_cosmetics_with_drug_facts_are_ordinary_goods():
    for name, active in COSMETICS:
        peer = row(77, name + " Travel Size", drug_facts(active) if active else None, domain="product")  # 일반 상품은 같은 품목끼리 추천한다
        for text in (None, active + ", water, glycerin", *([drug_facts(active)] if active else [])):  # 활성 성분이 없는 상품은 Drug Facts 도 없다
            assert _kind(name, "product", (text,)) is None, (name, text)
            for allergies in ([], ["milk"]):
                r = recommend(name, "product", text, ingredient_status="complete" if text else "not_applicable", evidence_status="reported" if text else None, allergies=allergies, candidates=[peer])
                # 성분 글이 있어도 알레르기 사용자에게 추천한다(사용자 결정 2026-12-30)
                assert r["medicine"] is False and [i["product_id"] for i in r["items"]] == ["p_77"], (name, text, allergies)
                assert r["viewed"]["ingredient_status"] != "complete" and all(x["evidence"] != "not_detected" for x in r["viewed"]["results"]), name


@pytest.mark.parametrize("looked,other,active", [("Listerine Cool Mint Antiseptic Mouthwash", "Crest Pro-Health Mouthwash", "Cetylpyridinium chloride"), ("Selsun Blue Medicated Dandruff Shampoo", "Head & Shoulders Classic Clean Dandruff Shampoo", "Selenium sulfide"),
                                                 ("PanOxyl Acne Foaming Wash 10%", "CeraVe Acne Foaming Cream Cleanser", "Benzoyl peroxide"), ("Neutrogena Ultra Sheer Sunscreen SPF 55", "Banana Boat Sport Sunscreen Spray SPF 50", "Avobenzone"),
                                                 ("Dove Antiperspirant Deodorant", "Old Spice Deodorant", "Aluminum chlorohydrate"), ("Colgate Total Toothpaste", "Crest 3D White Toothpaste", "Stannous fluoride")])
def test_another_brand_of_the_same_cosmetic_is_recommended(looked, other, active):
    assert recommend(looked, "product", drug_facts(active), candidates=[row(1, other, drug_facts(active), domain="product")])["items"]


def test_a_cosmetic_is_treated_like_a_lamp():
    def shape(name, text, allergies):
        r = recommend(name, "product", text, ingredient_status="complete" if text else "not_applicable", evidence_status="reported" if text else None, allergies=allergies,
                      candidates=[row(1, name + " Travel Size", t, domain="product") for t in (None, text)][:1 if text is None else 2])
        return len(r["items"]), r["excluded"], r["medicine"], r["viewed"]["ingredient_status"], [x["evidence"] for x in r["viewed"]["results"]]
    for text, allergies in ((None, []), (None, ["milk"]), ("Water, glycerin", [])):  # 성분 글과 알레르기가 함께 있을 때만 다르다(test_cosmetics_with_label_text_get_goods)
        assert {str(shape(n, text, allergies)) for n in ("Zorvex Sunscreen", "Zorvex Mouthwash", "Zorvex Deodorant")} == {str(shape("Zorvex Lamp", text, allergies))}


def test_drugs_stay_drugs_next_to_a_cosmetic_word():
    assert {n for n, a in STILL_DRUGS if _kind(n, "product", (drug_facts(a),)) != MEDICINE} == set()
    assert {n for n, a in STILL_DRUGS if recommend(n, "product", drug_facts(a), candidates=[row(1, n + " Travel Size", None, domain="product")])["items"] or recommend(n, "product", candidates=[row(1, n, drug_facts(a), domain="product")])["items"]} == set()
    assert {n for n in ("Nighttime Sleep Aid Toothpaste", "Menthol Lozenges Mouthwash", "First Aid Antiseptic Mouthwash", "Hydrogen Peroxide Mouthwash", "Sunscreen Pills", "Advil Sunscreen SPF 30") if _kind(n, "product", ()) not in DRUGGY} == set()
    for label in ("Acetaminophen 500 mg", "Ketoconazole 1%", "Pain reliever/fever reducer"):
        assert _kind("Zorvex Dandruff Shampoo", "product", ("Drug Facts\n" + label,)) == MEDICINE, label


def test_the_cosmetic_rule_never_reaches_food():
    for name, active in COSMETICS + [("Coconut Oil Toothpaste", "Water"), ("Milk & Honey Deodorant", "Milk")]:
        for domain in ("food", "unknown"):
            assert _kind(name, domain, (drug_facts(active or "x"),)) == MEDICINE, name
            for text in (None, drug_facts(active), "Water, coconut oil, salt"):
                for looked in ("Coconut Oil", "Mint Candy", "Vitamin C Gummies", "Farm Whole Milk"):
                    assert recommend(looked, "food", candidates=[row(1, name, text, domain=domain), row(1, name, text, domain="product")])["items"] == [], (name, looked)
        for domain in ("food", "product", "unknown"):
            assert recommend("Vitamin C Gummies", domain, candidates=[row(1, name, None, domain="product")])["items"] == [], name


# --- 허용 목록: 이름에 종류가 뚜렷하고 활성 성분과 용도가 모두 그 종류의 것일 때만이다 (security C-1~C-4) ---
# 허용 짝은 medicine.py 에서 가져오지 않고 따로 적는다
ALLOWED = {"Zorvex Sunscreen SPF 30": "avobenzone|homosalate|octinoxate|octisalate|octocrylene|oxybenzone|titanium dioxide|zinc oxide", "Zorvex Dandruff Shampoo": "coal tar|pyrithione zinc|salicylic acid|selenium sulfide|sulfur",
           "Zorvex Acne Wash": "benzoyl peroxide|salicylic acid|resorcinol|sulfur", "Zorvex Antiperspirant Deodorant": "aluminum chloride|aluminum chlorohydrate|aluminum zirconium tetrachlorohydrex gly",
           "Zorvex Toothpaste": "sodium fluoride|sodium monofluorophosphate|stannous fluoride|potassium nitrate",
           "Zorvex Mouthwash": "sodium fluoride|sodium monofluorophosphate|stannous fluoride|cetylpyridinium chloride|eucalyptol|menthol|methyl salicylate|thymol"}
OTHERS = ("sennosides|brompheniramine|pheniramine|magnesium salicylate|hydrogen peroxide|isopropyl alcohol|ethyl alcohol|benzalkonium chloride|benzethonium chloride|triclosan|camphor|phenol|capsaicin|calamine|dimethicone|white petrolatum|pyrethrum extract|piperonyl butoxide|ivermectin|spinosad|"
          "ciclopirox|calcium carbonate|simethicone|trolamine salicylate|lisinopril|polypodium|chlorophyllin copper|eugenol|natrum muriaticum|zorvexamine")


def test_only_listed_actives_are_allowed_for_each_type():
    known = [a for a in medicine._DRUG.pattern[5:-3].split("|") if re.fullmatch(r"[a-z ]+", a)]  # 정규식 기호가 없는 약 성분 이름
    allowed = {(n, a) for n, listed in ALLOWED.items() for a in listed.split("|")}
    every = {*known, *OTHERS.split("|"), *(a for _, a in allowed)}
    assert len(known) > 75
    assert {(n, a) for n in ALLOWED for a in every if _kind(n, "product", (drug_facts(a + " 1%"),)) is None} == allowed
    for n, listed in ALLOWED.items():
        ok = listed.split("|")[0]
        for bad in every - set(listed.split("|")):  # 허용 성분과 함께, 그리고 둘째 활성 성분 칸에 있을 때
            assert _kind(n, "product", (drug_facts(f"{ok} 1%, {bad} 2%"),)) == _kind(n, "product", (drug_facts(ok) + "\n" + drug_facts(bad),)) == MEDICINE, (n, bad)
        for bad in [*known, "hydrogen peroxide", "isopropyl alcohol", "benzethonium chloride", "benzalkonium chloride", "calamine", "simethicone", "camphor"]:  # 제목이 없는 성분 글
            assert bad in listed or _kind(n, "product", (f"Water, {bad}",)) in DRUGGY, (n, bad)
        for unread in ("Drug Facts", "Drug Facts\nActive ingredients", "Drug Facts\nActive ingredient 1%", "Drug Facts\nActlve lngredient " + ok, "Inactive ingredients: water"):
            assert _kind(n, "product", (unread,)) == MEDICINE, (n, unread)


@pytest.mark.parametrize("name,label", [
    ("Zorvex Sunscreen Lotion SPF 50", "Drug Facts Active ingredients Purpose Avobenzone 3% Sunscreen Homosalate 10% Sunscreen Octisalate 5% Sunscreen Uses • helps prevent sunburn • if used as directed with other sun protection measures (see Directions), decreases the risk of skin cancer Warnings For external use only Do not use on damaged or broken skin Stop use and ask a doctor if rash occurs Directions apply liberally Inactive ingredients water, isopropyl alcohol, butyloctyl salicylate, camphor, edetate disodium"),
    ("Head & Shoulders Dandruff Shampoo", "Active ingredient: Pyrithione zinc 1%. Purpose: Anti-dandruff. Uses: helps prevent recurrence of flaking and itching associated with dandruff. Warnings: For external use only. Inactive ingredients: water, benzyl salicylate, D&C Red No. 33"),
    ("Zorvex Medicated Dandruff Shampoo", "Drug Facts Active Ingredient Selenium sulfide 1% Purpose Antidandruff Uses relieves itching and flaking associated with seborrheic dermatitis Warnings Ask a doctor before use if you have psoriasis"),
    ("Zorvex Acne Face Wash", "Drug Facts Active ingredient Salicylic acid 2% Purpose Acne treatment Use for the treatment of acne Warnings For external use only When using this product skin irritation and dryness is more likely if you use another topical acne medication"),
    ("Zorvex Clinical Strength Antiperspirant", "Drug Facts Active ingredient Aluminum zirconium trichlorohydrex gly 20% (anhydrous) Purpose Antiperspirant Use reduces underarm wetness Warnings Do not use on broken skin Stop use if rash or irritation occurs"),
    ("PanOxyl Acne Foaming Wash 10%", "Drug Facts Active ingredient Benzoyl peroxide 10% Purpose Acne treatment Uses for the treatment of acne Warnings For external use only Do not use if you have very sensitive skin or on wounds When using this product avoid unnecessary sun exposure and use a sunscreen, skin irritation may occur, characterized by redness, burning, itching, peeling Directions use once daily"),
    ("Zorvex Fluoride Rinse", "Drug Facts Active ingredient Sodium fluoride 0.05% Purpose Anticavity rinse Use helps prevent cavities Warnings Do not use for more than 4 weeks"),
    ("Arm & Hammer Peroxide Care Toothpaste", "Drug Facts Active ingredient Sodium fluoride 0.24% (0.15% w/v fluoride ion) Purpose Anticavity toothpaste Use aids in the prevention of dental cavities Warnings If more than used for brushing is accidentally swallowed, get medical help Inactive ingredients water, sodium bicarbonate, hydrogen peroxide"),
    ("Zorvex Sensitive Toothpaste", "Drug Facts Active ingredients Purpose Potassium nitrate 5% Antihypersensitivity Sodium fluoride 0.24% Anticavity Uses • builds increasing protection against painful sensitivity of the teeth to cold, heat, acids • aids in the prevention of dental cavities Warnings When using this product, if pain persists"),
    ("Zorvex Antiseptic Mouthwash", "Drug Facts Active ingredients Purposes Eucalyptol 0.092%, Menthol 0.042%, Methyl salicylate 0.060%, Thymol 0.064% Antiplaque/Antigingivitis Uses helps prevent and reduce plaque, gingivitis Warnings Do not use if you have painful or swollen gums")])
def test_full_labels_of_cosmetics(name, label):
    assert _kind(name, "product", (label,)) == MEDICINE or ":" in label  # 줄바꿈도 ':' 도 없으면 활성 성분 칸이 어디서 끝나는지 모른다
    label = panel(label)
    for category in (None, "Medicine", "Beauty", "Food", "General"):  # 활성 성분과 용도를 다 읽었으면 Medicine 이어도 화장품이다
        assert _kind(name, "product", (label,), category) is None, category
    assert _kind(name, "product", (label,), "Supplements") == SUPPLEMENT and _kind(name, "food", (label,)) == MEDICINE
    assert recommend(name, "product", label, ingredient_status="partial", allergies=["milk"], category="Medicine", candidates=[row(1, name + " Travel Size", label, domain="product", category="Medicine")])["items"]
    for use in ("treats head lice", "removes common warts", "relieves pain", "cleanses minor wounds", "protects minor cuts, scrapes and burns", "relieves psoriasis", "cures athlete's foot fungal infection", "relieves heartburn"):
        assert _kind(name, "product", (re.sub(r"(Uses?\b\W*)", rf"\g<1>{use}, ", label, count=1),)) == MEDICINE, use


DF = "Drug Facts\nActive ingredient: "
REPORTED = [(DF + "Salicylic acid 2%\nPurpose: Acne medication", "Neutrogena Acne Gel SPF 15|Clean & Clear Acne Lotion SPF 15|Salicylic Acid 2% Acne Cream SPF 30|Acne Cleansing Pads SPF 15|Salicylic Acid 2% Acne Gel SPF 15"),
            (DF + "Octinoxate", "Neutrogena Acne Gel SPF 15"), (DF + "Cetylpyridinium chloride 0.07%", "Zorvex Toothpaste & Mouthwash"), (DF + "Benzoyl peroxide 10%", "Clearasil Acne Exfoliating Scrub & Gel|PanOxyl Acne Treatment Spray|Clearasil Acne Treatment Stick|Neutrogena Acne Treatment Mask|Store Brand Benzoyl Peroxide Acne Treatment"),
            (DF + "Hydrogen peroxide 1.5%\nPurpose: Oral debriding agent / oral wound cleanser\nUses: aids in cleansing minor wounds", "CVS Health Antiseptic Oral Rinse|Equate Peroxide Oral Rinse"),
            (DF + "Capsaicin 0.1%\nPurpose: Topical analgesic", "Capsaicin 0.1% Cream SPF 15"), (DF + "Methyl salicylate 15%\nPurpose: Topical analgesic", "Methyl Salicylate Cream SPF 15"), (DF + "Calamine 8%\nPurpose: Skin protectant", "Skin Rash Cream SPF 15"),
            (DF + "Camphor 1.7%, Menthol 0.7%, Phenol 0.4%\nPurpose: External analgesic", "Carmex Medicated Lip Balm SPF 15"), (DF + "Ciclopirox 1%\nPurpose: Antifungal", "Ciclopirox 1% Dandruff Shampoo"),
            (DF + "Piperonyl butoxide 4%, Pyrethrum extract 0.33%\nPurpose: Lice treatment\nUses: treats head lice", "RID Shampoo|Equate Pyrethrins Shampoo|LiceMD Shampoo|LiceFreee Everyday Shampoo|Nix Ultra Shampoo|Dandruff & LiceFreee Shampoo"),
            (DF + "Ivermectin 0.5%", "Equate Ivermectin Lotion 0.5%"), (DF + "Hydrogen peroxide 3%\nPurpose: First aid antiseptic", "CVS Health Antiseptic Solution|Hydrogen Peroxide 3% Solution"), (DF + "Isopropyl alcohol 70%", "Isopropyl Alcohol 70%"), (DF + "Zinc oxide 20%\nUses: protects chafed skin", "Zorvex Lotion SPF 30"), (DF + "Hydrogen peroxide 3%", "Whitening Toothpaste with Hydrogen Peroxide"),
            (DF + "Benzalkonium chloride 0.13%\nUses: first aid", "Store Brand Skin Spray"), (DF + "Calcium carbonate 500 mg\nUses: relieves heartburn, sour stomach", "Store Brand Chewable Calcium Carbonate"), (DF + "Simethicone 40 mg\nUses: relieves bloating", "Equate Anti-Gas Liquid"),
            (DF + "Dextrose, Fructose, Phosphoric acid", "Store Brand Cherry Liquid"), (DF + "Lisinopril 10 mg", "Lisinopril"), (DF + "Salicylic acid 17%\nUses: removal of common warts", "Store Brand Salicylic Acid 17% Wash"),
            (DF + "Coal tar 3%\nUses: relieves psoriasis", "MG217 Psoriasis Medicated Shampoo|MG217 Dandruff & Psoriasis Medicated Shampoo"), (DF + "Camphor 4%, Menthol 10%\nPurpose: Topical analgesic", "Cooling Body Rub")]


def test_reported_drugs_are_never_cosmetics():
    for label, names in REPORTED:
        for name in names.split("|"):
            for category in (None, "Hair Care > Dandruff Shampoo", "Beauty > Sunscreen", "Skin Care > Acne Wash", "Oral Care > Mouthwash", "Oral Care > Toothpaste", "Personal Care > Deodorant", "Beauty", "Medicine"):
                assert _kind(name, "product", (label,), category) == MEDICINE, (name, category)
                for looked in ("Neutrogena Sunscreen SPF 50", "Desk Lamp", name):
                    assert recommend(looked, "product", candidates=[row(1, name, label, domain="product", category=category)])["items"] == [], (name, category, looked)
    assert _kind("Zorvex Daily Shield", "product", (drug_facts("Zinc oxide 20%"),), "Beauty > Sunscreens") == MEDICINE  # 분류만으로는 풀지 않는다


def test_a_separate_ingredient_list_is_not_part_of_the_active_section():
    for listed, drug in (("Water", False), ("Lidocaine", True)):
        assert recommend("Zorvex Sunscreen SPF 50", "product", "Drug Facts\nActive ingredient: Zinc oxide 20%", ingredients=["Zinc oxide 20%", listed])["medicine"] is drug


def test_cosmetics_only_appear_next_to_goods():
    """Oreo 는 종류를 모르는 상품이고, 키트도 보충제 옆에 내지 않는다."""
    goods = [row(i, n, drug_facts(a), domain="product") for i, (n, a) in enumerate((("Neutrogena Sunscreen SPF 50", "Avobenzone"), ("Head & Shoulders Dandruff Shampoo", "Pyrithione zinc"), ("Neutrogena Oil-Free Acne Wash", "Salicylic acid"), ("Listerine Cool Mint Mouthwash", "Thymol")))]
    goods += [row(9, "Crest Whitening Kit with Toothpaste", None, domain="product"), row(10, "Acne Cleanser Kit", None, domain="product")]
    assert recommend("Oreo", "unknown", candidates=goods)["items"] == recommend("Vitamin D3 Softgels", "product", candidates=goods)["items"] == []
    assert recommend("Coppertone Sunscreen SPF 30", "unknown", candidates=goods)["items"]


def test_everyday_goods_with_a_shared_active():
    goods = {"Glass Cleaner Spray": "Water, Isopropyl Alcohol, 2-Butoxyethanol", "Hair Color Kit Brown": "Water, Hydrogen Peroxide, Oleic Acid", "Exfoliating Face Wash": "Water, Salicylic Acid", "Daily Shampoo": "Water, Pyrithione Zinc, Benzyl Salicylate"}
    assert {n for n, t in goods.items() if _kind(n, "product", (t,)) is not None} == set() == {n for n in goods if _kind(n, "product", (drug_facts("x"),)) != MEDICINE}
    leaks = [("Aurophen", "Hydrogen peroxide, purified water"), ("Aurophen Wound Cleaner", "Isopropyl alcohol"), ("Aurophen Skin Cleanser", "Benzalkonium chloride"), ("Isopropyl Alcohol 99% Glass Cleaner", "Isopropyl alcohol"),
             ("Aurophen Lotion", "Methyl salicylate"), ("Surgical Body Wash", "Benzethonium chloride 0.2%, water"), ("Antimicrobial Body Wash", "Benzethonium chloride 0.2%"), ("Antibacterial Face Wash", "Benzalkonium chloride"), ("Aurophen Facial Wash", "Hydrogen peroxide 3%"),
             ("Aurophen Shampoo", "Isopropyl alcohol 70%, water"), ("Aurophen Body Wash", "Methyl salicylate 15%, water"), ("Aurophen Glass Cleaner", "Simethicone 125 mg, water"), ("MG217 Psoriasis Shampoo", "Coal tar 3%"), ("Zorvex Psoriasis Shampoo", "Salicylic acid 3%"), ("Aurophen Lice Shampoo", "Salicylic acid"), ("Aurophen Face Wash", "Pain reliever")]
    assert {n for n, t in leaks if _kind(n, "product", (t,)) not in DRUGGY} == set()


# --- 보고 있는 상품의 상품 DB 분류(category)는 더 엄격한 쪽으로만 쓴다 ---
NAMES = ["Daily Calm", "Desk Lamp", "Digital Thermometer", "Oreo", "Farm Whole Milk", "Olive Oil", "Zorvex Maximum Strength", "Vitamin C Gummies", "Tylenol Extra Strength Caplets", "Neutrogena Sunscreen SPF 50", "Advil Sunscreen SPF 30", "Colgate Toothpaste", None]
LABELS = [None, "Sugar, salt, milk", "Water, glycerin", "Drug Facts\nActive ingredient: Zinc oxide 20%", "Drug Facts\nActive ingredient: Zinc oxide 20%\nUses: helps prevent sunburn", "Supplement Facts. Vitamin C 90 mg. Other ingredients: sugar"]


def by_category(name, domain, text, **category):
    goods = [row(1, "Daily Calm Tea", "Tea", domain="food"), row(2, "LED Desk Lamp", None, domain="product"), row(3, "Coppertone Sunscreen SPF 30", None, domain="product"), row(4, "Vitamin D Gummies", None, domain="food")]
    return recommend(name, domain, text, ingredient_status="complete" if text else "not_found", evidence_status="reported" if text else None, allergies=["milk", "egg"], candidates=goods, **category)


def test_category_only_makes_the_answer_stricter():
    for name in NAMES:
        for domain in ("food", "product", "unknown"):
            for text in LABELS:
                plain, case = by_category(name, domain, text), (name, domain, text)
                beauty = by_category(name, domain, text, category="Beauty")  # 추천만 달라질 수 있다
                assert (beauty["viewed"], beauty["medicine"]) == (plain["viewed"], plain["medicine"]) and (beauty == plain or domain == "product" and name in ("Daily Calm", "Desk Lamp", "Digital Thermometer", "Oreo", None)), case
                for nothing in (None, "", "Food", "General", "Pharmacy > Medicine", "drug", 3, ["Medicine"]):
                    assert by_category(name, domain, text, category=nothing) == plain, (case, nothing)
                drug, pill = (by_category(name, domain, text, category=c) for c in ("Medicine", "Supplements"))
                cosmetic = domain == "product" and name == "Neutrogena Sunscreen SPF 50" and "sunburn" in (text or "")
                assert drug == plain if cosmetic else drug["medicine"] and drug["items"] == [] and drug["excluded"] is None, case
                assert pill["medicine"] == plain["medicine"], case
                cleared = {r["allergen"] for r in plain["viewed"]["results"] if r["evidence"] == "not_detected"}
                warned = {r["allergen"] for r in plain["viewed"]["results"] if r["evidence"] == "contains"}
                for r in (drug, pill):
                    assert {x["allergen"] for x in r["viewed"]["results"] if x["evidence"] == "not_detected"} <= cleared, case
                    assert warned <= {x["allergen"] for x in r["viewed"]["results"] if x["evidence"] == "contains"}, case


def test_category_names_a_drug_the_name_does_not():
    assert by_category("Daily Calm", "product", None)["medicine"] is False
    for category in ("Medicine", " medicine "):
        assert by_category("Daily Calm", "product", None, category=category)["medicine"] is by_category("Digital Thermometer", "product", None, category=category)["medicine"] is True
    # 식품으로 온 보충제는 표를 읽어야 '감지 안 됨'이고, 의심은 풀리지 않는다
    assert {x["evidence"] for x in by_category("Daily Calm", "food", "Sugar, salt")["viewed"]["results"]} == {"not_detected"}
    assert {x["evidence"] for x in by_category("Daily Calm", "food", "Sugar, salt", category="Supplements")["viewed"]["results"]} == {"unknown"}
    assert recommend("Zorvex Maximum Strength", "product", ingredient_status="not_applicable", category="Supplements")["viewed"]["ingredient_status"] != "not_applicable"


def test_medicine_needs_a_proven_label_to_be_a_cosmetic():
    """security R1230-1. 라벨이 없거나 활성 성분과 용도 가운데 하나라도 못 읽으면 Medicine 은 약이다."""
    use = {"sun": "helps prevent sunburn", "dandruff": "controls dandruff", "acne": "treats acne"}
    for name, active in COSMETICS:
        for text in (None, "Water, glycerin", active, active and drug_facts(active), "Uses: helps prevent sunburn, dandruff, acne, cavities, wetness"):
            assert _kind(name, "product", (text,), "Medicine") == MEDICINE, (name, text)
            assert recommend("Desk Lamp", "product", candidates=[row(1, name, text, domain="product", category="Medicine")])["items"] == [], (name, text)
    assert _kind("Neutrogena Sunscreen SPF 50", "product", ("Active ingredient: Avobenzone 3%\nUses: " + use["sun"],), "Medicine") is None
    assert _kind("Neutrogena Sunscreen SPF 50", "product", ("Active ingredient: Avobenzone 3%\nUses: " + use["acne"],), "Medicine") == MEDICINE
    assert _kind("Zorvex Acne Wash SPF 15", "product", ("Active ingredient: Salicylic acid 2%\nUses: " + use["acne"],), "Medicine") == MEDICINE  # 두 종류를 모두 만족해야 한다


UNLABELLED = ("CVS Health Antiseptic Oral Rinse|Equate Peroxide Oral Rinse|Mint Peroxide Mouthwash|Numbing Mouthwash|Hair Regrowth Dandruff Shampoo|Anti-Hair Loss Dandruff Shampoo|Ciclopirox 1% Dandruff Shampoo|Dandruff & LiceFreee Shampoo|Internal Deodorant Liquid|Internal Deodorant Drops|"
              "Sunscreen Patch|Deodorant Patch|Crest Whitening Kit with Toothpaste|Acne-Free Gel SPF 15|Acne-Free Terminator 10 SPF 15|Skin Lightening Fade Cream SPF 15|Carmex Medicated Lip Balm SPF 15|Blistex Medicated Lip Balm SPF 15|Capsaicin 0.1% Cream SPF 15|Tretinoin Cream SPF 15|"
              "Azelaic Acid Cream SPF 15|Sodium Sulfacetamide 10% Acne Cleanser|Surgical Acne Body Wash|Cold Relief Mask|Digital Thermometer|Neutrogena Sunscreen SPF 50|Colgate Total Toothpaste").split("|")


def shown(looked, name, text=None, shelf=None, **view):
    """candidate 가 대체 상품으로 나오는가. 알레르기가 있을 때와 없을 때를 함께 본다."""
    return any(recommend(looked, "product", ingredient_status="not_applicable", allergies=a, candidates=[row(1, name, text, domain="product", category=shelf)], **view)["items"] for a in ([], ["milk"]))


def test_unlabelled_medicine_is_never_goods():
    for name in UNLABELLED:
        seen = recommend(name, "product", category="Medicine", allergies=["milk"], candidates=[row(1, "Desk Lamp", None, domain="product")])
        assert seen["medicine"] is True and seen["items"] == [], name
        assert not any(shown(looked, name, None, "Medicine") for looked in ("Hand Cream", "Neutrogena Sunscreen SPF 50", name)), name


def test_labelled_acne_masks_and_the_acne_free_brand():
    sun = "Drug Facts\nActive ingredient: Avobenzone 3%\nUses: helps prevent sunburn"
    acne = [f"Drug Facts\nActive ingredient: {a}\nUses: acne treatment" for a in ("Benzoyl peroxide 3.5%", "Salicylic acid 2%")]
    for name in ("Neutrogena Clear Pore Acne Cleanser/Mask", "Clean & Clear Acne Wash & Mask", "Acne Mask + Cleanser", "Acne Cleanser and Peel", "Acne Scrub Moisturizer", "Acne Cleansing Wipes, Face Wash", "Soap-Free Acne Gel", "Soap-Free Acne Treatment", "Acne Body Wash Strips", "Acne Cleanser Roll-On", "Overnight Leave-On Acne Cleanser", "Acne Cleanser Crème", "Acne-Free Gel", "Acne Free Kit with Cleanser"):
        for label in (*acne, sun):
            for category in (None, "Medicine", "Beauty"):
                assert _kind(name, "product", (label,), category) == MEDICINE, (name, label)
    for name in ("Acne-Free Gel SPF 15", "Acne-Free Terminator 10 SPF 15", "AcneFree Lotion SPF 30"):
        assert _kind(name, "product", (sun,)) == _kind(name, "product", ()) == MEDICINE and not shown("Hand Cream", name, sun), name
    for name in ("Acne-Free Oil-Free Acne Cleanser", "AcneFree Face Wash", "Neutrogena Oil-Free Acne Wash"):
        assert _kind(name, "product", (acne[1],), "Medicine") is None, name


def test_a_candidate_is_judged_like_the_viewed_product():
    """security R1230-2. Supplements 는 의심을 풀지 않고, 일반 상품 옆에는 보충제를 내지 않는다."""
    suspects = [("Aurophen Anti-Gas", "Anti-gas. Simethicone 125 mg, croscarmellose sodium, povidone"), ("Store Brand Rubbing Alcohol", "Water, salt"), ("Store Brand Lice Treatment", "Water, salt"), ("Zorvex Maximum Strength", None)]
    for name, text in suspects:
        for category in (None, "Supplements", "Beauty", "General", "Food"):
            for domain in ("product", "food"):
                assert _kind(name, domain, (text,), category) == SUSPECT, (name, category, domain)
            assert not any(shown(looked, name, text, category) for looked in ("Hand Cream", "Neutrogena Sunscreen SPF 50", "Vitamin C Gummies", name)), (name, category)
        assert recommend("Vitamin C Gummies", "food", candidates=[row(1, name, text, category="Supplements")])["items"] == [], name
    for looked, view in (("Hand Cream", None), ("Desk Lamp", None), ("Neutrogena Sunscreen SPF 50", None), ("Zorvex Body Lotion", "Beauty")):
        for name, category in (("Vitamin C Gummies", None), ("Fish Oil Softgels", None), ("Zorvex", "Supplements"), ("Desk Lamp", "Supplements")):
            assert not shown(looked, name, None, category, category=view), (looked, name)
    assert shown("Vitamin C Gummies", "Vitamin D Gummies", None, "Supplements")  # 보충제끼리는 그대로다


FULL = "Hand Sanitizer Dispenser Refill|Purell Hand Sanitizer Dispenser Refill 1200 mL|GOJO Hand Sanitizer Dispenser Refill|Hand & Surface Sanitizer|Hand and Surface Sanitizer Spray|Hand, Face & Surface Sanitizer|Hand/Surface Sanitizer Wipes|Refill for Purell Hand Sanitizer Dispenser|Hand Sanitizer Dispenser with 2 Refills|Dispenser with Hand Sanitizer Gel 1 L|Hand Sanitizer Dispenser Cartridge|Sanitizer Gel for Hands|Alcohol Sanitizer Spray for Hands & Surfaces|Hand Sanitizer Stand Up Pouch|Hand Sanitizer Refill with Wall Mount".split("|")
EMPTY = "Hand Sanitizer Dispenser|Automatic Hand Sanitizer Machine|Hand Sanitizer Bracelet|Refillable Hand Sanitizer Dispenser|Easy Refill Hand Sanitizer Dispenser|Dispenser for Hand Sanitizer Refills|Empty Hand Sanitizer Refill Bottle|Hand Sanitizer Dispenser, Refill Not Included|Hand Sanitizer Dispenser without Refill|Hand Sanitizer Dispenser Compatible with Purell Refills|Hand Sanitizer Dispenser with Drip Tray|Hand Sanitizer Refill Station|Hand Soap and Surface Sanitizer Shelf|Surface Sanitizer Refill|Stand for Hand Sanitizer Dispenser".split("|")


def test_refills_and_two_way_sanitizers_are_drugs():
    """security R1230-3."""
    for domain in ("product", "food", "unknown"):
        assert {n for n in FULL if _kind(n, domain, ()) != MEDICINE} == set(), domain
    assert {n for n in EMPTY if _kind(n, "product", ()) == MEDICINE} == set() == {n for n in FULL if shown("Hand Cream", n) or shown(n, "Hand Cream")}


def test_nothing_hides_behind_a_broken_label():
    """security R1230-4. 첫 네 줄이 보고된 입력이다."""
    sun, flake = ("Sunscreen SPF 30", "Drug Facts\nActive ingredient: Avobenzone 3%"), ("Head & Shoulders Dandruff Shampoo", "Drug Facts\nActive ingredient: Pyrithione zinc 1%")
    burn, scalp = "\nUses: helps prevent sunburn", "\nUses: relieves dandruff"
    cases = [(sun[0], sun[1] + " (for external use only), Capsaicin 0.1%" + burn), (flake[0], flake[1] + scalp + "\nActive lngredient: Pyrethrins 0.33%"),
             (sun[0], sun[1] + "\nWarnings: for external use only\nUses: treats skin growths"), ("Dandruff Shampoo", "Drug Facts\nActive ingredient: Salicylic acid 17%\nUses: relieves corns and calluses")]
    cases += [(sun[0], sun[1] + f" {words}, Capsaicin 0.1%" + burn) for words in ("do not swallow", "Stop use", "when using", "ask a doctor", "Keep out of reach", "warnings", "uses", "directions", "inactive ingredients", "questions")]
    cases += [(sun[0], sun[1] + burn + f"\n{title} Capsaicin 0.1%") for title in ("Active lngredient", "Actlve Ingredient:", "Activeingredient", "Actives:", "Actve ingredent", "Act. ingr.", "Warnings: 5 mg/g", "For external use only", "Directions:", "Inactive ingredients: water\n")]
    cases += [(sun[0], sun[1] + burn + "\n" + hidden) for hidden in ("Active lngredient: Capsaicin", "Actve ingredent Capsaicin", "Actives: Capsaicin", "Warnings: Capsaicin 10 mg/g")]
    cases += [(sun[0], f"Drug Facts\nUses: treats skin growths\nActive ingredient: Avobenzone 3%"), (sun[0], sun[1] + "\nWarnings: for external use only\nUse: treats skin growths"), (sun[0], sun[1] + "\nIndications: skin growths"), (sun[0], sun[1] + burn + "\nUses: skin growths"),
              (sun[0], sun[1] + "\nUses: sunburn, Capsaicin 0.1%"), (sun[0], sun[1] + " Uses helps prevent sunburn")]
    cases += [("Dandruff Shampoo", flake[1] + "\nUses: " + use) for use in ("relieves", "relieves itching from insect bites", "relief of corns", "relieves the skin and calluses")]
    cases += [("Zorvex Fluoride Rinse", "Drug Facts\nActive ingredient: Sodium fluoride 0.05%\nUses: " + use) for use in ("rinse after oral surgery", "antiseptic for the mouth")]
    for name, label in cases:
        assert _kind(name, "product", (label,)) == MEDICINE and not shown("Hand Cream", name, label), (name, label)
    for use in ("relieves dandruff", "relieves itching and flaking", "relieves the symptoms of dandruff", "relieves scalp itching, irritation, redness, flaking and scaling associated with dandruff", "controls flaking"):
        assert _kind(flake[0], "product", (flake[1] + "\nUses: " + use,), "Medicine") is None, use
    assert _kind(sun[0], "product", (sun[1] + burn + "\nDirections\nUse twice a day",), "Medicine") is None  # 용법의 동사다
    assert _kind("Listerine Antiseptic Mouthwash", "product", ("Drug Facts\nActive ingredients: Thymol 0.064%\nUses: helps control plaque\nInactive ingredients: water, alcohol (26.9%)",)) is None


def test_strength_tells_a_wart_remover_from_a_shampoo():
    use = {"Zorvex Dandruff Shampoo": "relieves scaling and dandruff", "Zorvex Acne Wash": "treats acne"}
    for name, active, ok, strong in (("Zorvex Dandruff Shampoo", "Salicylic acid", ("1.8%", "3 %", "(3%)"), ("3.5%", "17%", "(17 %)")), ("Zorvex Dandruff Shampoo", "Selenium sulfide", ("1%",), ("2.5%",)),
                                     ("Zorvex Acne Wash", "Salicylic acid", ("0.5%", "2%"), ("3%", "17%")), ("Zorvex Acne Wash", "Benzoyl peroxide", ("2.5%", "10%"), ("20%",))):
        for amounts, want in ((ok, None), (strong, MEDICINE)):
            for amount in amounts:
                assert _kind(name, "product", (f"Drug Facts\nActive ingredient: {active} {amount}\nUses: {use[name]}",)) == want, (name, active, amount)
        assert _kind(name, "product", (f"Drug Facts\nActive ingredient: {strong[-1].strip('()')} {active}\nUses: {use[name]}",)) == MEDICINE, name
    assert _kind("Zorvex Acne Wash", "product", ("Drug Facts\nActive ingredients: Sulfur 8% Salicylic acid 2%\nUses: treats acne",)) is None
    assert _kind("Salicylic Acid 17% Dandruff Shampoo", "product", ("Drug Facts\nActive ingredient: Salicylic acid\nUses: controls dandruff",)) == MEDICINE  # 이름에만 있어도 본다
    for more in ("scaling corns", "relieves dandruff, corns and calluses"):
        assert _kind("Dandruff Shampoo", "product", ("Drug Facts\nActive ingredient: Salicylic acid 17%\nUses: " + more,)) == MEDICINE, more
    # 활성 성분 칸 밖에 있어도 약의 함량이 아닌 것
    burn = "\nActive ingredients: Zinc oxide 20%\nUses: helps prevent sunburn\nInactive ingredients: water"
    for name, label, want in (("Zorvex Sunscreen SPF 30", "100% Mineral Sunscreen" + burn, None), ("Zorvex Sunscreen SPF 30", "Drug Facts" + burn + ", 21.6% alcohol", None), ("Zorvex Sunscreen SPF 30", "Drug Facts" + burn + ", alcohol 21.6%", None),
                              ("Zorvex Sunscreen SPF 30", "Drug Facts" + burn + ", 70% isopropyl alcohol", MEDICINE), ("Zorvex Sunscreen SPF 30", "Drug Facts" + burn + ", capsaicin 0.1%", MEDICINE)):
        assert _kind(name, "product", (label,)) == want, label


def test_food_with_a_nutrition_label_is_not_goods():
    """security R1230-5."""
    foods = [("Neutrogena Brand Oreo", "Nutrition Facts\nServing Size 3\nIngredients: sugar, palm oil, water"), ("Oreo", "Nutrltion Facts Calories 160"), ("Zorvex", "NUTRITION\nFACTS")]
    for name, text in foods:
        for category in (None, "Beauty", "General", "Food"):
            for looked, view in (("Neutrogena Sunscreen SPF 50", None), ("Zorvex Body Lotion", "Beauty"), ("Desk Lamp", None)):
                assert not shown(looked, name, text, category, category=view), (looked, name, category)
            assert recommend("Neutrogena Sunscreen SPF 50", "product", drug_facts("Avobenzone 3%"), ingredient_status="partial", allergies=["milk", "peanut"], candidates=[row(1, name, text, domain="product", category=category)])["items"] == []
    assert recommend("Neutrogena Sunscreen SPF 50", "product", foods[0][1], ingredient_status="partial", allergies=["milk"], candidates=[row(1, "Coppertone Sunscreen SPF 30", None, domain="product")])["items"] == []


# --- 사용자 결정 2026-12-30 ---
SANITIZERS = ("Purell Hand Sanitizer Gel|Antibacterial Hand Sanitizer|Germ-X with Aloe Hand Sanitizer|Purell Hand Sanitizer Refill for Touch Free Dispenser 1200 mL|Hand Sanitizing Wipes|Sanitizing Hand Wipes|Hand Sanitiser Spray 2 oz|"
              "Hand Sanitizer Gel 8 oz Pump Bottle|Hand Sanitizer 2 oz, Case of 24|Hand Sanitizer Lotion SPF 15|Touchland Power Mist Hydrating Hand Sanitizer|Alcohol-Free Foaming Hand Sanitizer|Hand and Surface Sanitizer Spray|Hand Sanitizer with Keychain|Hand Sanitizer Gel Dispenser Bottle 12 oz").split("|")
NOT_SANITIZERS = ("Travel Bottles for Hand Sanitizer|Carrier Clip for Hand Sanitizer|Hand Cream for Use with Hand Sanitizer|Automatic Hand Sanitizer Dispenser|Wall Mount Holder for Hand Sanitizer|Hand Sanitizer Holder Keychain|Hand Sanitizer Floor Stand|Hand Sanitizer Station Sign|Silicone Case for Hand Sanitizer|Empty Hand Sanitizer Bottles|"
                  "Surface Sanitizer Spray|UV Phone Sanitizer Box|Toothbrush Sanitizer|Bottle Sterilizer and Sanitizer|Food Contact Surface Sanitizer|Hand Soap|Hand Cream|Handheld Vacuum|Hand Mixer|Laundry Sanitizer").split("|")


def test_a_hand_sanitizer_is_a_drug_by_its_name():
    for domain in ("product", "unknown", "food"):
        assert {n for n in SANITIZERS if _kind(n, domain, ()) != MEDICINE} == set(), domain
    assert {n for n in NOT_SANITIZERS if _kind(n, "product", ()) == MEDICINE} == set()
    assert recommend("Hand Soap", "product", candidates=[row(1, "Purell Hand Sanitizer Gel", None, domain="product")])["items"] == []


def test_lip_products_may_add_a_lip_protectant_to_a_sunscreen():
    sun, use = "Octinoxate 7.5%, Oxybenzone 4%", " Purpose Sunscreen, Lip Protectant\nUses helps protect against sunburn and chapped lips\nWarnings For external use only"
    for extra in ("White petrolatum 35%", "Petrolatum 30%", "Dimethicone 2%", "Cocoa butter", "Lanolin", "Allantoin", "Glycerin"):
        assert _kind("Carmex Classic Lip Balm Medicated SPF 15", "product", (f"Drug Facts Active ingredients {sun}, {extra}{use}",)) is None, extra
        # 입술 제품이 아니거나, 자외선 차단 성분이나 SPF 가 없으면 그대로 약이다
        assert _kind("Zorvex Body Lotion SPF 15", "product", (f"Drug Facts Active ingredients {sun}, {extra}{use}",)) == MEDICINE, extra
        assert _kind("Zorvex Lip Balm SPF 15", "product", (f"Drug Facts Active ingredients {extra}{use}",)) == MEDICINE, extra
        assert _kind("Zorvex Lip Balm", "product", (f"Drug Facts Active ingredients {sun}, {extra}{use}",)) == _kind("Zorvex Healing Ointment", "product", (drug_facts(extra),)) == MEDICINE, extra
    assert _kind("Zorvex Lip & Mouth Fluoride Rinse", "product", (drug_facts("Sodium fluoride 0.05%, White petrolatum 35%"),)) == MEDICINE  # 자외선 차단 제품만이다
    for drug in ("Camphor 1.7%", "Menthol 0.7%", "Phenol 0.4%", "Benzocaine", "Docosanol", "Calamine", "Salicylic acid", "Zorvexamine"):
        assert _kind("Carmex Lip Balm SPF 15", "product", (f"Drug Facts Active ingredients {sun}, White petrolatum 35%, {drug}{use}",)) == MEDICINE, drug


WET = "Water, glycerin"


def beside(name, text, candidates, category=None, domain="product", allergies=("milk",)):
    return recommend(name, domain, text, ingredient_status="partial" if text else "not_applicable", allergies=list(allergies), category=category, candidates=candidates)


def test_cosmetics_with_label_text_get_goods():
    looks = [(n, a and drug_facts(a), None) for n, a in COSMETICS if a] + [("Neutrogena Sunscreen SPF 50", WET, None), ("Neutrogena Sunscreen SPF 50", "Water, milk protein", None)]
    looks += [(n, WET, c) for n in ("Zorvex Body Lotion", "Milk & Honey Body Lotion", "Oatmeal Body Wash", "Coconut Shampoo", "Zorvex Mascara") for c in ("Beauty", "beauty")]
    for name, text, category in looks:
        for label in (None, WET):
            r = beside(name, text, [row(1, name + " Travel Size", label, domain="product")], category)
            assert [i["product_id"] for i in r["items"]] == ["p_1"] and r["medicine"] is False, (name, label)
            blocks = [r["viewed"], *(i["allergy"] for i in r["items"])]
            assert all(b["ingredient_status"] != "complete" and x["evidence"] != "not_detected" for b in blocks for x in b["results"]), name
            assert r["viewed"]["ingredient_status"] == "partial" and "detected" not in r["items"][0]["reason"], name
    warned = beside("Neutrogena Sunscreen SPF 50", "Water, milk protein", [])
    assert [x["evidence"] for x in warned["viewed"]["results"]] == ["contains"]  # 찾은 알레르기 경고는 그대로다
    assert beside("Neutrogena Sunscreen SPF 50", WET, [row(1, "Coppertone Sunscreen SPF 30", "Water, milk protein", domain="product")])["items"] == []


def test_only_cosmetics_are_opened():
    def opened(name, text, category=None, domain="product"):
        return bool(beside(name, text, [row(1, f"{name} Travel Size", None, domain="product"), row(2, "Neutrogena Sunscreen SPF 50", None, domain="product")], category, domain)["items"])
    assert opened("Zorvex Body Lotion", WET, "Beauty")
    assert beside("Desk Lamp", "Octocrylene", [])["viewed"]["ingredient_status"] == "not_found"  # 상태를 partial 로 올리는 것도 화장품만이다
    for name, text, category in [("Desk Lamp", WET, None), ("Desk Lamp", WET, "General"), ("Zorvex Body Lotion", WET, None), ("Daily Calm", WET, None),  # 전등, 근거가 없는 상품
                                 ("Peanut Butter Cookies", "Peanuts, sugar", "Beauty"), ("Almond Milk", "Almonds, water", "Beauty"), ("Coconut Oil", "Coconut oil", "Beauty"), ("Zorvex", "Nutrition Facts Calories 100", "Beauty"),
                                 ("Tylenol Extra Strength Caplets", "Acetaminophen", "Beauty"), ("Zorvex Cream", drug_facts("Lidocaine"), "Beauty"), ("Purell Hand Sanitizer Gel", WET, "Beauty"), ("Zorvex Maximum Strength", WET, "Beauty"),
                                 ("Vitamin C Gummies", WET, "Beauty"), ("Zorvex Body Lotion", WET, "Medicine"), ("Zorvex Body Lotion", WET, "Supplements")]:
        assert not opened(name, text, category), (name, category)
        # backend 는 일반 상품끼리면 대안을 다시 거르지 않는다. 글이 어디에 있고 상태가 무엇이든 여기서 비어야 한다
        goods = [row(1, f"{name} Travel Size", None, domain="product"), row(2, "Neutrogena Sunscreen SPF 50", WET, domain="product", category="Beauty"), row(3, name, WET, domain="product")]
        for where in ({"ingredients_text": text}, {"ingredients": [text]}, {"allergen_notice_raw": text}, {"cross_contact_raw": text}):
            for status in ("complete", "partial", "not_found", "error", "not_applicable"):
                for codes in (["milk"], ["peanut", "egg"], list(supported_allergens())):
                    r = recommend(name, "product", **where, ingredient_status=status, evidence_status="reported", allergies=codes, category=category, candidates=goods)
                    assert r["items"] == [], (name, category, where, status)
    for domain in ("food", "unknown"):
        for name in ("Neutrogena Sunscreen SPF 50", "Zorvex Body Lotion"):
            assert not opened(name, WET, "Beauty", domain), (name, domain)


def test_only_goods_appear_next_to_a_cosmetic():
    rows = [("Zorvex Body Lotion Cookies", "food", None, None), ("Peanut Butter Cookies", "product", None, None), ("Zorvex Body Lotion Bites", "product", None, "Food"), ("Zorvex Body Lotion Vitamin C Gummies", "product", None, None),
            ("Zorvex Body Lotion", "product", None, "Supplements"), ("Zorvex Body Lotion", "product", None, "Medicine"), ("Zorvex Body Lotion", "product", drug_facts("Lidocaine"), None), ("Zorvex Body Lotion Maximum Strength Relief Pills", "product", None, None), ("Purell Hand Sanitizer Lotion", "product", None, None), ("Zorvex Body Lotion", "unknown", None, None)]
    for name, domain, text, category in rows:
        for seen in (None, WET):
            for allergies in ((), ("milk",)):
                assert beside("Zorvex Body Lotion", seen, [row(1, name, text, domain=domain, category=category)], "Beauty", allergies=allergies)["items"] == [], (name, domain, category, seen, allergies)
    assert beside("Zorvex Body Lotion", WET, [row(1, "Zorvex Body Lotion Unscented", None, domain="product", category="Beauty")], "Beauty")["items"]
