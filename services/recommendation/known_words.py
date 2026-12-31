"""성분표에서 아는 성분 이름의 목록(자료만 있다. 쓰는 곳은 label_gate.py).

'감지 안 됨'은 성분표의 모든 토막이 '수식어들 + 여기 있는 이름 하나'일 때만 낸다. 이름 둘이 이어진 것은 그 조합이 COMBOS 에 있을 때만 안다.
그래서 넣을 때는 '무엇인지 분명하고, 알레르기 이름이라면 allergens.py 의 사전에도 있는가'를 확인한다.
넣지 않는 것: 한국어(한글이 든 성분표는 늘 확인 불가다. 2026-12-28 사용자 결정), 외국어, 완제품 이름(latte, salad, soup), 의심·부정하는 말(not, without, may).

출처(2026-12-28 에 읽음)
  21 CFR 101.4, 101.22, 182.10, 182.20 본문과 part 73·74 subpart A, 137·139 subpart B, 172 subpart B~I, 182 subpart A~I, 184 subpart B 의 조항 제목
  https://www.law.cornell.edu/cfr/text/21/part-184 (다른 part 도 같은 꼴)
  USDA FoodData Central 'Branded' 자료의 미국 상품 성분표 https://fdc.nal.usda.gov
  * 가 붙은 낱말은 위 자료에서 확인하지 않고 보탠 것(일반 지식)이다. 남기기로 했다(2026-12-28 사용자 결정).
  COMBOS 의 조합에는 출처 표시가 없다. * 가 없다고 확인된 것은 아니다.
낱말은 소문자, 악센트 없이 적는다. 복수형(-s, -es, -ies)은 적지 않아도 된다.
"""

# 홀로 적혀도 무엇인지 아는 이름. FOOD 와 MADE 만 '주된 원료'다(괄호에 속 성분을 적었는지 볼 때 쓴다).
# FOOD 와 SPICE 에는 동식물 그 자체이거나 그것을 짜고 빻고 말리기만 한 것을 넣는다. 이름에 원료가 드러난 것으로 보기 때문이다.
NAMES = {
    "FOOD": """
    abalone* acai* acerola* albacore* albumen* alfalfa algae almond almondmilk amaranth anchovy* apple apricot aronia* arrowroot* artichoke* arugula*
    asparagus* avocado banana barley bass* beef beet bison* blackberry* blueberry bluefish* boysenberry* broccoli buckwheat bulgur* burdock* butter
    butterfat butterfish* buttermilk butteroil cabbage cacao calamari* canola cantaloupe* caper carob carrot cashew* cassava catfish* cauliflower*
    caviar* celeriac celery chard* cherry chestnut* chia chicken chickpea chicory chile chili chilli* chipotle* clam cocoa coconut coconutmilk cod
    coffee collard* copra* corn cornmeal cornstarch cottonseed crab* crabapple* crabmeat cranberry crawfish* crayfish* cream crustacea crustacean*
    cucumber currant date duck* dulse* edamame* egg eggplant* einkorn* elderberry* elderflower* emmer* endive* faba farina farro* fava* fig* filbert*
    fish flax flaxseed flounder* flour garbanzo ghee* ginkgo* goji gooseberry* grape grapefruit grapeseed* grit groat guarana* guava habanero*
    haddock* halibut* hazelnut hemp herring* hominy* honeydew* jackfruit* jalapeno jellyfish* jicama* kale kamut* kelp kiwi* kohlrabi* kombu* konjac*
    krill lamb* lard* leek lemon lentil* lettuce* lime linseed* lobster* lupin* lupine* lychee* macadamia* mackerel* maize mandarin malt mango
    mangosteen* masa melon* milk milkfat millet monkfish* moss* mushroom mussel* nectarine* nori* oat oatmilk octopus* okra* olive orange oyster* palm
    papaya* parsnip* passionfruit* pea peach peanut pear pecan persimmon* pignoli* pignolia* pimento* pimiento* pineapple pinon* pistachio* plantain*
    plum* popcorn* poblano pollack* pollock pomegranate porcini* pork portabella* portobello potato prawn* prune pumpkin quinoa radicchio* radish
    raisin rapeseed raspberry rhubarb* rice ricemilk* roe* rutabaga* rye safflower salmon* sardine* scallion* scallop* seaweed* semolina serrano*
    sesame shallot shellfish* shiitake* shrimp* snail* snapper* sole* sorghum soy soya soybean soymilk* spelt spinach spirulina squash squid*
    strawberry sunflower swordfish* tahini* tamarind tangerine tapioca taro* tea teff* tilapia* tomatillo* tomato triticale* trout* tuna* turkey*
    turnip* veal* venison* wakame* walnut* watercress* watermelon* wheat whiting yam* yolk yuca* zucchini""",
    # 다른 원료를 더하거나 효소·발효로 만든 것. FOOD 로 치지만, 숨은 원료를 ORIGINS 에 적지 않으면 UNCONFIRMED 다
    "MADE": """
    ale* asiago* beer* brandy* casein caseinate cheddar cheese cider colby* curd* feta gouda gruyere* havarti* kefir* lactalbumin*
    lactoglobulin* mascarpone* miso* mozzarella natto* nut oil parmesan parmigiano* pecorino provolone* ricotta romano rum* shortening sherry* skyr*
    tempeh* tequila* tofu vodka whey whiskey* whisky* wine yogurt""",
    "SUGAR": "agave allulose* dextrose fructose glucose honey lactose maltose* molasses sucrose sugar trehalose*",
    "SPICE": """
    allspice anise basil caraway cardamom cayenne chamomile chervil chive cilantro cinnamon clove coriander cumin dandelion dill echinacea* epazote*
    fennel fenugreek galangal garlic ginger ginseng* hibiscus horseradish juniper lavender lemongrass* licorice mace marjoram mint* mustard nutmeg
    onion oregano paprika parsley pepper peppercorn* peppermint poppy rooibos* rosehip* rosemary saffron sage salt sarsaparilla* savory spearmint
    sumac* tarragon thyme turmeric""",
    "MADE_SPICE": "vanilla vinegar wasabi*",
    "ADDITIVE": """
    acacia advantame agar alanine alcohol alginate amylase annatto anthocyanin* arginine* ascorbate aspartame azodicarbonamide bacillus beeswax betacarotene* bha bht
    bifidobacterium biotin caffeine calcium carnitine* carbohydrase* carmine carnauba carotene carrageenan cellulase* cellulose chlorophyll* chlorophyllin cholecalciferol*
    choline chromium cobalamin* cochineal collagen copper culture curcumin* cyanocobalamin cysteine datem dextrin diacetyl edta electrolyte*
    enzyme ergocalciferol* erythritol* ethanol* folate* gelatin glucomannan* glycerin glycerine glycerol glycine guanylate hops inosinate inositol inulin iodine* iron isoleucine* isomalt*
    isomaltulose* lactase lactobacillus lecithin leucine* lipase lutein* lycopene lysine* magnesium maltitol* maltodextrin manganese mannitol* methionine
    CARAMELCOLOR FDCCOLOR methylcellulose molybdenum* monoglyceride monkfruit* natamycin neotame niacin niacinamide nisin nitrogen oligofructose* papain pectin pepsin pgpr
    phenylalanine* phosphorus* phylloquinone phytonadione* polydextrose polysorbate potassium protease psyllium* pyridoxine quinine rennet rennin* riboflavin
    saccharin* selenium* selenomethionine shellac silica smoke sodium sorbitol starch stevia* stevioside* streptococcus sucralose taurine* tbhq thiamin thiamine
    tocopherol transglutaminase* triacetin tryptophan* valine* vanillin vitamin water xylitol yeast zinc acidophilus bulgaricus bifidus lactis plantarum* rhamnosus*
    thermophilus casei coagulans*""",
}

