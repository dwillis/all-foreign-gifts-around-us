"""Rule-based gift types: the fallback for descriptions the LLM hasn't classified.

A description is split into the separate objects it lists, and each object takes
the type of the first word that names a kind of thing. Containers and frames
("box", "case") only count when nothing more specific is mentioned, so "watch in
a wooden box" is a watch.
"""

import re

from foreign_gifts.pipeline.standardize import is_travel

JEWELRY = "Jewelry"
WATCHES = "Watches & clocks"
ART = "Art, models & photographs"
BOOKS = "Books, music & documents"
TEXTILES = "Rugs & textiles"
CLOTHING = "Clothing & accessories"
TABLEWARE = "Tableware & home decor"
WEAPONS = "Weapons & armor"
FOOD = "Food & drink"
MEDALS = "Coins, medals & plaques"
ELECTRONICS = "Electronics"
PENS = "Pens & desk items"
FRAGRANCE = "Fragrance & personal care"
SPORTS = "Sports, games & music-making"
ANIMALS = "Animals & plants"
TRAVEL = "Travel & hospitality"
OTHER = "Other"

GIFT_TYPES = [
    JEWELRY, WATCHES, ART, BOOKS, TEXTILES, CLOTHING, TABLEWARE, WEAPONS, FOOD, MEDALS,
    ELECTRONICS, PENS, FRAGRANCE, SPORTS, ANIMALS, TRAVEL, OTHER,
]  # fmt: skip

