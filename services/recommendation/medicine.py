"""약과 보충제 구분(사용자 결정 2026-12-29). 보충제는 식품처럼 검사하고 추천하며, 약은 추천하지 않고 찾은 알레르기만 경고한다.

근거(미국): 보충제는 식품으로 보고(21 U.S.C. 321(ff)) 식품처럼 9종을 표시해야 한다(21 U.S.C. 343(w), FDA 식품 알레르기 Q&A 5판 B.1·E.1). 처방약과 일반의약품에는 그 의무가 없다(같은 문서 B.14).
보충제의 전체 성분은 Supplement Facts 표와 그 밖의 성분 목록을 둘 다 봐야 알 수 있다(같은 문서 E.2). https://www.fda.gov/media/117410/download
라벨 제목은 약이 'Drug Facts'와 'Active ingredient(s)'(21 CFR 201.66(c)), 보충제가 'Supplement Facts'(21 CFR 101.36(e))다.
라벨 문구가 상품명보다 우선이고, 약인지 보충제인지 애매하면 약이다. 영어만 본다.
화장품처럼 쓰는 여섯 종류(is_cosmetic)는 라벨의 활성 성분이 모두 그 종류의 허용 목록에 있으면 Drug Facts 가 있어도 일반 상품이다(사용자 결정 2026-12-29).
이름 목록에 없는 상품은 SUSPECT 로 거른다: 약다운 표현이 있으면 추천하지 않고 '감지 안 됨'도 내지 않지만, 확실하지 않으므로 medicine 은 아니다.
"""
from __future__ import annotations

import re

from .allergens import MAX_INGREDIENTS_RAW, _clean, _denials, _statements
from .label_gate import SOFT

MEDICINE, SUPPLEMENT, SUSPECT = "medicine", "supplement", "suspect"
_OTHER = re.compile(r"\bother\s+ingredients?\s*:", re.I)  # 보충제 라벨에서 표에 없는 성분을 적는 제목이다(21 CFR 101.4(g))


def _re(*parts: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{'|'.join(' '.join(p.split()) for p in parts)})\b")


# 사진에서 서로 바뀌어 읽히는 글자를 하나로 본다('Active lngredient', 'Druq Facts')
_ALIKE = str.maketrans("l1|!jq90oe5$v", "iiiiiggcccssu")


def _shape(text: str) -> str:
    return re.sub(r"[\W_]+", " ", _clean(text)[0].replace(SOFT, "").lower().translate(_ALIKE)).strip()


_DRUG_LABEL = _re(rf"{_shape('drug')} ?{_shape('facts')}?", rf"{_shape('active')} ?{_shape('ingredient')}s?")  # _shape() 를 거친 글에서 찾는다. 'inactive ingredients' 는 낱말 경계 때문에 걸리지 않는다
# 약 라벨의 다른 부분(21 CFR 201.66(c)(3)~(5)). 'All Purpose Flour' 는 아니다
_DRUG_PANEL = _re(r"temporarily relie\w+", r"stop use and ask", r"(?<!all )(?<!multi )(?<!general )(?<!dual )(?<!special )purposes?(?! (?:of|is|for|flour)\b)(?: \w+){0,12}? uses?")
_SUPPLEMENT_LABEL = _re(r"supplement ?facts?")
_NUTRITION_LABEL = _re(rf"{_shape('nutrition')} ?{_shape('facts')}")
_INACTIVE = _re(r"inactive ?ingredients?")

# 식품, 보충제, 화장품에도 쓰는 성분은 넣지 않는다(_ACTIVE). 성분 글에서도 찾는다
_DRUG = _re(
    r"acetaminophen|paracetamol|ibuprofen|naproxen|aspirin|diphenhydramine|loratadine|desloratadine|cetirizine|levocetirizine|fexofenadine|chlorpheniramine",
    r"dextromethorphan|guaifenesin|pseudoephedrine|phenylephrine|oxymetazoline|doxylamine|famotidine|omeprazole|esomeprazole|lansoprazole|bismuth subsalicylate",
    r"loperamide|bisacodyl|sennosides?|docusate|polyethylene glycol 3350|meclizine|dimenhydrinate|hydrocortisone|benzocaine|lidocaine|pramoxine|bacitracin|neomycin",
    r"clotrimazole|miconazole|terbinafine|tolnaftate|ketotifen|olopatadine|fluticasone|triamcinolone|budesonide|diclofenac|minoxidil|benzoyl peroxide|nicotine",
    r"levonorgestrel|norgestrel|naloxone|epinephrine|ephedrine|adapalene|ketoconazole|carbamide peroxide|povidone iodine|chlorhexidine|phenazopyridine|cimetidine|azelastine|docosanol|butenafine|tioconazole|permethrin",
    r"tetrahydrozoline|naphazoline|(?:brom|dexbrom)?pheniramine|triprolidine|selenium sulfide|dyclonine|dibucaine|tetracaine|polymyxin|pyrantel|orlistat|ranitidine|(?:magnesium|trolamine) salicylate|undecylenic acid|pamabrom|hydroquinone")
# 성분으로는 식품과 보충제에도 쓰지만 이 이름이면 약인 것
_DRUG_FORM = _re(r"iodine tincture|tincture of iodine", r"zinc oxide (?:\w+ )?(?:cream|ointment|paste|\d+)", r"magnesium citrate (?:\w+ )?(?:oral|saline|laxative|solution)")
# 띄어쓰기는 있어도 없어도 된다('ExLax', 'Ben-Gay', 'Day Quil')
_BRAND = _re(*(p.replace(" ", " ?") for p in (
    r"tylenol|advil|motrin|aleve|excedrin|midol|benadryl|claritin|zyrtec|xyzal|flonase|nasacort|afrin|sudafed|mucinex|robitussin|tussin|delsym|day quil|ny quil|zzz quil|thera flu",
    r"alka seltzer|tums|rolaids|mylanta|maalox|gaviscon|pepcid|prilosec|nexium|zantac|pepto(?: bismol)?|imodium|gas x|dulcolax|miralax|ex lax|colace|senokot|dramamine|bonine|unisom",
    r"neosporin|polysporin|cortizone|lotrimin|lamisil|monistat|voltaren|ben gay|icy hot|bio freeze|aspercreme|salonpas|vicks|ricola|cepacol|chloraseptic|orajel|abreva",
    r"preparation h|visine|zaditor|pataday|systane|nicorette|zicam|cold eeze|oscillococcinum",
    r"allegra|bayer|prevacid|tagamet|zegerid|coricidin|dimetapp|triaminic|mylicon|emetrol|kaopectate|phazyme|astepro|rhinocort|chlor trimeton|alavert|nasal crom|sinex|pamprin|bufferin|anacin|doan s|ecotrin",
    r"tiger balm|sominex|nytol|tinactin|anbesol|opill|narcan|primatene|bronkaid|differin|nizoral|desitin|debrox|betadine|hibiclens",
    r"percogesic|aller clear|aller tec|aller flo|wal (?:zyr|itin|fex|dryl|phed|tussin|profen|som)|contac|comtrex|actifed|drixoral|cheracol|creomulsion|sine off|neo synephrine|nasonex|little (?:remedies|noses)|pedia care|pedia lax|triacting",
    r"vanquish|ascriptin|norwich aspirin|capzasin|absorbine|blue emu|sportscreme|flexall|stopain|australian dream|penetrex|theragesic|flanax|arnicare|boiron|hyland s|similasan|rohto|lumify|naphcon|opcon|alaway|thera ?tears|genteal|murine|blink (?:tears|gel)",
    r"citrucel|metamucil|fibercon|perdiem|fletcher s laxative|phillips (?:laxative|milk of)|correctol|surfak|purelax|smooth move|nauzene|gelusil|titralac|bromo seltzer|brioschi|cystex|uristat|diurex|vagisil|vagistat|gyne lotrimin",
    r"luden s|sucrets|fisherman s friend|cepastat|zilactin|kank a|gly oxide|peroxyl|herpecin|campho phenique|anusol|nupercainal|recticare|desenex|micatin|cruex|zeasorb|fungi (?:nail|cure)",
    r"simply sleep|no doz|vivarin|nicoderm|habitrol|bactine|solarcaine|dermoplast|lanacane|cortaid|caladryl|calagel|ivarest|tecnu|zanfel|gold bond|balmex|butt paste|triple paste|a d (?:original )?(?:ointment|diaper)|panoxyl|stridex|clearasil",
    r"acne ?free|duofilm|compound w|dr scholl s (?:corn|callus|wart)|rogaine|selsun|denorex|nix (?:lice|creme)|rid lice|vamousse|swim ear|auro dri")),
    # 흔한 낱말이기도 한 상표는 약다운 말이 함께 있을 때만이다('Refresh Rate Monitor', 'Halls Original Beer Cheese')
    r"halls (?:\w+ ){0,4}(?:cough|menthol|drops?|relief|throat|sugar free|breezers|lozenges?|strength)", r"refresh (?:tears|plus|optive|celluvisc|lubricant|eye|relieva)", r"fleet (?:\w+ ){0,2}(?:enemas?|laxative|glycerin)",
    r"tucks (?:\w+ ){0,2}(?:pads|medicated|hemorrhoid\w*|cooling)", r"goody ?s (?:\w+ ){0,3}(?:headache|powders?|strength|pain)", r"(?:st|saint) joseph (?:\w+ ){0,3}(?:aspirin|dose|\d+ ?mg)",
    r"clear eyes (?:\w+ ){0,2}(?:redness|drops?|relief|itchy|dry)", r"plan b (?:one step|emergency)", r"azo (?:\w+ ){0,2}(?:urinary|pain|standard)", r"bc (?:\w+ )?(?:powders?|headache|aspirin)")