# 이름 둘 이상이 이어진 것 가운데 아는 조합. {마지막 말: 앞에 올 수 있는 말들}. 앞말이 두 낱말이면 _ 로 잇는다. 여기 없는 조합은 모르는 이름이다.
COMBOS = {
    "FOOD": {
        "tallow": "beef", "must": "grape", "hip": "rose",
        "avocado": "hass",
        "mustard": "dijon",
        "oil": """butter algae algal almond avocado canola coconut cod_liver corn cottonseed fish flax flax_seed flaxseed grape_seed grapeseed hazelnut hemp hemp_seed
            krill linseed macadamia mustard_seed olive palm palm_fruit palm_kernel peanut pumpkin_seed rapeseed rice rice_bran safflower safflower_seed sesame
            sesame_seed soy soya soybean sunflower sunflower_seed tuna walnut vegetable""",
        "olein": "palm", "stearin": "palm", "shortening": "palm palm_oil soybean soybean_oil vegetable vegetable_oil", "fat": "vegetable",
        "flour": """bread cake pastry durum_wheat_semolina konjac almond amaranth arrowroot banana barley barley_malt buckwheat cassava chestnut chickpea coconut corn corn_masa cottonseed durum durum_wheat
            einkorn fava_bean faba_bean flaxseed garbanzo garbanzo_bean graham hazelnut lentil macadamia malted_barley malted_wheat masa millet mustard navy_bean pecan pistachio oat pea peanut
            plantain potato quinoa rice rye semolina sorghum soy soya soybean spelt sunflower sunflower_seed tapioca teff walnut wheat wheat_malt""",
        "semolina": "durum durum_wheat wheat", "wheat": "durum semolina spelt spring winter khorasan", "durum": "wheat", "masa": "corn",
        "meal": "almond corn corn_gluten flaxseed flax_seed oat", "bran": "corn oat rice wheat", "germ": "corn wheat", "gluten": "corn wheat", "grit": "corn soy",
        "groat": "buckwheat oat", "flake": "barley chile chili coconut oat potato pepper tomato wheat rye quinoa", "malt": "barley wheat",
        "barley": "malted", "rice": "arborio basmati glutinous jasmine", "thistle": "milk", "drum": "chicken turkey",
        "bean": """great_northern northern adzuki butter cannellini carob cocoa cacao coffee faba fava garbanzo kidney lima mung navy pinto soy soya vanilla""",
        "sprout": "alfalfa mung_bean broccoli brussels", "pea": "chick snow", "nut": "beech brazil bush cashew ginkgo hickory macadamia pecan pili pine pinon pistachio tree",
        "butter": "almond apple cashew cocoa cacao coconut hazelnut mango peanut shea sunflower sunflower_seed pumpkin_seed",
        "milk": "almond buffalo cashew coconut cow goat hemp macadamia oat pea rice sheep soy", "cream": "coconut milk oat", "buttermilk": "sweetcream cream",
        "cheese": """cream milk_mozzarella asiago brick brie cheddar colby colby_jack cottage cotija cow_milk edam feta fontina gorgonzola goat goat_milk gouda gruyere havarti
            manchego mascarpone monterey_jack mozzarella muenster parmesan parmigiano_reggiano pecorino pecorino_romano pepper_jack provolone ricotta romano
            sheep_milk swiss""",
        "reggiano": "parmigiano", "whey": "milk dairy cheese", "casein": "milk rennet", "mozzarella": "milk",
        "yolk": "egg", "albumen": "egg", "albumin": "egg", "liver": "beef chicken", "breast": "duck chicken turkey", "thigh": "chicken", "rib": "chicken",
        "pepper": "ancho anaheim banana bell cayenne chile chili chipotle chipotle_chili guajillo habanero jalapeno pasilla poblano serrano",
        "tomato": "beefsteak cherry plum roma san_marzano", "potato": "russet yukon_gold idaho", "onion": "vidalia", "mushroom": """button crimini cremini king_oyster oyster porcini
            portabella portobello shiitake""", "squash": "acorn butternut delicata kabocha", "lettuce": "romaine", "chard": "swiss", "chestnut": "water",
        "cherry": "acerola montmorency tart", "apple": "crab fuji gala granny_smith", "orange": "mandarin navel valencia", "grape": "concord",
        "fruit": "dragon star monk passion", "berry": "aronia goji", "paste": "olive tomato onion garlic date fig prune raisin ginger", "leaf": "bay", "leaves": "bay",  # 21 CFR 182.10 의 향신료 bay. 모아 둔 표시에 'BAY LEAVES' 로 나온다(2026-12-29)
        "water": "spring coconut", "wine": "cooking marsala rice", "moss": "irish", "tuna": "albacore skipjack yellowfin", "salmon": "sockeye", "mass": "cocoa cacao",
        "nib": "cocoa cacao", "liquor": "cocoa cacao", "roe": "salmon", "gelatin": "beef bovine pork porcine fish", "collagen": "beef bovine marine fish",
        "tea": "chamomile jasmine peppermint rooibos", "root": "beet chicory",
    },
    "SUGAR": {
        "sugar": "beet cane coconut coconut_palm confectioner corn date demerara maple milk muscovado palm turbinado", "nectar": "agave coconut",
        "syrup": "sugar_cane agave barley_malt beet_sugar cane cane_sugar chicory_root corn date fructose glucose malt maple oat rice sorghum sugar tapioca",
        "honey": "clover", "solid": "corn_syrup glucose_syrup rice_syrup maple_syrup", "molasses": "blackstrap cane",
    },
    "SPICE": {
        "flake": "parsley onion garlic",
        "salt": "sea celery garlic himalayan onion", "vinegar": "apple_cider balsamic cane cider malt rice rice_wine wine sherry", "anise": "star",
        "oil": "anise cinnamon citrus clove garlic ginger grapefruit lemon lime orange peppermint rosemary spearmint tangerine",
        "bean": "vanilla", "cinnamon": "ceylon",
    },
    "ADDITIVE": {
        "succinate": "tocopheryl", "powder": "baking",
        "tristearate": "sorbitan",
        "gel": "cellulose",
        "iron": "electrolytic",
        "agar": "agar",
        "peroxide": "benzoyl calcium hydrogen",
        "pectin": "apple citrus fruit", "gallate": "propyl",
        "tocopherol": "alpha",
        "carotene": "beta",
        "acid": """acetic adipic arachidonic ascorbic benzoic citric docosahexaenoic erythorbic fatty folic fumaric glutamic lactic linoleic linolenic malic oleic
            pantothenic phosphoric propionic sorbic stearic succinic tannic tartaric""",
        "acetate": "alpha_tocopherol alpha_tocopheryl calcium retinyl sodium tocopherol tocopheryl vitamin", "alginate": "ammonium calcium potassium propylene_glycol sodium",
        "ascorbate": "calcium sodium", "aspartate": "magnesium", "benzoate": "potassium sodium", "bicarbonate": "ammonium potassium sodium",
        "bisulfite": "potassium sodium", "bitartrate": "choline potassium", "bromate": "potassium", "carbonate": "ammonium calcium magnesium potassium sodium",
        "caseinate": "calcium sodium", "chloride": "ammonium calcium choline chromium ferric magnesium manganese potassium potassium_magnesium sodium stannous zinc",
        "citrate": """ammonium calcium ferric ferric_ammonium iron_ammonium magnesium manganese monoglyceride monosodium potassium sodium stearyl tricalcium tripotassium
            trisodium zinc""",
        "diacetate": "sodium", "dioxide": "carbon silicon sulfur titanium", "diphosphate": "disodium", "edta": "calcium_disodium disodium",
        "erythorbate": "sodium", "fumarate": "ferrous sodium_stearyl", "gluconate": "calcium copper ferrous magnesium manganese potassium sodium zinc",
        "glutamate": "monopotassium monosodium", "glycerophosphate": "calcium", "glycol": "propylene", "guanylate": "disodium", "inosinate": "disodium",
        "hexametaphosphate": "sodium", "hydrochloride": "cysteine lysine pyridoxine thiamin thiamine glutamic_acid", "hydroxide": "ammonium calcium magnesium potassium sodium",
        "iodate": "calcium potassium", "iodide": "potassium", "lactate": "calcium ferrous potassium sodium", "lactylate": "calcium_stearoyl sodium_stearoyl",
        "lactone": "glucono_delta", "metabisulfite": "potassium sodium", "metabisulphite": "potassium sodium", "molybdate": "sodium",
        "mononitrate": "thiamin thiamine", "monostearate": "sorbitan glyceryl", "nitrate": "potassium sodium", "nitrite": "potassium sodium",
        "oxide": "calcium iron magnesium zinc", "palmitate": "ascorbyl retinyl vitamin", "pantothenate": "calcium",
        "phosphate": """dimagnesium aluminum calcium dicalcium dipotassium disodium ferric magnesium monocalcium monopotassium monosodium potassium riboflavin sodium
            sodium_acid sodium_aluminum tricalcium trimagnesium tripotassium trisodium zinc""",
        "polyphosphate": "sodium", "polyricinoleate": "polyglycerol", "propionate": "calcium potassium sodium", "picolinate": "chromium",
        "pyrophosphate": "calcium disodium ferric sodium sodium_acid tetrasodium tetrapotassium", "orthophosphate": "ferric iron",
        "selenate": "sodium", "selenite": "sodium", "silicate": "aluminum_calcium calcium magnesium sodium tricalcium", "sorbate": "calcium potassium sodium",
        "stearate": "calcium magnesium sodium zinc", "sulfate": "sodium_acid aluminum ammonium calcium copper ferric ferrous magnesium manganese potassium sodium sodium_aluminum zinc",
        "sulphate": "calcium copper ferrous magnesium zinc", "sulfite": "sodium", "tartrate": "potassium potassium_acid sodium sodium_potassium",
        "tripolyphosphate": "sodium", "ester": "polyglycerol sucrose_fatty_acid polyglycerol_fatty_acid diacetyl_tartaric_acid", "monoester": "propylene_glycol",
        "potassium": "acesulfame", "k": "acesulfame vitamin", "aluminosilicate": "sodium", "carboxymethylcellulose": "sodium",
        "gum": "konjac ester acacia arabic carob carob_bean cellulose gellan guar locust_bean tara tragacanth xanthan", "arabic": "gum", "acacia": "gum", "tragacanth": "gum",
        "cellulose": "methyl hydroxypropyl microcrystalline", "methylcellulose": "hydroxypropyl", "lecithin": "canola egg rapeseed soy soya soybean sunflower",
        "starch": "arrowroot cassava corn pea potato rice tapioca waxy_maize wheat", "dextrin": "corn tapioca wheat",
        "maltodextrin": "corn potato rice tapioca", "dextrose": "corn", "glycerin": "vegetable", "glycerine": "vegetable", "inulin": "agave chicory chicory_root",
        "wax": "candelilla carnauba", "yeast": "baker brewer torula", "culture": "bacterial cheese lactic_acid lactic_acid_starter starter yogurt",
        "enzyme": "cheese lactase", "glycoside": "steviol", "smoke": "hickory mesquite applewood",
        "acidophilus": "lactobacillus", "bulgaricus": "lactobacillus", "casei": "lactobacillus", "plantarum": "lactobacillus", "rhamnosus": "lactobacillus",
        "lactis": "bifidobacterium", "bifidum": "bifidobacterium", "thermophilus": "streptococcus", "coagulans": "bacillus",
    },
}