_SPECIFIC = {
    JEWELRY: r"necklaces?|necklets?|bracelets?|bangles?|ear-?rings?|(?<!key )rings?(?! binder)|brooch(es)?|broach|pendants?|lockets?|cuff-?\s?links?|tiaras?|jewel(le)?ry(?! (box|case|chest))|lapel pins?|(tie|stick) ?(pins?|clips?|bars?|tacks?)|anklets?|(neck|gold|silver) chains?|chokers?|strands? of|rosar(y|ies)|prayer beads|worry beads|misbaha|loose (stones?|gem\w*|diamonds?)|pins?",
    WATCHES: r"(wrist|pocket|stop)?-?watch(es)?(?! (box|winder|case))|timepieces?|clocks?|chronographs?|rolex|longines|tissot|omega(?! 3)|rado|movado|chopard|raymond weil|baume|hublot|breitling|audemars|patek|wrist ?watch",
    ART: r"paintings?|portraits?|pictures?|sculptures?|statues?|statuettes?|statuary|figur(e|ine)s?|busts?|art ?works?|(piece|work) of art|art(?! (book|deco))|drawings?|lithographs?|prints?(?! (scarf|dress|tie|shirt))|etchings?|engravings?|sketch(es)?|water-?colou?rs?|calligraph\w+|canvas(?! (bag|tote|case|cover))|photo(graph)?s?(?! (album|book|frame))|model|replicas?|miniatures?|diorama|mosaics?|carvings?|icons?|masks?|totems?|collages?|murals?|scrolls?|tapestr(y|ies)|wall hangings?|hand-?carved|carved|maps?|paper-?cut\w*|scissor-cut|friezes?|bas-relief|reliefs?|artifacts?|fossils?|obelisks?|reproductions?|scene|ships?|dhow|boats?|gondola|globes?|ankh|falcons? (on|with|in)|(horse|camel|elephant|eagle|dragon|lion)s?",
    BOOKS: r"(?<!pocket)(cook)?books?|antholog(y|ies)(?! ?(ends?|marks?|stand))|albums?|volumes?|manuscripts?|quran|koran|bibles?|torah|haggadah|encyclop\w+|dvds?|cds?|compact discs?|publications?|magazines?|documents?(?! (case|holder|bag))|letters?(?! (opener|holder|rack))|certificates?|stamps?|newspapers?|passports?|facsimiles?|poems?|diar(y|ies)|journals?|records?|usb (stick|drive)",
    TEXTILES: r"(?<!table )rugs?|carpets?|kilims?|blankets?|throws?|textiles?|fabrics?|cloths?|table-?cloths?|linens?(?! (shirt|jacket|dress|suit))|silk(?! (tie|scar\w+|shawl|neck\w*|robe|dress|shirt|jacket|cord|blouse|wrap|square))|napkins?|table ?runners?|place-?mats?|quilts?|bedspreads?|pillows?|cushions?|towels?|embroider(y|ies)|batik|flags?|banners?|pennants?|bolts? of|curtains?|duvet",
    CLOTHING: r"robes?|dress(es)?|gowns?|jackets?|coats?|suits?|shirts?|blouses?|vests?|scar(f|ves)|shawls?|(neck|bow)?-?ties?|wraps?|pashminas?|hats?|caps?|(head|hand)(dress|wear|scarf|gear)|abayas?|kimonos?|saris?|hanboks?|caftans?|kaftans?|thobes?|bisht|cloaks?|capes?|ponchos?|belts?|gloves?|shoes?|boots?|slippers?|clogs?|blazers?|(neck)?scarves|sandals?|sweaters?|jerseys?|tunics?|costumes?|outfits?|clothing|garments?|uniforms?|turbans?|kef+iyehs?|chapans?|(hand|shoulder|tote|carry\w*|duffel|duffle|sports?|messenger|garment|evening|travel|gym|golf|canvas|leather|laptop)[ -]?bags?|purses?|clutch(es)?|wallets?|billfolds?|brief-?cases?|suit-?cases?|luggage|back-?packs?|satchels?|portfolios?|card (holder|case)s?|sunglasses|umbrellas?|fans?|handkerchiefs?|key ?(chain|ring|fob|holder)s?|trunks?|attach[eé]|money clips?|walking (stick|cane)s?|canes?|collars?|crowns?|bags?",
    TABLEWARE: r"bowls?|vases?|plates?|platters?|trays?|cups?|mugs?|goblets?|chalices?|(tea|coffee|dinner|dining|serving|flatware|dessert|place|breakfast|bar|decanter) (set|service|setting)s?|tea-?pots?|coffee ?pots?|pots?|pitchers?|ewers?|jugs?|urns?|jars?|decanters?|carafes?|(wine|drinking|champagne|shot|crystal) ?glass(es)?|tumblers?|china(?! (box|doll))|dinnerware|flatware|cutlery|silverware|tableware|stemware|dish(es)?|saucers?|spoons?|forks?|samovars?|candle(sticks?| ?holders?|labras?)|candles?|lamps?|lanterns?|chandeliers?|candelabras?|canisters?|baskets?|centerpieces?|ornaments?|mirrors?|tables?(?! (cloth|top|runner))|chairs?|stools?|furniture|cabinets?|(incense|perfume|oil) burners?|mubkhar\w*|censers?|caskets?|coasters?|corkscrews?|ash ?trays?|humidors?|ice buckets?|hookahs?|music box(es)?|eggs?|tiles?|screens?|paperweights?|pottery|porcelain|ceramics?|glassware|crystal|kettles?|decorative|planters?|vessels?|flasks?|thermos|tankards?|quaich|chests?|consoles?|door ?knockers?",
    WEAPONS: r"swords?|sabers?|sabres?|daggers?|knife|knives|khanjars?|jambiyas?|scimitars?|bayonets?|rifles?|pistols?|(shot|hand|machine)?guns?|revolvers?|muskets?|fire ?arms?|hatchets?|kalashnikov|ak[-– ]?47|carbines?|shields?|spears?|axes?|tomahawks?|bows? and arrows?|crossbow|arrows?|helmets?|kabuto|armou?r|kris|keris|kukris?|machetes?|cannons?|ammunition|weapons?|scabbards?|katana|mace",
    FOOD: r"wines?(?! (glass|opener|bucket|set|rack|cooler|decanter|cup|goblet|stopper|coaster))|champagne(?! (glass|flute|bucket|cooler|colou?r|pearl|gold))|cognac|brandy|whisk(e)?y|scotch|vodka|rum|sake|liquor|liqueurs?|spirits|beers?|teas?(?! (set|service|cup|pot|box|caddy|chest|glass|towel|table|kettle|tray))|coffee(?! (set|pot|cup|table|service|mug|maker|urn|machine|tray))|chocolates?|dates(?! back)|candy|candies|sweets|cakes?|cookies|biscuits|pastr(y|ies)|baklava|cavia?r|cavier|cheeses?|hams?|meats?|beef|honey|olive oil|spices?|saffron|nuts|pistachios|fruits?|food\w*|ginseng|cigars?|cigarettes?|tobacco|bottles? of(?! (perfume|cologne|fragrance|eau|scent))|perishables?|jams?|salmon|oysters|mushrooms?|truffles",
    MEDALS: r"coins?|medals?|medallions?|plaques?|troph(y|ies)|awards?|ingots?|bullion|gold bars?|commemorative (plate|token)|order of|decorations?(?! of)|insignias?|badges?|seals?|crests?|emblems?|keys? to the city|tokens?|currency|bank ?notes?|patches",
    ELECTRONICS: r"i-?pads?|i-?phones?|i-?pods?|laptops?|computers?|tablets?(?! of)|cameras?|camcorders?|televisions?|tvs?|(cell|mobile|smart|satellite)?-?\s?phones?|telephones?|blackberry|samsung galaxy|electronics?|speakers?|headphones|air-?pods|ear-?buds|kindle|radios?|gps|drones?|game consoles?|playstation|smart ?watch(es)?|binoculars?|telescopes?|microscopes?|dvd players?|projector|(phone|wireless) chargers?|power ?bank",
    PENS: r"pens?|(fountain|ballpoint|rollerball) pens?|pencils?|letter openers?|desk (set|clock|accessor\w+|organizer)s?|ink ?wells?|ink ?stones?|book-?ends?|bookmarks?|stationery|note-?(book|pad)s?|agendas?|planners?|business card holders?|writing (set|instrument)s?|cigarette lighters?|lighters?|magnifying glass|calculator|mouse ?pad",
    FRAGRANCE: r"perfumes?(?! (bottle holder|burner))|colognes?|fragrances?|eau de \w+|parfum|oud|oudh|incense(?! burner)|bakhoor|scents?|soaps?|cosmetics?|lotions?|skin ?care|bath (products?|salts?|set)|toiletr\w+|shav\w+|(skin|hand|face) creams?|make-?up|spa products|amouage|essential oils?|beauty products?",
    SPORTS: r"chess|backgammon|checkers|dominoe?s?|(playing )?cards(?! holder)|games?|puzzles?|toys?|dolls?|teddy bears?|stuffed animals?|golf|soccer|foot-?balls?|basket-?balls?|base-?balls?|rugby|cricket|hockey|tennis|bicycles?|bikes?|skis?|surf-?boards?|skate-?boards?|sadd?les?|bridles?|riding (crop|boot)s?|fishing|kites?|guitars?|violins?|flutes?|drums?|lutes?|ouds?(?= (instrument|with case))|pianos?|harps?|dombra|musical instruments?|trumpets?|horns?|boomerang|didgeridoo|balls?|rac(k|qu)ets?|paddles?|oars?",
    ANIMALS: r"live \w+|pupp(y|ies)|dogs? \(live|kittens?|floral arrangements?|flower arrangements?|bouquets?|(?<!with )flowers(?= (in|and|with) (a )?vase)|orchids?|bonsai|seedlings?|saplings?|(olive|cherry|fig|lemon) trees?|plants?|seeds",
}
_GENERIC = {
    TABLEWARE: r"box(es)?|cases?|chests?|containers?|holders?|bottles?|glass(es)?|sets?|silver|brass|copper|marble|lacquer\w*|bucket|stand|bells?|burners?|table",
    ART: r"framed?|panels?|images?|depict\w+|displays?|wood(en)?|bronze|stone|rock|camel|horse|falcon|eagle|elephant|souvenirs?",
    CLOTHING: r"leather",
    MEDALS: r"gold",
    TEXTILES: r"wool|woven|hand-?woven|cotton|embroidered",
}