_COMMON_BRAND = _re(r"halls|refresh|fleet|tucks|goody ?s|(?:st|saint) joseph|clear eyes|plan b|azo")
# 무엇에 쓰는지로 약임을 알 수 있는 말. 'pain', 'cold', 'allergy', 'drops' 만으로는 약이 아니다('Pain au Chocolat', 'Cold Brew', 'Allergy Friendly')
_USE = _re(
    r"(?:pain|fever|cough|flu|allerg(?:y|ies)|sinus|itch|gas|heartburn|indigestion|stomach|tummy|digestive|nausea|headache|migraine|constipation|diarrhea|acid|congestion|mucus|cramps?|throat|"
    r"hemorrhoid|muscle|joint|arthritis|toothache|menstrual)(?: \w+){0,2} (?:relie(?:f|ver|vers|ving|ves)|reduc(?:er|ers|ing)|remed(?:y|ies)|medicines?|medications?|suppressants?)",
    r"pain (?:and )?fever", r"(?<!hot )cold (?:relief|remedy|medicine|symptoms?|sore|syrup|liquid|tablets?|caplets?)", r"severe cold|multi symptom|chest congestion|gas drops", r"cough(?:s|ing)?", r"flu(?! fighter)", r"sore throat", r"(?:throat|menthol) (?:drops?|lozenges?|spray|syrup)",
    r"allergy (?:tablets?|caplets?|capsules?|softgels?|gelcaps?|liquid|syrup|symptoms?|eye|nasal|spray|d|24)", r"(?:24 (?:hour|hr)|24hr|children s|indoor outdoor|all day) allergy",
    r"pain ?killers?(?! (?:cocktail|mocktail|mix|mixer|rum|punch|drink))", r"antacids?|laxatives?|decongestants?|antihistamines?|expectorants?|analgesics?|stool softeners?|acid controller",
    r"anti ?diarrheals?|anti ?itch|anti ?fungals?|antiseptics?|(?:triple|first aid) antibiotic|anti ?nausea|motion sickness|upset stomach|homeopathic|medicated|medications?",
    r"(?:children s|kids|infants?|over the counter|otc) medicines?", r"eye ?drops?|ear ?drops?|artificial tears|lubricant eye|eye ointment|nasal (?:spray|decongestant|mist)",
    r"ointments?|suppositor(?:y|ies)|calamine|milk of magnesia|castor oil|(?<!food grade )mineral oil|epsom salts?|senna|diaper rash|athlete s foot|jock itch|(?:wart|callus) removers?|acne treatment|burn (?:cream|gel)")
# 손 소독제는 이름만으로 약이다(사용자 결정 2026-12-30). 'Surface Sanitizer', 'Phone Sanitizer' 와 담거나 거는 빈 물건은 아니다
_SANITIZER = _re(r"hands?(?: and(?: \w+){1,2}){0,3} saniti[sz](?:ers?|ing)", r"saniti[sz](?:ers?|ing) hands? (?:wipes?|gels?|sprays?|foams?|lotions?|rubs?)")
_SANITIZER_FOR_HANDS = _re(r"saniti[sz](?:ers?|ing)(?: \w+){0,3} for (?:\w+ and )?hands?")
_SANITIZER_GEAR = _re(r"(?<!pump )dispensers?(?! bottles?)|holders?|stands?(?! up)|stations?|mounts?|brackets?|racks?|cadd(?:y|ies)|key ?chains?|lanyards?|sleeves?|signs?|stickers?|(?:silicone|travel|carrying) cases?")
_REFILL = _re(r"(?<!no )(?<!without )(?:refills?|cartridges?)(?! (?:not|sold)\b)")
# 약이 아닌 물건. 'dispenser', 'bottle', 'kit', 'ball', 'cap', 'case' 는 약의 포장이기도 해서 넣지 않는다
_THING = _re(r"(?:heating pad|massager|humidifier|vaporizer|pillow|brace|insole|purifier|cabinet|organizer|device|machine|book|sock|compression|bracelet|thermometer|toy|costume|mug|shirt|cutting board|"
             r"cushion|hat|mask|glasses|gloves?|belt|strap|comb|wrist ?band|band(?! aid)|wrap|poster|shoe|slipper|chair|stool(?! softener)|blanket|mattress|palette|dvd|vinyl|cd|mat|lamp|filter|tool)s?|empty|(?:relief|ice|cooling) cap",
             r"(?:medicine|pill) (?:ball|dropper|spoon|syringe|cutter|crusher)s?")
_CONTAINER = _re(r"(?:medicine|pill) (?:dispenser|bottle|box|case|cup)s?")  # 약의 포장이기도 해서 'Cough Medicine, Case of 12' 의 용도 말은 지우지 못한다
_DOSED = _re(r"packets?|liquid|drops?|caplets?|tablets?|capsules?|soft ?gels?|lozenges?|syrup|shampoo|ointment|\d+ ?mg")  # 물건 말이 함께 있어도 약이다
_DEVICE = _re(r"vicks (?:(?!vapo(?!rizer))\w+ )*?(?:humidifier|vaporizer|thermometer|purifier|fan|filter)s?")  # 약 상표로 파는 기기

_NUTRIENT = (r"vitamins?|multi ?vitamins?|prenatal|melatonin|probiotics?|prebiotics?|omega ?3(?: 6 9)?|dha|epa|collagen|magnesium|calcium|zinc|iron|potassium|selenium|chromium|iodine|biotin|"
             r"folic acid|folate|niacin|b ?12|coq ?10|glucosamine|chondroitin|msm|creatine|bcaa|electrolytes?|fiber|elderberry|apple cider vinegar|ashwagandha|lutein|hyaluronic acid|l theanine|5 htp")