# COMBOS 에서 종류나 부위, 빻고 짠 꼴을 말하는 낱말. 이 말과 FOOD·SPICE 의 이름만으로 된 조합은 원료가 드러난 것으로 본다.
PARTS = """
    acorn adzuki albumin algal anaheim ancho arborio basmati bay bean beech beefsteak bell berry bovine bran bread breast brussels brazil buffalo bush butternut button cake cane cannellini ceylon chick
    citrus concord cow cremini crimini delicata dragon drum durum fat flake fruit fuji gala gelatin germ glutinous gluten goat gold graham granny great guajillo hass hickory himalayan hip idaho
    irish jasmine kabocha kernel khorasan kidney king collagen leaf leaves lima liquor liver malted marine marzano mass meal monk montmorency mung must navel navy nib northern nut oil olein
    pasilla passion paste pastry pili pine pinto porcine rib roma romaine root rose russet san sea seed shea sheep shortening skipjack smith snow sockeye spring sprout star stearin sweetcream swiss
    tallow tart thigh thistle valencia vidalia water winter yellowfin yukon"""

# 첨가물·효소·당류·전분류와 만든 음식(MADE)이 무엇에서 오는지. {그 원료일 수 있는 9종 밖 코드: 이름들}. '-x' 는 x 로 끝나는 이름 모두.
# 9종 밖은 원료를 적을 의무가 없어, 이름에 원료가 드러나거나('corn syrup') 여기에 확인해 적은 것만 없다는 근거로 쓴다(2026-12-29 지시).
# 여기에도 없고 이름에 원료가 드러나지도 않으면 UNCONFIRMED 전부를 확인 불가로 둔다. 근거는 21 CFR 본문이고 괄호는 조항이다(2026-12-29 에 읽음).
# * 는 조항에서 원료를 확인하지 않은 것이다. 탄수화물로 만드는 것이라 옥수수로 두었다(일반 지식).
# 아황산염(sulfite)은 원료가 아니라 첨가물이고 10 ppm 이상이면 따로 적어야 해(101.100(a)(4)) 여기서 다루지 않는다.
UNCONFIRMED = "apple banana beef buckwheat celery chicken coconut corn kiwi lamb mango mustard octopus peach pork shellfish squid tomato"
FATS = "beef pork lamb chicken corn coconut"  # 유지·젤라틴·옥수수 당에서 만드는 것
ORIGINS = {
    # 소르빈산은 케텐과 크로톤알데하이드로 합성한다(USDA AMS Technical Report: Potassium Sorbate, 2023). 아세설팜칼륨은 술팜산에서 합성한다(US10023546B2)
    # 이름이 무기물·금속·미생물·식물 그 자체인 것, 합성(184.1009 adipic, .1021 benzoic, .1069 malic, .1091 succinic, .1212 pantothenate, .1660 gallate, .1666 propylene glycol,
    # 182.60 vanillin), 조항이 화학식으로 정한 합성 물질(172.110 BHA, .115 BHT, .120·.135 EDTA, .185 TBHQ, .345 folic, .831 sucralose, 184.1530 niacin, .1676, .1875), 포도주 부산물(.1077·.1099·.1801 tartrate), 몰식자(.1097 tannic), 해조(.1115 agar, .1133 alginate, 172.620 carrageenan),
    # 밀랍·식물 왁스(.1973, .1976, .1978), 식물 검(.1330, .1339, .1343, .1351), 색소(73.100 carmine, part 74 FDCCOLOR),
    # 사탕수수·사탕무(101.4(b)(20), .1854 sucrose), 유청(168.122 lactose), 효모·곰팡이·파파야 효소(.1387 lactase, .1250 cellulase, .1585 papain), 비타민(.1695, .1878, .1945)
    "": """
    -carbonate -bicarbonate -bisulfite -bromate -chloride -dioxide -diphosphate -hexametaphosphate -hydroxide -iodate -iodide -metabisulfite -metabisulphite -molybdate -nitrate -nitrite
    -oxide -phosphate -polyphosphate -pyrophosphate -orthophosphate -selenate -selenite -silicate -sulfate -sulphate -sulfite -tripolyphosphate -aluminosilicate -peroxide -mononitrate phosphoric_acid
    calcium chromium copper iodine iron electrolytic_iron magnesium manganese molybdenum nitrogen phosphorus potassium selenium silica sodium zinc water
    -yeast -culture -acidophilus -bulgaricus -casei -lactis -plantarum -rhamnosus -thermophilus -bifidum -coagulans bifidus streptococcus lactobacillus bifidobacterium bacillus
    adipic_acid benzoic_acid -benzoate malic_acid succinic_acid -pantothenate propyl_gallate propylene_glycol vanillin cobalamin cyanocobalamin
    riboflavin niacin niacinamide thiamin thiamine thiamin_hydrochloride thiamine_hydrochloride pyridoxine pyridoxine_hydrochloride folic_acid folate bha bht tbhq edta -edta sucralose
    sorbic_acid -sorbate acesulfame_potassium acesulfame_k
    -tartrate -bitartrate tartaric_acid tannic_acid agar agar_agar -alginate carrageenan beeswax -carnauba -wax hops -smoke
    acacia -acacia -arabic -tragacanth arabic_gum acacia_gum tragacanth_gum guar_gum locust_bean_gum carob_gum carob_bean_gum tara_gum konjac_gum glucomannan psyllium
    carmine FDCCOLOR stevia stevioside steviol_glycoside monkfruit agave_inulin citrus_pectin
    -sugar sucrose sugar_syrup -cane_syrup cane_sugar_syrup -molasses lactose honey clover_honey agave agave_nectar agave_syrup maple_syrup maple_syrup_solid papain lactase lactase_enzyme cellulase
    oil shortening vegetable_oil vegetable_shortening vegetable_oil_shortening vegetable_fat
    rum cider vanilla_bean cider_vinegar apple_cider_vinegar cane_vinegar""",  # rum 은 사탕수수로만 만든다(27 CFR 5.147)
    # 원료를 모르는 기름(oil …)은 여기서 정하지 않는다. label_gate 의 nameless_oil 이 괄호를 보고 9종 밖 전부를 확인 불가로 둔다
    # 옥수수 전분(168.120, 184.1277 dextrin, .1444 maltodextrin, .1857, .1865, .1866, .1370 inositol, .1835 sorbitol, 172.841 polydextrose, CPG 578.100 starch),
    # 당을 발효한 것(.1005 acetic, .1033 citric, .1061 lactic, .1081 propionic, .1318 gluconic, 172.665 gellan, 172.695 xanthan, .1293 alcohol), 73.85 caramel, 옥수수기름(.1400 lecithin, .1890 tocopherol)
    # 바닐라 추출물의 알코올과 분말의 덱스트로스·전분·옥수수 시럽(169.175, .179), 색소를 뽑는 알코올(73.30, .100, .615), 포도주에 넣는 '곡물이나 전분에서 만든' 설탕(27 CFR 24.10),
    # 다른 당을 49%까지 쓰는 아가베 증류주(27 CFR 5.148)
    "corn": """
    glucose glucose_syrup glucose_syrup_solid dextrose fructose fructose_syrup maltose* trehalose* allulose* confectioner_sugar starch dextrin maltodextrin polydextrose inositol
    sorbitol mannitol* maltitol* xylitol* erythritol* isomalt* isomaltulose* cellulose* -cellulose* cellulose_gel* cellulose_gum* methylcellulose* -methylcellulose* -carboxymethylcellulose* CARAMELCOLOR baking_powder alcohol ethanol xanthan_gum gellan_gum lecithin tocopherol alpha_tocopherol
    citric_acid -citrate lactic_acid -lactate acetic_acid calcium_acetate sodium_acetate -diacetate propionic_acid -propionate -gluconate glucono_delta_lactone
    vanilla shellac* annatto cochineal curcumin -wine beer ale* vodka whiskey* whisky* brandy* sherry* tequila malt_vinegar* balsamic_vinegar* rice_vinegar* tofu* wine_vinegar rice_wine_vinegar sherry_vinegar
    aspartame* neotame* advantame* ascorbic_acid* -ascorbate* erythorbic_acid* -erythorbate* -glutamate* glutamic_acid*""",
    "apple": "pectin fruit_pectin",  # .1588
    "corn apple": "vinegar",         # CPG 525.825: 증류 식초는 곡물 알코올, 사과 식초도 식초의 한 가지다
    "corn coconut": "vegetable_glycerin vegetable_glycerine",
    # 유지로 만드는 것(172.860 fatty acid, 184.1065 linoleic, .1090 stearic, .1505 monoglyceride, .1101 datem, 172.836~.846 polysorbate·sorbitan·lactylate, .854~.859 ester, .755·.832 citrate, 184.1901 triacetin),
    # 비타민(184.1930 A, .1950 D, 172.380 D3), 카로틴류(73.95)와 엽록소(73.125): 지방에서 얻거나 젤라틴·전분에 싸서 판다*. 아미노산(172.320)은 깃털·털이나 옥수수 당의 발효로 얻는다*.
    # 그 밖의 합성·발효 물질은 원료를 확인하지 못했지만 과일·채소·해산물에서 얻는 것은 아니다*
    FATS: """
    fatty_acid oleic_acid linoleic_acid linolenic_acid* arachidonic_acid* docosahexaenoic_acid* stearic_acid -stearate -monostearate -tristearate sodium_stearyl_fumarate monoglyceride datem -ester
    stearyl_citrate monoglyceride_citrate -lactylate polysorbate pgpr* polyglycerol_polyricinoleate* propylene_glycol_monoester ester_gum glycerin* glycerine* glycerol* calcium_glycerophosphate* triacetin
    vitamin -palmitate -acetate tocopheryl_succinate* cholecalciferol ergocalciferol biotin* choline* carnitine* phylloquinone* phytonadione* vitamin_k* pantothenic_acid*
    carotene -carotene betacarotene lutein* chlorophyll chlorophyllin
    alanine* arginine* cysteine* cysteine_hydrochloride* glycine* isoleucine* leucine* lysine* lysine_hydrochloride* methionine* selenomethionine* phenylalanine* taurine* tryptophan* valine*
    glutamic_acid_hydrochloride* magnesium_aspartate* guanylate* -guanylate* inosinate* -inosinate* natamycin* transglutaminase* inulin* oligofructose*
    azodicarbonamide* caffeine* quinine* saccharin* fumaric_acid* ferrous_fumarate* chromium_picolinate*""",
    # 유제품 배지에서 키우거나(.1538 nisin) 버터 향을 내는 것. 우유 단백질이 남으면 표시 의무가 있지만 조심하는 쪽으로 둔다(보고/security_reco_재검사.md 4차 6번)
    "milk": "starter_culture lactic_acid_culture diacetyl",
    "milk corn": "nisin",
    "tomato " + FATS: "lycopene",    # 73.585
    "corn apple mustard": "dijon_mustard",  # 식초나 포도주로 갠다
    "corn mustard": "wasabi*",       # 미국의 wasabi 는 대개 고추냉이무·겨자·전분이다
    "coconut": "nut tree_nut palm_sugar*",  # FDA 는 2025-01 까지 코코넛을 견과로 보았다. palm sugar 는 코코넛 야자로도 만든다
    "beef pork corn": "yogurt kefir*",  # 131.200, 131.112 의 안정제
    "beef pork lamb corn": "skyr*",  # 요구르트처럼 안정제를, 치즈처럼 응고 효소를 쓰기도 한다
    "pork": "pepsin",                # .1595 돼지 위
    "beef lamb": "rennet rennin",    # .1685 송아지·새끼 염소·새끼 양의 위
    "beef pork lamb": """enzyme cheese_enzyme lipase protease amylase carbohydrase
        -cheese asiago* cheddar colby* feta* gouda gruyere* havarti* mascarpone* -mozzarella parmesan parmigiano* parmigiano_reggiano pecorino provolone* ricotta romano* curd*
        -whey -casein -caseinate lactalbumin* lactoglobulin*""",  # 치즈의 응고 효소는 'enzymes' 라고만 적어도 되고(133.113 등) 유청(.1979)·카세인에는 남아도 적지 않는다. .1415 동물 lipase, .1583 pancreatin, .1914 trypsin
    "beef pork lamb chicken": "gelatin collagen",
}
# 효소 앞에 있을 때만 동물에서 온 것이 아니라는 말. 다른 이름에서는 양털의 비타민 D3 처럼 도축하지 않은 동물 원료가 남는다. 'vegan' 은 어느 이름에서나 동물 원료가 없다는 말이다
NOT_ANIMAL = "microbial vegetarian vegetable"
ENZYME = "enzyme rennet rennin pepsin lipase protease amylase carbohydrase"