def _compile(types: dict[str, str]) -> dict[str, re.Pattern]:
    return {name: re.compile(rf"(?<![\w-])(?:{pattern})(?!\w)", re.IGNORECASE) for name, pattern in types.items()}


_SPECIFIC_RE = _compile(_SPECIFIC)
_GENERIC_RE = _compile(_GENERIC)
_SPLIT = re.compile(r";|(?<=[a-z\)\"”’'])\.\s+(?=[A-Z0-9“\"‘])|(?:^|\s)\d{1,2}[.)]\s+")

# "a watch with a leather strap", "a box containing a watch": which end names the gift?
_CONTAINS = re.compile(r"\b(?:containing|contains|holding|filled with|consisting of|including|includes|set of)\b", re.IGNORECASE)
_DETAIL = re.compile(
    r"\b(?:with|depicting|featuring|showing|displaying|engraved|inscribed|embossed|decorated|presented|housed|encased|"
    r"mounted|adorned|surrounded|inlaid|in an?|on an?|of the|bearing|representing|entitled|titled|by)\b|[“\"‘,:]",
    re.IGNORECASE,
)

_MATERIALS = {
    "gold": r"gold(?!-?(tone|colou?red|plated|en))|karat|\d+k\b", "gold-plated": r"gold[- ]plated|gilt|gilded",
    "silver": r"silver(?!-?(tone|colou?red|plated))", "platinum": "platinum", "bronze": "bronze", "brass": "brass",
    "copper": "copper", "diamond": "diamonds?", "emerald": "emeralds?", "ruby": "rub(y|ies)", "sapphire": "sap+hires?",
    "pearl": r"(?<!mother of )(?<!mother-of-)pearls?", "mother of pearl": "mother[- ]of[- ]pearl", "lapis lazuli": "lapis",
    "jade": "jade", "amber": "amber", "crystal": "crystal", "porcelain": "porcelain", "marble": "marble", "ivory": "ivory(?! colou?r)",
    "silk": "silk", "wool": "wool(l?en)?", "cashmere": "cashmere", "leather": "leather", "wood": "wood(en)?",
    "crocodile": "crocodile|alligator", "ostrich": "ostrich",
}  # fmt: skip
_MATERIALS_RE = _compile(_MATERIALS)