_HERB = (r"turmeric|curcumin|echinacea|ginseng|ginkgo|garlic|ginger|psyllium|flax ?seed|saw palmetto|milk thistle|valerian|chamomile|berberine|quercetin|nac|resveratrol|spirulina|chlorella|moringa|"
         r"maca|cranberry|enzymes?|lactase|mushrooms?|lion s mane|reishi|cordyceps|inositol|choline|kelp|primrose|black seed|oregano|coconut|mct|olive|borage|amino acids?|l \w+|cinnamon|beet ?root|"
         r"green tea|dandelion|rhodiola|fenugreek|nettle|hawthorn|astragalus|holy basil|boswellia|charcoal|bee pollen|royal jelly|propolis|protein|greens")
_HARD = r"soft ?gels?|caplets?|gel ?caps?|liqui ?gels?|veg(?:gie|etarian)? ?cap(?:sule)?s?"
_PILL = r"capsules?|tablets?|pills?|chewables?"
_SUBSTANCE = _re(_NUTRIENT, _HERB)
# 식품 이름으로는 쓰지 않는 원료. 식품 말이 함께 있으면('Lion's Mane Coffee') food_types.py 가 식품으로 본다
_ONLY_SUPPLEMENT = _re(r"choline|quercetin|berberine|saw palmetto|milk thistle|nac|alpha lipoic(?: acid)?|primrose|resveratrol|curcumin|lion s mane|digestive enzymes?|echinacea|ginkgo|valerian|st john s wort|rhodiola|"
                       r"lactobacillus|bifidobacterium|boswellia|black cohosh|5 htp|krill|ashwagandha|creatine|bcaa|melatonin|lysine|synbiotics?|cissus|l (?:glutamine|carnitine|arginine|theanine|tyrosine|citrulline|tryptophan)|beta alanine|taurine|gaba|"
                       r"sam e|dhea|astaxanthin|ubiquinol|coq ?10|psyllium|sea moss|shilajit|chlorophyll|chlorella|spirulina|moringa|maca|"
                       r"inositol|goat weed|reishi|cordyceps|chaga|maitake|colostrum|hmb|cla|d mannose|bee pollen|royal jelly|tongkat ali|policosanol|phosphatidylserine|pycnogenol|bacopa|gotu kola|tribulus|dim|pqq|nmn|nad|nicotinamide|fisetin|"
                       r"serrapeptase|bromelain|pancreatin|ox bile|betaine|borage oil|black seed oil|cat s claw|devil s claw|white willow|feverfew|butterbur|kava|passion ?flower|skullcap|activated charcoal|bentonite|colloidal silver|boron|"
                       r"molybdenum|strontium|phenylalanine|methionine|cysteine|ornithine|eaas?|ketones?|keratin|zeaxanthin|bilberry|schisandra|triphala|shatavari|mucuna|guggul|forskolin|garcinia|yohimbe|huperzine|vinpocetine|alpha gpc|citicoline|"
                       r"dmae|rutin|bioflavonoids|horsetail|hawthorn|astragalus|omega(?: 3)?(?! (?:3 )?(?:eggs?|enriched))|flora|"
                       r"\w+ (?:picolinate|glycinate|bisglycinate|gluconate|orotate|malate|taurate|threonate|chelate)|"  # 미네랄 염의 이름은 식품 이름에 쓰지 않는다
                       r"(?:wo)?men ?s (?:multi|once|one|daily|50|40|18)|once daily|high absorption|hydration (?:multiplier|mix|packets?)|amino energy|daily (?:cleanse|greens|multi)|green superfood|kids formula")
# 보충제만 파는 상표. 식품 말이 함께 있으면('Garden of Life Protein Bar') 식품으로 본다
_SUPPLEMENT_BRAND = _re(r"nature made|nature s (?:bounty|way|plus|truth)|vitafusion|smarty ?pants|flintstones|nordic naturals|garden of life|align|natrol|qunol|doctor s best|solgar|thorne|ritual|goli|vital proteins|bloom nutrition|natural vitality|"
                        r"relaxium|focus factor|neuriva|balance of nature|host defense|freshcap|stresscare|gaia herbs|country life|citracal|caltrate|slow fe|carlson|pure encapsulations|hum nutrition|love wellness|renew life|spring valley|21st century|gnc|"
                        r"puritan s pride|jarrow|life extension|bluebonnet|mega ?food|new chapter|rainbow light|source naturals|nutricost|bulk ?supplements|sports research|twinlab|metagenics|designs for health|nutrafol|viviscal|horbaach|carlyle|sundown|"
                        r"schiff|mega ?red|digestive advantage|florastor|tru ?nature|ester c|alive|cellucor|muscletech|kaged|dymatize|hydroxycut|lipozene|golo")
_SELF = _re(r"extract \d+ ?mg", r"melatonin|multi ?vitamins?|glucosamine|coq ?10|creatine (?:monohydrate|powder|hcl)|bcaa powder|ashwagandha (?:root|extract|powder)|(?<!in )fish oil|cod liver oil|krill oil|milk thistle|(?:dietary|herbal) supplements?",
            r"centrum|emergen c|airborne|osteo bi flex|move free|culturelle|prevagen|preservision|ocuvite|(?:pre|post) ?workout|elderberry syrup|(?:men s|women s|kids|adult|daily) multi",
            r"(?:reishi|cordyceps|chaga|lion s mane|maitake) mushroom (?:extract|powder|complex)", r"olly|benefiber|beano|lactaid (?:fast|caplets?|chewables?|original strength)|ag1|athletic greens|viactiv|one a day|liquid i v|lmnt|nuun|c4 (?:original|sport|ripped|ultimate|energy)|amino energy|amazing grass|juice plus|turkey tail|red yeast rice|barlean s|sambucol|zarbee s",
            r"(?:magnesium|vitamin|collagen|creatine|fiber|probiotic) (?:\w+ )?drink mix",
            r"(?:oil|vinegar|turmeric|garlic|ginger|cinnamon) (?:\d+ )?\d+ ?(?:mg|mcg|iu)")  # 'Coconut Oil 1,000 mg'. 용량이 바로 뒤에 올 때만이다
# 'Tongkat Ali Extract'. 향으로 쓰는 추출물은 식품이다
_EXTRACT = re.compile(r"^(?!.*\b(?:vanilla|almond|lemon|orange|lime|(?:pepper|spear)?mint|coconut|maple|rum|brandy|anise|coffee|malt|yeast|beef|butter|root beer|banana|strawberry|raspberry|cherry|cinnamon|hazelnut|walnut|chocolate|vegetable|baking|flavou?r)\b).*\bextract\b")
_NUTRIENT_RE, _ANY_FORM = _re(_NUTRIENT), _re(_HARD, _PILL, r"gumm(?:y|ies)|chews?|drops?|lozenges?|tinctures?")
_SWALLOWED = _re(_HARD, _PILL, r"tinctures?")
# 사탕이나 과자로도 흔한 원료는 뺀다('Ginger Chews', 'Cinnamon Drops'). 구미는 생강과 크랜베리도 보충제로 흔하다
_HERB_GUMMY = re.compile(rf"\b(?!(?:coconut|cinnamon|olive|protein|mct)\b)(?:{_HERB}|sea moss|chlorophyll)\b.*\bgumm(?:y|ies)\b")
_HERB_CHEW = re.compile(rf"\b(?!(?:coconut|cinnamon|olive|protein|mct|ginger|garlic|cranberry|mushrooms?|chamomile|greens|green tea)\b)(?:{_HERB}|sea moss|chlorophyll)\b.*\b(?:chews?|drops?)\b")
_HARD_RE, _PILL_RE, _DOSE = _re(_HARD), _re(_PILL), re.compile(r"\b\d+ ?(?:mg|mcg|iu)\b")
_SLEEP, _LOZENGE = _re(r"sleep aids?"), _re(r"lozenges?")
_CANDY = r"coffee|espresso|nespresso|lavazza|bouillon|cappuccino|latte|cand(?:y|ies)|fruit snacks?"  # 커피 캡슐, 사탕
_FOOD, _FOOD_FORM = _re(_CANDY, r"chocolates?|cocoa|mints?"), _re(_CANDY)  # 영양소와 제형이 함께 있으면 chocolate 과 mint 는 맛이다('Calcium Chocolate Chews')