# 꾸미는 말이 이름에 없는 원료를 더한다는 뜻일 때 {그 원료일 수 있는 코드: 말들}. 덱스트로스는 옥수수로 만든다(168.110)
ADDS = {
    "corn": "sweetened iodized* cured* corned*",
    "corn celery": "uncured*",       # 셀러리 가루로 절인다
    "corn apple": "prepared*",       # 식초로 갠 겨자, 고추냉이무
    FATS: "fortified emulsified",
}
# 추출물('X extract')은 알코올로 뽑거나 옥수수에서 온 것을 섞는다(169.175, 73.30, 73.169). 물로만 뽑는다고 정한 것: 맥아(184.1445), 효모(.1983)
WATER_EXTRACT = "malt yeast"
# 말려 가루로 만들려면 말토덱스트린 같은 것을 섞어야 하는 묽거나 끈끈한 것. 마늘·토마토 가루는 그 자체를 빻은 것이라 넣지 않는다*
LIQUID = "honey molasses vinegar wine juice syrup nectar oil shortening smoke coconutmilk almondmilk oatmilk ricemilk soymilk"
DRIED = "powder powdered pulverized dried dry dehydrated crystal crystallized granule granulated solid"

# 괄호 속 원료를 셀 때 하나로 치는 이름들. 한 줄이 한 원료다. 줄에 없으면 첫 낱말로 센다
SAME = """
    sugar cane beet_sugar sucrose muscovado turbinado demerara confectioner_sugar blackstrap
    glucose dextrose corn_syrup corn_sugar
    cocoa cacao
    canola rapeseed
    soy soya soybean soymilk
    flax flaxseed linseed
    corn maize masa cornmeal cornstarch hominy popcorn
    flour wheat durum semolina farina bread cake pastry graham
    chickpea garbanzo chick
    faba fava
    chile chili chilli
    almond almondmilk
    oat oatmilk
    rice ricemilk
    coconut coconutmilk copra
    butter butterfat milkfat butteroil ghee
    milk dairy
    cheese asiago cheddar colby feta gouda gruyere havarti mascarpone mozzarella milk_mozzarella parmesan parmigiano pecorino provolone ricotta romano
    casein milk_casein rennet_casein caseinate
    whey milk_whey dairy_whey cheese_whey
    cream milk_cream
    buttermilk cream_buttermilk
    barley malt malted_barley
    egg albumen yolk
    pork lard porcine
    beef bovine
    gelatin collagen
    yeast baker brewer
    algae algal
    hazelnut filbert
    macadamia bush
    shrimp prawn
    squid calamari
    grape raisin
    plum prune
    portabella portobello
    apple cider"""