def split_items(description: str) -> list[str]:
    """Split a description into the objects it lists."""
    return [part.strip(" .,") for part in _SPLIT.split(description or "") if part and part.strip(" .,")]


def _earliest(patterns: dict[str, re.Pattern], text: str) -> str | None:
    hits = [(m.start(), -len(m.group()), name) for name, p in patterns.items() if (m := p.search(text))]
    return min(hits)[2] if hits else None


def _last(text: str) -> str | None:
    hits = [(m.end(), len(m.group()), name) for name, p in _SPECIFIC_RE.items() for m in p.finditer(text)]
    return max(hits)[2] if hits else None


def item_type(item: str) -> str | None:
    """The type of a single object, or None if no word gives it away."""
    head = _DETAIL.split(item, maxsplit=1)[0]
    parts = _CONTAINS.split(item, maxsplit=1)
    # In order: what the opening words name, what the thing contains, then anything mentioned.
    if len(parts) == 2 and re.search(r"\b(box|case|set|chest|basket|bag|package|gift)\b", parts[0], re.IGNORECASE):
        named = _last(parts[0])  # "jewelry set including..." has already said what it is
        found = named if named not in (None, TABLEWARE, CLOTHING, OTHER) else _earliest(_SPECIFIC_RE, parts[1])
        if found:
            return found
    # English puts the noun last ("silver horse clock"), so take the last specific word in the head.
    return _last(head) or _earliest(_SPECIFIC_RE, item) or _earliest(_GENERIC_RE, item)


def classify_by_rules(description: str) -> dict:
    """Return the same fields as the LLM classification, minus the unusual score."""
    if is_travel(description):
        return {"gift_type": TRAVEL, "other_types": [], "items": [], "materials": []}
    items = split_items(description)
    types = [t for t in map(item_type, items) if t]
    distinct = list(dict.fromkeys(types))
    return {
        # The first object listed leads the description, so it sets the main type.
        "gift_type": distinct[0] if distinct else OTHER,
        "other_types": distinct[1:],
        "items": items if len(items) > 1 else [],
        "materials": [name for name, p in _MATERIALS_RE.items() if p.search(description or "")],
    }