# 성분 이름 없이 효능만 적은 이름('Joint Support', 'Omega Brain Health')
_BENEFIT = _re(r"(?:joint|brain|immun(?:e|ity)|heart|bone|gut|digestive|liver|eye|vision|prostate|urinary|bladder|kidney|thyroid|adrenal|cardiovascular|cognitive|memory|mood|stress|sleep|hormone|menopause|"
               r"blood sugar|metabolism|respiratory|lung|skin|hair|nail|muscle|nerve|omega|(?:wo)?men s|(?:wo)?mens)(?: \w+)? (?:support|health|formula|complex|defen[cs]e|boost(?:er)?|wellness|balance|function|strength)",
               r"hair skin (?:and )?nails?", r"b ?complex", r"weight loss", r"fat burners?", r"nootropics?", r"testosterone", r"super ?greens|greens powder", r"amino acids?")
_EFFECT_FORM = re.compile(rf"\b(?:sleep|beauty|stress|calm|focus|immunity|detox) (?:{_HARD}|{_PILL}|gumm(?:y|ies)|chews?|drops?)\b")

# --- 약으로 의심되는 표현. 이름 목록에 없는 약을 거른다 ---
_SYMPTOM = _re(r"(?:head|back|stomach|tooth|ear|body) ?aches?|migraines?|nausea|vomiting|heartburn|reflux|indigestion|constipation|diarrhea|hemorrhoid(?:s|al)?|arthritis|insomnia|sinus(?! clearing)|congestion|cramps?|menstrual|"
               r"fever(?! tree)|itch(?:y|ing)?|rash|eczema|psoriasis|acne|warts?|fung(?:al|us)|lice|ringworm|infections?|sore (?:throat|muscles?)|(?:canker|cold) sores?|teething(?! (?:crackers?|wafers?|biscuits?|rusks?|snacks?))|bloating|motion sickness|dry eyes?|ear ?wax|acid control|stool softeners?|(?:chest|head|severe) cold|"
               r"allerg(?:y|ies)(?! (?:friendly|free|safe|aware|conscious|smart))|pain(?! (?:au|aux|a|de|d|perdu|grille|complet)\b)|(?:quit|stop) smoking|contracepti(?:ve|on)|relie(?:f|ver|vers|ves)(?! pitcher)|remed(?:y|ies)|antacid|laxative|corn removers?|alertness aid|pinworms?|canker|gripe water|rubbing alcohol|gentian violet|drowsy|medicines?(?! man)")
# 일반 상품에서도 이 말 하나로 약을 의심할 증상. 'Relief', 'Pain', 'Allergy' 는 베개와 완구에도 쓴다
_SURE_SYMPTOM = _re(r"(?:head|back|stomach|tooth|ear) ?aches?|migraines?|nausea|heartburn|constipation|diarrhea|hemorrhoid(?:s|al)?|lice|ringworm|warts|corn removers?|laxative|antacid|(?:pink|dry|itchy) eyes?(?! (?:shadow|liner|makeup|mask))|alertness aid|pinworms?|canker|eczema|gripe water|rubbing alcohol|medicines?")
_STRENGTH = _re(r"(?:extra|maximum|max|ultra|regular|prescription|clinical) strength", r"\d+ ?(?:hr|hrs|hour|hours)(?! (?:slow|smoked|ferment\w*|marinat\w*|aged|proof\w*|cook\w*|simmer\w*|brew\w*|steep\w*|cold|roast\w*|energy))",
                r"(?:fast|quick|rapid) (?:acting|act|dissolv\w+|release)(?! (?:\w+ )?yeast)", r"low dose")
_DRUG_WORD = _re(r"non ?drowsy|oral (?:solution|suspension|liquid)|enemas?|orally|disintegrating|enteric|(?:extended|delayed|immediate|sustained) release|quick ?caps|(?:safety |enteric )?coated (?:tablets?|aspirin|caplets?|\d+ ?mg)|safety coated|"
                 r"chewable tablets?|otc|dosage|dosing cup|diuretic|(?:vapor|chest|pain|muscle) rub")
# 'Iced Tea 50 mg Caffeine' 의 용량은 영양 표시다
_BARE_DOSE = re.compile(r"\b\d+ ?(?:mg|mcg|iu)\b(?! (?:of )?(?:sodium|caffeine|cholesterol|potassium|calcium|vitamin|iron|omega|dha|epa|magnesium|antioxidants?|polyphenols?|probiotics?|electrolytes?|fiber|collagen|salt)\b)")
_PILLS = _re(r"tablets|capsules|pills|lozenges?|chewables?")
_NOT_PILLS = _re(_CANDY, r"chocolates?|cocoa|mints?|rennet|yeast|salt|sweeteners?|saccharin|broth|dishwasher")
# 식품 말이 없는 이름의 제형. 맛은 식품 말로 치지 않는다('Cherry Liquid')
_LOOSE_FORM = _re(r"(?:children|infant) ?s|nighttime|night time|daytime|(?<!\d )pm|ointments?|salve|(?<!lemon )(?<!bee )balm|elixir|powders|oral(?! b\b)|suspension|effervescent|saline|tincture|(?:original|advanced|nighttime) formula")
_BRANDED = re.compile(r"\w+ (?:extra|maximum|max|ultra|regular) strength")  # 상표와 세기뿐인 이름
_LIQUID, _NOT_LIQUID = _re(r"liquid|drops|(?<!ocean )(?<!pam original )spray|mist"), _re(r"eggs?|smoke|aminos|stevia|sweeteners?|sugar|monk fruit|enhancer|concentrate|vanilla|malt|lecithin|shortening|cooking|baking|nonstick|colou?r(?:ing)?|flavou?r(?:ing|ed|s)?|"
                              r"cand(?:y|ies)|(?<!bubble )gum|yeast|sour|lemon|root beer|butterscotch|cinnamon|(?:pepper|spear)?mint|horehound|anise|ginger|honey|fruit|chocolate|caramel|jelly|death|mints?")
_FLAVOR_DROPS = re.compile(r"(?:(?:organic|natural|old fashioned|sweet|wild|assorted|cherry|orange|lime|apple|grape|peach|\w*berry) )+drops")
_BODY_FORM = _re(r"cream|ointments?|gel|patch(?:es)?|balm|rub|liquid|drops?|spray|powders|tablets?|caplets?|capsules?|lozenges?|suppositor(?:y|ies)|wash|treatment|medicine")
# 식품에는 쓰지 않는 알약 재료와 약의 색소('FD&C' 가 아닌 'D&C')
_EXCIPIENT = _re(r"croscarmellose|crospovidone|povidone|sodium starch glycolate|d c (?:red|yellow|green|blue|violet)|edetate disodium")
_PURPOSE = _re(r"pain reliever|fever reducer|antihistamine|(?:cough|appetite) suppressant|(?:nasal )?decongestant|expectorant|anti ?diarrheal|stool softener|anti ?gas|nighttime sleep aid|camphor")
# 식품의 원료가 아니지만 화장품이나 세제에도 쓰는 약의 활성 성분. 이름에서도 찾는다
_ACTIVE = _re(r"hydrogen peroxide|isopropyl alcohol|simethicone|(?<!benzyl )(?<!hexyl )(?<!octyl )salicylate|salicylic acid|pyrithione zinc|zinc pyrithione|calamine|coal tar|(?:benzalkonium|benzethonium|cetylpyridinium) chloride")