# 마지막 말이 이것이면 종류만 다른 같은 원료로 센다('cream cheese', 'plum tomato')
SAME_HEAD = "cheese mushroom tomato pepper cherry apple orange tuna tea"

# 어느 이름에 붙어도 무엇인지를 바꾸지 않는 말. 이것만으로는 무엇이 들었는지 알 수 없다. 음식 이름을 바꾸는 말(gold, pine, seed, butter)은 넣지 않는다.
QUALITY = """
    acidified* active added alaska* alaskan* amylolytic aged alkalized anhydrous* artificial artificially atlantic* autolyzed baby* bitter bittersweet* black blanched* bleached blue boiled* boneless* broken
    brewed* bromated brown california* caramelized carbonated certified chilled* choice* chopped* coarse* concentrated condensed cooked corned* cracked crumbled* crushed crystalline*
    crystallized* cultured cured cut dark decaffeinated* defatted degermed degerminated dehydrated deodorized* derived desiccated* diced distilled drained*
    dried dry dutch* dutched* edible emulsified english enriched esterified* ethoxylated european* evaporated extra fermented filtered fine* finely* flaked* food fortified
    fractionated* fresh freshly* frozen fully* golden grade granulated grated* greek green grilled* ground heavy* heirloom* homogenized* hydrated hydrogenated hydrolyzed
    imported* inactivated* inactive insoluble instant* instantized interesterified* invert inverted* iodized* isolated italian julienned* kosher* large* lean* light limed liquid
    lite* live lowfat mechanically mediterranean* mexican microbial mild* milled minced mixed modified monohydrate* native natural naturally* nonfat nongmo* nonhydrogenated* nutritional
    organic organically* parboiled partially pacific* partly* pasteurized pearled* pearl* peeled pink pitted* plain popped* powdered prebiotic* precooked* prepared premium* pressed
    probiotic processed puffed* pulverized* pure purified* purple* quick* raised raw real reconstituted red reduced refined* regular* rehydrated rendered
    resistant* ripe ripened* roasted rolled rspo salted* select semisweet separated shredded* skim skimmed* skinless* sliced* slivered* small smoked soluble* sour sparkling*
    spanish split* sprouted stabilized standardized stoneground steamed* strained sustainable* sustainably* sweet sweetened textured toasted ultrafiltered* unbleached unbromated* uncured*
    unenriched* unmodified* unpasteurized* unrefined* unsalted unsulfured* unsulphured* unsweetened usda* virgin vital whipped* white whole wholemeal wild yellow"""

