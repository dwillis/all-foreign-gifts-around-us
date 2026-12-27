"""Deterministic reporting fields derived from published descriptions and labels."""

import re
import unicodedata


# Use an explicit crosswalk. Removing "Republic of" generically conflates
# different countries, notably the two Congos.
_COUNTRIES = {
    "Afghanistan": ["Islamic Republic of Afghanistan"],
    "Algeria": ["People's Democratic Republic of Algeria"],
    "Argentina": ["Argentine Republic"],
    "Azerbaijan": ["Republic of Azerbaijan"],
    "Bahamas": ["Commonwealth of The Bahamas", "The Bahamas"],
    "Bahrain": ["Kingdom of Bahrain"],
    "Bangladesh": ["The People's Republic of Bangladesh", "People's Republic of Bangladesh"],
    "Belgium": ["Kingdom of Belgium"],
    "Bosnia and Herzegovina": ["Bosnia & Herzegovina"],
    "Brazil": ["Federative Republic of Brazil"],
    "Brunei": ["Brunei Darussalam"],
    "China": ["People's Republic of China", "PRC", "P.R.C."],
    "Colombia": ["Republic of Colombia"],
    "Comoros": ["Union of the Comoros"],
    "Cyprus": ["Republic of Cyprus"],
    "Czech Republic": ["Czechia"],
    "Côte d'Ivoire": ["Ivory Coast"],
    "Democratic Republic of the Congo": ["Democratic Republic of Congo", "DRC"],
    "Egypt": ["Arab Republic of Egypt", "The Arab Republic of Egypt"],
    "Eswatini": ["Swaziland"],
    "France": ["French Republic"],
    "Gabon": ["Gabonese Republic"],
    "Gambia": ["The Gambia"],
    "Germany": ["Federal Republic of Germany"],
    "Greece": ["Hellenic Republic"],
    "India": ["Republic of India"],
    "Iraq": ["Republic of Iraq"],
    "Italy": ["Italian Republic"],
    "Jordan": ["Hashemite Kingdom of Jordan"],
    "Kyrgyzstan": ["Kyrgyz Republic"],
    "Laos": ["Lao People's Democratic Republic"],
    "Lebanon": ["Lebanese Republic", "Republic of Lebanon"],
    "Liberia": ["Republic of Liberia"],
    "Libya": ["Great Socialist People's Libyan Arab Jamahiriya"],
    "Marshall Islands": ["Republic of the Marshall Islands"],
    "Mexico": ["United Mexican States"],
    "Moldova": ["Republic of Moldova"],
    "Myanmar": ["Burma", "Union of Burma", "Republic of the Union of Myanmar"],
    "Netherlands": ["Kingdom of the Netherlands", "The Netherlands"],
    "Nigeria": ["Federal Republic of Nigeria"],
    "North Korea": ["Democratic People's Republic of Korea", "DPRK"],
    "North Macedonia": ["Macedonia", "Republic of Macedonia"],
    "Oman": ["Sultanate of Oman"],
    "Pakistan": ["Islamic Republic of Pakistan"],
    "Palau": ["Republic of Palau"],
    "Philippines": ["Republic of the Philippines"],
    "Poland": ["Republic of Poland"],
    "Republic of the Congo": ["Republic of Congo"],
    "Republic of Korea": ["South Korea", "The Republic of Korea", "Republic of South Korea", "ROK"],
    "Russia": ["Russian Federation"],
    "Saudi Arabia": ["Kingdom of Saudi Arabia"],
    "Slovakia": ["Slovak Republic"],
    "Sri Lanka": ["Democratic Socialist Republic of Sri Lanka"],
    "Syria": ["Syrian Arab Republic"],
    "Taiwan": ["Chinese Taipei (Taiwan)", "Chinese Taipei"],
    "Tanzania": ["United Republic of Tanzania"],
    "Thailand": ["Kingdom of Thailand"],
    "Timor-Leste": ["Democratic Republic of Timor-Leste", "East Timor"],
    "Turkey": ["Türkiye"],
    "United Arab Emirates": ["UAE", "U.A.E."],
    "United Kingdom": ["United Kingdom of Great Britain and Northern Ireland",
                       "Great Britain and Northern Ireland", "UK", "U.K."],
    "Uruguay": ["Oriental Republic of Uruguay"],
    "Vietnam": ["Socialist Republic of Vietnam", "Viet Nam"],
    "Yemen": ["Republic of Yemen"],
}


def _key(label: str) -> str:
    label = unicodedata.normalize("NFKD", label.casefold().replace("’", "'"))
    return "".join(c for c in label if not unicodedata.combining(c))


_ALIASES = {_key(name): country for country, aliases in _COUNTRIES.items() for name in [country, *aliases]}


def normalize_country(label: str | None, donor: str = "") -> str | None:
    """Keep unfamiliar labels and avoid assigning a single country to joint gifts."""
    label = " ".join((label or "").split())
    key = _key(label)
    if key in {"", "unknown", "n/a", "none", "not specified", "not provided", "withheld"} or ";" in label:
        return None
    if key == "korea" and re.search(r"\b(?:Seoul|Daejeon|Deajeon|Republic of Korea)\b", donor, re.I):
        if "democratic" not in donor.casefold():
            return "Republic of Korea"
    return _ALIASES.get(key, label)


# Older notices often describe services directly without a TRAVEL prefix.
# A travel bag, travel clock or souvenir from a trip remains a tangible gift.
_TRAVEL = re.compile(
    r"^(?:gifts? of travel\b|travel\s*(?:$|[:—–-]|,|\b(?:to|by|from|within|expenses)\b)"
    r"|(?:in-kind |hotel )?lodging\b|hotel (?:stay|expenses|and meals)"
    r"|(?:\d+|one|two|three|four|five|six|seven) (?:nights?|days?) (?:at (?:a )?hotel|hotel stay|lodging)"
    r"|(?:ground |local |in-country )?transportation\b|in-country travel\b"
    r"|(?:round[ -]?trip )?(?:air ?fare|air(?:line)? tickets?|air (?:travel|trip)|flights?)\b"
    r"|helicopter (?:transport|travel)|shuttle service|standard single room|passage on a chartered"
    r"|accommodations? (?:in|for|and food)|meals\b|food and lodging|lunch and dinner in"
    r"|(?:expended for|expenses for) (?:commercial air|hotel|air|lodging)"
    r"|(?:\$[\d,.]+ )?reimbursement for (?:basic )?travel|travelers cheques to cover"
    r"|group bus tours|use of van to escort|attended the annual meeting|all expense paid participation"
    r"|attendance and participation at|a car and driver during official travel)",
    re.IGNORECASE,
)


def gift_type(description: str) -> str:
    return "travel" if _TRAVEL.search(" ".join(description.split())) else "tangible"