# (일반 상품의 이름, 그 상품에 흔히 쓰여 라벨에 있어도 의심하지 않는 _ACTIVE)
_EVERYDAY = [(_re(item), _re(shared)) for item, shared in (
    (r"(?:glass|window) cleaners?", "isopropyl alcohol"), (r"hair (?:colou?r(?:ing)?|dye|bleach)", "hydrogen peroxide"),
    (r"(?:face|facial|body) (?:wash|cleanser|scrub)|shampoos?", "salicylic acid|pyrithione zinc|zinc pyrithione"))]

# --- 화장품처럼 쓰는 여섯 종류의 허용 목록 ---
# 여드름 약은 씻어내는 것만이다. 바르고 두는 제형이나 묶음이 이름에 있으면 아니다('Gel Cleanser', 'Wash Cream' 은 씻어낸다)
_WASH = r"wash(?:es)?|cleansers?|scrubs?|cleansing (?:bar|foam)|soap"
_LEFT_ON = (rf"(?<!wash )(?<!cleanser )(?<!scrub )(?:gels?|creams?|lotions?)(?! (?:(?:acne|face|facial|body|daily|foaming) )?(?:{_WASH}))|"
            r"serums?|toners?|pads?|patch(?:es)?|sprays?|sticks?|ointments?|spot treatment|kits?|sets?|system|regimen|duo|masks?|peels?|balms?|moisturi[sz]ers?|wipes?|strips?|roll ?ons?|leave ?on|overnight|cr[eè]mes?")
_FLUORIDE = "sodium fluoride|sodium monofluorophosphate|stannous fluoride"
_TEETH = r"(?:anti ?)?(?:cavit(?:y|ies)|caries|gingivitis|plaque|(?:hyper)?sensitiv\w+)|tooth decay|chewable|(?:tooth ?paste|mouth ?wash) tablets?|(?:rapid|dry mouth) relief|rinse"
# (이름의 종류 말, 이름에 있어야 하는 제형, 허용하는 활성 성분, 그 종류의 용도와 상표 말)
# 성분: 21 CFR 352.10, 358.710, 333.310, 350.10, 355.10, 잇몸은 68 FR 32232(2003), 질산칼륨은 OTC Monograph M022.22. 통증약이기도 한 trolamine salicylate 는 뺐다
_COSMETICS = [tuple(_re(column) for column in row) for row in (
    (r"spf ?\d*|sun ?screens?|sun ?blocks?", r"\w+",
     "aminobenzoic acid|avobenzone|cinoxate|dioxybenzone|ensulizole|homosalate|meradimate|octinoxate|octisalate|octocrylene|oxybenzone|padimate o|sulisobenzone|titanium dioxide|zinc oxide|"
     "butyl methoxydibenzoylmethane|ethylhexyl methoxycinnamate|ethylhexyl salicylate", r"sunscreens?|sunburns?"),
    (r"dandruff|selsun|denorex|head (?:and )?shoulders", r"shampoos?|conditioners?|2 in 1", "coal tar|pyrithione zinc|zinc pyrithione|salicylic acid|selenium sulfide|sulfur",
     r"selsun|denorex|(?:anti ?)?dandruff(?: relief)?|(?:anti ?)?seborrheic(?: dermatitis)?|(?:scalp )?itch(?:y|ing)?(?: scalp)?(?: relief)?|flaking|scaling|relie(?:ves?|f of)(?: (?:the|and|scalp|skin|symptoms?|of|redness|irritation)){0,6} (?:itching|flaking|scaling|dandruff|seborrheic)"),
    (r"acne ?free|acne|blemish(?:es)?(?! balm)|panoxyl|clearasil", rf"^(?!.*\b(?:{_LEFT_ON})\b).*\b(?:{_WASH})\b.*", "benzoyl peroxide|salicylic acid|resorcinol(?: monoacetate)?|sulfur",
     r"acne ?free|panoxyl|clearasil|(?:anti ?)?(?:acne|blemish(?:es)?|pimples?|blackheads?)(?: (?:treatment|medication))?"),
    (r"deodorants?(?! (?:bar )?soaps?)|anti ?perspirants?", r"\w+", r"aluminum chloride|aluminum (?:sesqui|di)?chlorohydr(?:ate|ex)|aluminum zirconium(?: \w+chlorohydr(?:ate|ex)(?: gly(?:cine)?)?)?",
     r"deodorants?|anti ?perspirants?|perspiration|wetness|sweat"),
    (r"tooth ?pastes?", r"\w+", f"{_FLUORIDE}|potassium nitrate", _TEETH),
    (r"mouth ?wash(?:es)?|(?:mouth|oral|fluoride) rinses?", r"\w+", f"{_FLUORIDE}|cetylpyridinium chloride|eucalyptol|menthol|(?:methyl )?salicylate|thymol", rf"{_TEETH}|(?<!first aid )antiseptics?"))]
# 종류마다 허용하는 최대 농도(%). 넘으면 티눈·사마귀 약이나 처방약이다(21 CFR 358.710, 333.310)
_LIMITS = (("dandruff", "salicylic acid", 3), ("dandruff", "selenium sulfide", 1), ("acne", "salicylic acid", 2), ("acne", "benzoyl peroxide", 10))
# 입술 제품은 자외선 차단 성분에 입술 보호 성분을 함께 쓸 수 있다(21 CFR 347.10, 347.20)
_LIPS, _LIP_CARE = _re(r"lips?|lipsticks?|chap ?sticks?"), _re(r"allantoin|cocoa butter|dimethicone|glycerin|lanolin|(?:white )?petrolatum|(?:lip|skin) protectants?")
_HARMLESS = _re("medicated", r"\w+ (?:friendly|prone|safe|tested)")
_WOUND = _re("wounds?|first aid|cuts|scrapes|burns")
_FILLER = _re(r"\d+|purposes?|[wvg]|m[gl]|and|(?:available )?fluoride ions?|anhydrous|(?:non )?nano|usp")
# 라벨을 제목으로 나눈다. 활성 성분의 제목은 어디에 있든 보고, 그 칸을 끝내는 제목은 줄 시작이나 ':' 앞에서만 본다. 'For external use only', 'Do not' 은 제목이 아니다
_TITLES = r"uses?|indications?|warnings?|directions?|(?:inactive |other )?ingredients?|other information|questions"
_HEADINGS = re.compile(rf"\b(active[ \t]{{0,3}}ingredients?)\b|^[^\w\n]{{0,9}}({_TITLES})\b|\b({_TITLES})\b(?=[ \t]{{0,3}}:)", re.M)
_ACTIVE_TITLE = _re(rf"act\w{{1,4}} ?in\w{{4,}}", rf"{_shape('actives')}")  # 'Active lngredient', 'Actve ingredent'. _shape() 를 거친 글에서 찾는다
_ALONE = _re(r"itch\w*|relie\w+|rinse|chewable|(?:tooth ?paste|mouth ?wash)|tablets?|antiseptics?")  # 이 말만으로는 그 종류의 용도라고 할 수 없다

# 영양소를 넣은 식품('High Fiber', 'with Iron')에서 영양소 말을 뺀다
_ADDED = re.compile(r"\b(?:(?:vitamin )?\w+ )?(?:fortified|enriched)\b.*|\b(?:with|plus|in|added|(?:high|low)(?! (?:potency|absorption|strength|dos(?:e|age))\b)|source of)\b.*|\b(?:infant|baby|toddler) formula\b.*")