# 이름 바로 뒤에 붙는 부위와 꼴('garlic powder', 'soy protein isolate'). 앞에 이름이 없으면 무엇인지 모른다('mixed seeds', 'isolated protein').
FORM = """
    bud chunk concentrate crystal* extract fat fiber fibre* flower granule heart* husk* isolate juice kernel leaf leaves meat peel petal* piece powder protein pulp* puree rind*
    root seed skin* solid speck sprout* stalk* stem strip* zest*"""

# 첨가물의 쓰임. 바로 뒤에 이름을 적거나('emulsifier (soy lecithin)') 이름 뒤 괄호에 적었을 때만('citric acid (preservative)') 안다.
USE = """
    acidifier* acidulant anticaking antioxidant antimicrobial* emulsifier enhancer enrichment firming humectant* leavening mineral nutrient* preservative stabiliser stabilizer sweetener
    thickener*"""

# 이름 뒤 괄호 안에 홀로 적어도 되는 품질 표시
ASIDE = """
    bleached cooked dehydrated dried dry fractionated fresh frozen ground hydrogenated hydrolyzed kosher nongmo organic pasteurized powdered raw refined
    roasted salted smoked sweetened toasted unbleached unrefined unsalted unsweetened"""

# 성분표에 쓰는 말. 뜻을 바꾸지 않아 지우고 읽는다.
LABEL = "a allergen allergy an information ingredient made statement the trace used"