def _plain(text: str) -> str:
    """소문자 낱말과 빈칸만 남긴다. 줄 끝에서 붙임표로 나뉜 낱말은 잇는다."""
    text = re.sub(r"(?<=[a-z])-(?=(?:ee|ie|y|fee|er)\b)", "", _clean(text)[0].replace(SOFT, "").lower())  # 'Cough-ee' 는 cough 가 아니다
    return re.sub(r"[\W_]+", " ", text).strip()


def _joined(name: str | None) -> str:
    """'Hand & Surface', 'Cleanser/Mask' 의 기호를 and 로 읽은 상품명."""
    return _plain(re.sub(r"[&+,/]", " and ", name or ""))


def _without_free(text: str | None) -> str:
    """'Aspirin-Free' 의 aspirin 을 뺀다. 'Tylenol, Free Shipping' 과 'Ibuprofen Free of Dyes' 의 약 이름은 남긴다."""
    return re.sub(r"\b[^\W_]{1,40}[- ]free\b(?!\W*(?:\d|(?:shipping|ship|delivery|gifts?|samples?|returns?|trial|bonus|with|of|from|base|and|n)\b|&))", " ", _clean(text or "")[0], flags=re.I)


def _is_thing(name: str) -> bool:
    """상품 자체가 물건인가. 'Vaporizer' 는 물건이고 'VapoSteam for Vaporizers', 'Lice Treatment with Comb' 는 아니다."""
    return bool(_THING.search(re.split(r"\b(?:for|with)\b", name)[0])) and not _DOSED.search(name)


def _is_sanitizer(name: str | None) -> bool:
    """손 소독제나 그 리필이 들어 있는 상품인가. 'Hand Sanitizer Dispenser Refill' 은 소독제이고 'Dispenser for Hand Sanitizer Refills' 는 빈 물건이다."""
    name = _joined(name)
    head = re.split(r"\b(?:for|fits|(?:compatible|works) with)\b", name)[0]
    if "empty" in head.split():
        return False
    for part in re.split(r"\bwith\b", head):
        gear, refill = ([m.start() for m in p.finditer(part)] for p in (_SANITIZER_GEAR, _REFILL))
        if refill and _SANITIZER.search(name) and max(refill) > max(gear, default=-1) or _SANITIZER.search(part) and not gear and not _THING.search(part):
            return True
    return not _SANITIZER_GEAR.search(head) and not _THING.search(head) and bool(_SANITIZER_FOR_HANDS.search(name))


def _is_drug_name(name: str) -> bool:
    return bool(_DRUG.search(name) or _DRUG_FORM.search(name)) or bool(_BRAND.search(_DEVICE.sub(" ", name)) or _USE.search(name)) and not _is_thing(name)


def _is_supplement_name(name: str) -> bool:
    if _SELF.search(name) or _EFFECT_FORM.search(name) or _BENEFIT.search(name) and _ANY_FORM.search(name):
        return True
    return not _FOOD_FORM.search(name) and bool(_NUTRIENT_RE.search(name) and _ANY_FORM.search(name)) or not _FOOD.search(name) and bool(
        _SUBSTANCE.search(name) and _SWALLOWED.search(name) or _HERB_GUMMY.search(name) or _HERB_CHEW.search(name))


def _is_unclear_form(name: str) -> bool:
    """약이나 보충제인 것은 알지만 어느 쪽인지 모르는 이름."""
    return bool(_HARD_RE.search(name)) or not _FOOD.search(name) and bool(_PILL_RE.search(name) and _DOSE.search(name)) or bool(_SLEEP.search(name))


def classify(name: str | None, texts: tuple[str | None, ...] = ()) -> str | None:
    """MEDICINE, SUPPLEMENT, 또는 둘 다 아니면 None. texts 는 성분 글과 표시 글이다."""
    written = "\n".join(t for t in texts if t)
    title, label = _plain(name or ""), _plain(written)
    if _DRUG_LABEL.search(_shape(written)) or _DRUG_LABEL.search(_shape(name or "")):
        return MEDICINE
    # 상표에는 '~-free' 를 쓰지 않으므로 상표는 빼지 않은 이름에서 찾는다
    drug_name = _is_drug_name(_plain(_without_free(name))) or bool(_BRAND.search(title)) and _is_drug_name(title) or _is_sanitizer(name)
    if _SUPPLEMENT_LABEL.search(label):
        # 다른 상품의 표가 섞인 약이다. 용법의 효능 말('Cough Syrup')과 'aspirin 을 먹는 사람은' 같은 주의 글은 세지 않는다
        dosed = re.search(rf"{_DRUG.pattern}(?: \w+){{0,3}}? \d+ ?(?:mg|mcg)\b", label)
        return MEDICINE if dosed or drug_name and (_DRUG.search(_plain(_without_free(name))) or _BRAND.search(title) or _DRUG_FORM.search(title)) else SUPPLEMENT
    if _DRUG.search(_plain(_without_free(written))) or _DRUG_PANEL.search(label) or _INACTIVE.search(label) or drug_name:
        return MEDICINE
    if _is_supplement_name(title) or any(_OTHER.search(t) for t in texts if t):
        return SUPPLEMENT
    if _is_unclear_form(title):
        return SUPPLEMENT if _SUBSTANCE.search(title) else MEDICINE
    if _LOZENGE.search(title) and _SUBSTANCE.search(title) and not _FOOD.search(title):
        return SUPPLEMENT
    return None


def names_cosmetic(name: str | None) -> bool:
    """이름에 여섯 종류의 말이 있는가. 라벨은 보지 않는다."""
    title = _HARMLESS.sub(" ", _joined(name))
    return any(kind.search(title) for kind, *_ in _COSMETICS)


def is_cosmetic(name: str | None, texts: tuple[str | None, ...] = (), proven: bool = False) -> bool:
    """자외선 차단제, 비듬 샴푸, 여드름 세안제, 땀 억제제, 치약, 구강청결제인가. 이름에 종류가 뚜렷하고, 라벨의 활성 성분과 용도가 모두 그 종류의 것일 때만이다.
    종류가 겹치면('Acne Gel SPF 15') 모두 만족해야 한다. proven 이면 활성 성분과 용도를 라벨에서 둘 다 읽었어야 한다."""
    full, title = (_HARMLESS.sub(" ", _joined(n)).strip() for n in (name, _without_free(name)))
    kinds = [row for row in _COSMETICS if row[0].search(full)]  # 'Acne-Free' 는 상표다
    raw = "\n".join(t for t in (name, *texts) if t).lower()
    return bool(kinds) and all(form.search(title) and not _too_strong(kind, raw) and _fits(title, texts, kind, actives, own, proven) for kind, form, actives, own in kinds)


def _too_strong(kind: re.Pattern[str], text: str) -> bool:
    return any(float(before or after) > limit for word, active, limit in _LIMITS if kind.search(word)
               for before, after in re.findall(rf"(\d+(?:\.\d+)?)\s?%\s{{1,3}}{active}(?![^\w%]{{0,4}}\d)|{active}[^\w%]{{0,4}}(\d+(?:\.\d+)?)\s?%", text))


def _fits(title: str, texts: tuple[str | None, ...], kind: re.Pattern[str], actives: re.Pattern[str], own: re.Pattern[str], proven: bool) -> bool:
    """허용하는 활성 성분과 그 종류의 말을 빼면 약의 근거가 남지 않는가."""
    lips = kind.search("sunscreen") and _LIPS.search(title)

    def left(text: str) -> str:
        text = kind.sub(" ", own.sub(" ", actives.sub(" ", text)))
        return _LIP_CARE.sub(" ", text) if lips else text

    written = "\n".join(t for t in texts if t)
    label = _plain(_without_free(written))
    if kind.search("toothpaste"):  # 미백 치약의 이름에 쓴다. 라벨의 활성 성분이면 아래에서 약이다
        title = title.replace("hydrogen peroxide", " ")
    if any(p.search(left(title)) for p in (_DRUG, _BRAND, _USE, _DRUG_WORD, _BARE_DOSE, _SWALLOWED, _LOZENGE, _SLEEP, _ACTIVE, _SYMPTOM, _WOUND)) or _is_sanitizer(title) or _DRUG.search(left(label)) or _SUPPLEMENT_LABEL.search(label):
        return False
    shape = _shape(written)
    found, uses, drug_label = 0, [], bool(_DRUG_LABEL.search(shape))
    for text in filter(None, texts):
        text = _without_free(text).lower()
        heads = list(_HEADINGS.finditer(text))
        before = ""
        for start, end, heading in zip([0, *(h.end() for h in heads)], [*(h.start() for h in heads), len(text)], ["", *(h[1] and "active" or h[2] or h[3] for h in heads)]):
            body = text[start:end]
            if heading == "use" and before not in ("", "active") and not re.match(r"[ \t]*(?::|\n)", body):  # 주의 글과 용법의 동사다('Use a sunscreen')
                heading = before
            before, words = heading, _plain(body)
            if heading == "active":  # 모르는 말이 하나라도 남으면 읽지 못한 것이다
                found += 1
                if not actives.search(words) or _FILLER.sub(" ", left(words)).strip():
                    return False
                continue
            if drug_label and re.search(r"\d\s?(?:%|mc?g\b)", re.sub(rf"(?:{actives.pattern}|(?<!isopropyl )(?<!ethyl )\balcohol)[^\w%]{{0,4}}\d[\d.]*\s?%|\b100\s?%|\d\s?%[^\w%]{{0,4}}alcohol\b", " ", body)):  # 활성 성분 칸 밖의 함량은 제목을 읽지 못한 활성 성분일 수 있다
                return False
            if heading.startswith(("use", "indication")):
                uses.append(words)
            if not heading or heading.startswith(("use", "indication", "ingredient", "other ingredient")):
                if any(p.search(left(words)) for p in (_ACTIVE, _PURPOSE, _SYMPTOM, _WOUND)):
                    return False
    if len(_ACTIVE_TITLE.findall(shape)) != found or found and not all(own.search(_ALONE.sub(" ", u)) for u in uses):
        return False
    return bool(found and uses) if proven else bool(found) or not (drug_label or _DRUG_PANEL.search(label) or _INACTIVE.search(label))


def has_nutrition_facts(texts: tuple[str | None, ...]) -> bool:
    """식품의 영양 표(21 CFR 101.9(d))가 있는가."""
    return bool(_NUTRITION_LABEL.search(_shape("\n".join(t for t in texts if t))))


def is_suspect(name: str | None, texts: tuple[str | None, ...], product: bool, has_food: bool) -> bool:
    """classify() 가 모르는 이름에 약다운 표현이 있는가. has_food 는 맛이 아닌 식품 말이 이름에 있는지다."""
    title, label = _plain(_without_free(name)), _plain(_without_free("\n".join(t for t in texts if t)))
    # 물건 말이 지우지 못하는 근거: 라벨 글, 약 상표('Advil Mug' 는 약인지 확실하지 않다), 뚜렷한 약 용어
    symptom, strength = _SYMPTOM.search(title), _STRENGTH.search(title)
    for item, shared in _EVERYDAY:
        if product and not symptom and item.search(title):
            label = shared.sub(" ", label)
    if _EXCIPIENT.search(label) or _PURPOSE.search(label) or _ACTIVE.search(f"{title}\n{label}") or _BRAND.search(_DEVICE.sub(" ", _plain(name or ""))) or _DRUG_WORD.search(title):
        return True
    if product:  # 접착제도 'Extra Strength' 이고 탈취제도 '24 Hour' 다. 증상이나 용량이 제형이나 세기와 함께 있어야 한다
        dose = _BARE_DOSE.search(title)
        return not _is_thing(title) and not _CONTAINER.search(title) and bool(_SURE_SYMPTOM.search(title) or re.search(r"\b(?:pills|caffeine tablets)\b", title) or strength and "strength" in strength[0] and _BRANDED.fullmatch(title)
                                             or _COMMON_BRAND.fullmatch(title) or (symptom or dose) and (strength or _BODY_FORM.search(title) or symptom and dose))
    if symptom or strength or "mineral oil" in title or _PILLS.search(title) and not _NOT_PILLS.search(title):
        return True
    if has_food:
        return False
    return bool(_BARE_DOSE.search(title) or _LOOSE_FORM.search(title) or _COMMON_BRAND.search(title) or _LIQUID.search(title) and not _NOT_LIQUID.search(title) and not _FLAVOR_DROPS.fullmatch(title))


def is_pill_like(name: str) -> bool:
    """이름만으로 약이나 보충제인가. 'Fish Oil Softgels' 를 기름으로, 'Cough Syrup' 을 시럽으로 분류하지 않으려고 food_types.py 가 쓴다."""
    return classify(name) is not None


def names_nutrient(name: str) -> tuple[bool, bool, bool]:
    """제형 없이 (영양소를 적은 이름인가, 효능을 적은 이름인가, 보충제로만 쓰는 원료인가). 식품 이름이 함께 있는지는 부르는 쪽이 본다."""
    head = _ADDED.sub(" ", _plain(name))
    return bool(_NUTRIENT_RE.search(head)), bool(_BENEFIT.search(head)), bool(_ONLY_SUPPLEMENT.search(head) or _SUPPLEMENT_BRAND.search(head) or _EXTRACT.search(head))


# --- 보충제의 성분표 전체 ---
_CELL, _ZERO = "\ue002", "\ue003"  # 표에서 양이 있던 자리와 그 양이 0 이던 자리. 원문에 있으면 _clean() 이 믿지 않는다
_AMOUNT = (r"(?:(?:less than|<)\s*)?\d[\d,]*(?:\.\d+)?\s*(?:mcg|\u03bcg|ug|mg|g|iu|ml|(?:billion|million)(?:\s+cfus?)?|cfus?|%)(?![^\W_])(?:\s*(?:dfe|rae|ne)\b)?(?:\s*(?:dv|daily\s+value)\b)?")
_AMOUNTS = re.compile(rf"\(\s*{_AMOUNT}(?:\s*[/,]\s*{_AMOUNT})*\s*\)|{_AMOUNT}", re.I)
_UNIT = r"(?:soft\s?gels?|capsules?|caplets?|tablets?|gumm(?:y|ies)|chews?|scoops?|drops?|teaspoons?|tablespoons?|tsp|tbsp|droppers?|packets?|lozenges?|serving)"
_NUMBER = r"(?:about\s+)?(?:\d+(?:[./]\d+)?|one|two|three|four)"
# 표의 정해진 글만 지운다. 나머지 낱말은 모두 남겨 성분 이름 검사를 받게 한다
_FIXED = re.compile("|".join((
    rf"serving\s+size\s*:?\s*(?:{_NUMBER}\s*(?:(?:vegetarian|veggie|chewable)\s+)?{_UNIT}\s*{_CELL}?|{_CELL})", rf"servings?\s+per\s+(?:container|bottle)\s*:?\s*{_NUMBER}", rf"{_NUMBER}\s+servings\s+per\s+(?:container|bottle)",
    rf"amount\s+per\s+{_UNIT}", r"percent\s+daily\s+values?\s*(?:\(dv\)\s*)?are\s+based\s+on\s+a\s+2,?000\s+calorie\s+diet", r"daily\s+value\s*(?:\(dv\)\s*)?not\s+established",
    r"(?:%|percent)\s*(?:daily\s+values?|dv)\b", r"\bcalories\s*:?\s*\d+\b")), re.I)