# 괄호 안에 있으면 속 성분을 일부만 적은 것으로 보는 말(LINK 가운데 and, or, of 만 빼고, LABEL 의 이 말들).
PARTIAL = "as by consisting contain containing contains for from in including includes is with made used"

# 토막을 나누는 말. 성분 한 칸이 이 말로 끝나면 잘린 것이다. 기호 & / + 도 같다.
LINK = "and as by consisting contain containing contains for from in including includes is of or with"

# 속 성분을 밝히지 않는 말(21 CFR 101.22). FDA 9종 밖의 알레르기를 확인 불가로 둔다(2026-12-28 사용자 결정).
UNDISCLOSED = """
    botanical color colorant colored coloring colour coloured colouring extractive flavor flavored flavoring flavour flavoured flavouring herb oleoresin
    seasoned seasoning spice spiced"""
# 어느 것인지 밝히지 않은 이름. 괄호에 원료를 적지 않으면 위와 같다.
GENERIC = "vegetable fruit berry citrus"
# 이름을 밝힌 색소로 보는 원료('beet juice (color)')
COLOR_SOURCES = "FDCCOLOR annatto anthocyanin beet betacarotene caramel carmine carotene carrot chlorophyll chlorophyllin cochineal curcumin paprika saffron spirulina titanium turmeric"