# 영양 정보 줄은 그 양이 어디서 왔는지 다른 곳에 적혀 있을 때만 지운다. 'Dietary Fiber 3 g' 뿐이면 밀 덱스트린일 수 있고 'Total Fat 1 g' 뿐이면 생선 기름일 수 있다.
# protein 은 지우지 않는다(남아서 unknown 이 된다). 줄이나 칸의 처음부터 끝까지가 영양 정보일 때만이다
_MACROS = [(re.compile(rf"(?:^|(?<=[\n,;.{_CELL}{_ZERO}]))\s*(?:{names})\s*:?\s*(?P<amount>[{_CELL}{_ZERO}])", re.I), source and _re(source)) for names, source in (
    (r"sodium", ""),
    (r"total\s+fat|saturated\s+fat|trans\s+fat", r"\w*oils?|butter|lecithin|mct|fats?|triglycerides?|cream|cocoa|\w*seeds?|\w*nuts?|fish|krill|omega ?3|dha|epa|milk|eggs?|tallow|avocado"),
    (r"cholesterol", r"fish|krill|cod|eggs?|milk|butter|cream|cheese|whey|lanolin|lard|tallow|beef|liver"),
    (r"dietary\s+fiber", r"fib(?:er|re)|inulin|chicory|psyllium|\w*dextrin|polydextrose|bran|husks?|oats?|\w*seed"),
    (rf"total\s+carbohydrates?|(?:total\s+)?sugars?|added\s+sugars|includes\s*[{_CELL}{_ZERO}]\s*(?:of\s+)?added\s+sugars",
     r"sugars?|syrup|honey|molasses|juice|starch|flour|\w*dextrin|dextrose|glucose|fructose|sucrose|lactose|xylitol|sorbitol|mannitol|maltitol|erythritol|isomalt|glycerin|cellulose|pectin|inulin|fib(?:er|re)|fruit|rice|oats?"))]
_HEADING = re.compile(r"(?P<table>\bsupplement\s*facts\b\s*:?)|\b(?:other|inactive)\s+ingredients?\s*:|^[ \t]*(?:other|inactive)\s+ingredients?\b|\bingredients?\s*:", re.I | re.M)
_PILL_LIST = _re(r"croscarmellose|crospovidone|capsules?")
_BINDER, _SWEET = _re(r"magnesium stearate|stearic acid"), _re(r"sugar|dextrose|sorbitol|xylitol|isomalt|sucralose|syrup")
_SOURCES = r"milk|soy(?:bean)?|pea|rice|beef|chicken|(?:pumpkin|sunflower|chia|hemp)(?: seed)?|(?:fava|faba|mung|garbanzo) bean|chickpea|lentil|potato|wheat|almond|peanut|oat|quinoa|egg|cricket"
_PROTEIN_SOURCE = _re(r"whey|casein|caseinate|collagen|egg (?:whites?|albumen)|hemp (?:hearts?|seeds?(?! oil)|powder|flour)|bone broth|soy flour", rf"(?:{_SOURCES})(?: \w+){{0,2}} proteins?", rf"proteins?(?: \w+){{0,3}} (?:{_SOURCES})")  # 'protein' 만으로는 원료를 모른다

# 없다고 적은 원료. 넓게 지운다: 많이 지우면 unknown 이 될 뿐이다. 부정하는 말은 문장 끝까지, '~-free' 는 그 칸의 처음부터, 'A, B and C free.' 는 문장 처음부터다
_REST = r"(?:[^.;]|\.(?=\d))*"
_ABSENT = re.compile(rf"\b(?:no(?! ?[.\d])|not|never|without|zero|free\s+(?:from|of)|\w+n't)\b{_REST}|(?:^|(?<=;)|(?<=\.)(?!\d)){_REST}\b(?:and|or|&)\s[^.;,]{{0,60}}[\s-]free\b(?=\s*(?:[.;,)]|$))|(?<![^.;,(])[^.;,(]*[\s-]free\b(?!\s+(?:from|of)\b)|\bnon[\s-]\w+|\b\w+less\b", re.I)


def _states(source: re.Pattern[str], text: str) -> bool:
    """원료가 들어 있다고 적혀 있는가. 'Milk-free', 'Contains no fish', 'May contain milk', 'vegan butter' 의 이름은 세지 않는다."""
    if len(text) >= MAX_INGREDIENTS_RAW:
        return False
    *_, listed, noted = _statements(_denials(_ABSENT.sub(" ", _clean(text)[0].replace(SOFT, "-")))[1])
    return bool(source.search(_plain(f"{listed} {noted}")))


def _read_table(raw: str) -> str | None:
    """표와 그 밖의 성분 목록이 둘 다 있으면 그 성분들을 이은 글, 아니면 None. 표의 제목이나 영양 정보만으로는 인정하지 않는다."""
    text, odd = _clean(raw)
    # 정해진 글을 지우면 잘렸거나 이상한 글이라는 표시도 사라지므로 원문에서 먼저 본다
    if odd or len(raw) >= MAX_INGREDIENTS_RAW or not (heads := list(_HEADING.finditer(text))):
        return None
    table, listed = "", ""
    for head, end in zip(heads, [h.start() for h in heads[1:]] + [len(text)]):
        body = text[head.end():end].strip()
        if head["table"]:
            table += body + "\n"
        elif body:
            listed += body + "\n"
    rows = _FIXED.sub("\n", _AMOUNTS.sub(lambda m: _CELL if re.search("[1-9]", m.group()) else _ZERO, table))
    amounts = []
    for macro, source in _MACROS:
        amounts += [source for m in macro.finditer(rows) if source and m["amount"] == _CELL]
        rows = macro.sub("\n", rows)
    rows = rows.replace(_ZERO, _CELL)
    # 알약과 구미는 다른 재료 없이 만들지 못하므로 'Other Ingredients: None' 은 빠진 것이다
    if not re.search(rf"[^\W\d_]{{2}}[^{_CELL}]*{_CELL}", rows) or not listed or re.match(r"\W*(?:none|n\W?a|nil)\b", listed, re.I):
        return None
    if not all(_states(source, f"{rows}.\n{listed}") for source in set(amounts)):
        return None
    rows = re.sub(r"[\s,]*,[\s,]*", ", ", rows.replace(_CELL, ",")).strip(" ,.\n*\u2020\u2021")
    before = text[:heads[0].start()].strip()
    return (before and before + "\n") + rows + ",\n" + listed.strip()


def full_label(name: str | None, kind: str | None, raw: str | None, protein_powder: bool) -> str | None:
    """성분표 전체로 볼 수 있는 글. 보충제인데 표를 읽지 못했으면 None 이고, 그때는 '감지 안 됨'을 내지 않는다."""
    if not raw:
        return raw
    title, label = _plain(name or ""), _plain(raw)
    pills = not _FOOD.search(title) and re.search(r"\b(?:capsules|tablets)\b", title)
    if kind == SUPPLEMENT or pills or _PILL_LIST.search(label) or _BINDER.search(label) and "cellulose" in label and not _SWEET.search(label):
        raw = _read_table(raw)
    # 단백질 가루는 Nutrition Facts 로도 판다. 어느 쪽이든 전체를 읽었다면 단백질의 원료가 있어야 한다
    return None if raw and protein_powder and not _states(_PROTEIN_SOURCE, raw) else raw