# 여러 원료로 만든 것. 바로 뒤 괄호에 주된 원료까지 적었을 때만 그 속 성분으로 판정한다. {괄호에 꼭 있어야 하는 것: 이름들}
COMPOUND = {
    # 괄호는 주된 원료가 있고 실제 원료가 둘 이상일 때만 전체 목록으로 본다(FILLER 는 세지 않는다)
    "GRAIN": """bread bread_crumb breadcrumb brownie_mix cake_mix pancake_mix breading batter cereal cookie cereal_mix cookie_base cookie_base_blend cookie_crumb cookie_dough cookie_piece cracker cracker_crumb crumb crust dough egg_noodle
        graham_cracker graham_cracker_crumb crisp_rice elbow_macaroni macaroni noodle pasta penne penne_pasta
        penne_rigate penne_rigate_pasta pizza_crust pretzel rigate rotini rotini_pasta sourdough spaghetti tortilla tortilla_chip vermicelli wafer""",
    "COCOA": "chocolate chocolate_chip chocolate_chunk chocolate_coating chocolate_liquor",
    "SUGAR": "caramel frosting fudge glaze icing jam jelly marshmallow nougat toffee",
    "FOOD": """bacon base blend broth chip coating cornichon crisp crumble custard dressing filling granola gravy ham hummus ketchup maraschino_cherry margarine marzipan mayonnaise mayonnaise_dressing meringue mix
        pepperoni pesto pickle pizza_topping praline preparation prosciutto relish salami sauce sausage stock surimi topping worcestershire_sauce yogurt_coating""",
}
# 실제 원료로 세지 않는 이름. ADDITIVE 는 REAL_ADDITIVE 말고는 모두 세지 않는다
FILLER = "salt water cornstarch tapioca arrowroot"
REAL_ADDITIVE = "yeast gelatin collagen"
# GRAIN 으로 치는 원료. 단백질·섬유·전분만 적힌 것('pea protein', 'corn starch')은 세지 않는다
GRAIN = """
    almond amaranth barley bean buckwheat cassava chickpea corn cornmeal durum farina flour garbanzo lentil masa millet oat pea potato quinoa rice rye semolina
    sorghum spelt tapioca teff wheat"""

# 'vegan cheese' 처럼 앞에 붙으면 무엇으로 만들었는지 알 수 없는 말. 식품 이름이면 괄호에 주된 원료를 적어야 한다.
SUBSTITUTE = "FREECLAIM imitation vegan vegetarian"  # FREECLAIM: 'dairy-free'·'egg-free' 처럼 하나만 없다는 말(label_gate._PHRASES)

# 혼입 문구('Made in a facility that also processes ...') 안에서만 아는 말로 보는 것.
STATEMENT = """
    also area at baked bakery be been bottled can common contact contaminated contamination could cross due equipment facilities facility factory
    handled handles handling has have it item its kitchen line machine machinery manufactured may might on other our
    packaged packed plant possible premises present process processes processing produced product production same
    shared stored that these this uses we where which"""
