"""Source registry + relevance logic for the CRUDE-OIL newsroom.

Philosophy (set by the product owner): be like a trading desk with ears
everywhere — cast a very wide global net (Google News in several languages +
curated specialist wires), but keep only what is genuinely about the crude-oil
market. The credibility *tier* and *region* travel with each story so the
frontend can cross-reference sources and surface a tight, high-signal feed
rather than 3000 headlines.

Nothing here is paid or account-gated. Google News and all feeds are keyless.
"""
from __future__ import annotations

import re
import urllib.parse

# --------------------------------------------------------------------------- #
#  Google News RSS — the broad, global backbone.                              #
#  Each query returns up to ~100 items from outlets worldwide; Google tells us #
#  the originating outlet, so we still get credibility/region per story.       #
# --------------------------------------------------------------------------- #
_GN = "https://news.google.com/rss/search?q={q}&hl={hl}&gl={gl}&ceid={gl}:{lc}"

# (query, lang, region, hl, gl, lc). lang drives translation; region is display.
_GOOGLE_QUERIES = [
    # ---- English: the global crude market, 360° --------------------------- #
    ("crude oil OPEC", "en", "opec", "en-US", "US", "en"),
    ("crude oil price forecast", "en", "global", "en-US", "US", "en"),
    ("Brent crude", "en", "global", "en-US", "US", "en"),
    ("WTI crude oil", "en", "us", "en-US", "US", "en"),
    ("OPEC+ production cut quota", "en", "opec", "en-US", "US", "en"),
    ("Russian oil sanctions Urals", "en", "russia", "en-US", "US", "en"),
    ("Iran oil exports sanctions", "en", "middle_east", "en-US", "US", "en"),
    ("Venezuela crude oil", "en", "latam", "en-US", "US", "en"),
    ("Strait of Hormuz oil tanker", "en", "middle_east", "en-US", "US", "en"),
    ("Red Sea shipping oil attack", "en", "middle_east", "en-US", "US", "en"),
    ("US crude oil inventories EIA", "en", "us", "en-US", "US", "en"),
    ("Strategic Petroleum Reserve", "en", "us", "en-US", "US", "en"),
    ("US shale oil production", "en", "us", "en-US", "US", "en"),
    ("China crude oil imports demand", "en", "china", "en-US", "US", "en"),
    ("India crude oil imports", "en", "asia", "en-US", "US", "en"),
    ("oil refinery outage fire", "en", "global", "en-US", "US", "en"),
    ("Druzhba pipeline crude", "en", "europe", "en-US", "US", "en"),
    ("Nigeria Libya crude oil output", "en", "africa", "en-US", "US", "en"),
    ("Saudi Aramco crude pricing OSP", "en", "middle_east", "en-US", "US", "en"),
    ("oil tanker dark fleet", "en", "global", "en-US", "US", "en"),
    ("OPEC meeting decision Vienna", "en", "opec", "en-US", "US", "en"),
    ("CPC pipeline Kazakhstan crude exports", "en", "asia", "en-US", "US", "en"),
    ("Guyana ExxonMobil oil production", "en", "latam", "en-US", "US", "en"),
    ("China teapot refinery crude stockpiling", "en", "china", "en-US", "US", "en"),
    ("oil price bank forecast Goldman Morgan", "en", "global", "en-US", "US", "en"),
    ("US gasoline distillate demand stocks", "en", "us", "en-US", "US", "en"),
    ("oil tanker seized sanctions evasion", "en", "global", "en-US", "US", "en"),
    # ---- Foreign languages: closer to the source, translated later -------- #
    ("нефть Urals экспорт цена", "ru", "russia", "ru", "RU", "ru"),
    ("ОПЕК добыча нефти", "ru", "russia", "ru", "RU", "ru"),
    ("原油 进口 价格", "zh", "china", "zh-CN", "CN", "zh-Hans"),
    ("石油 欧佩克 减产", "zh", "china", "zh-CN", "CN", "zh-Hans"),
    ("النفط الخام أوبك أسعار", "ar", "middle_east", "ar", "SA", "ar"),
    ("صادرات النفط الخليج", "ar", "middle_east", "ar", "SA", "ar"),
    ("petróleo crudo OPEP precio", "es", "latam", "es-419", "MX", "es-419"),
    ("petróleo Venezuela PDVSA", "es", "latam", "es-419", "MX", "es-419"),
    ("petróleo Petrobras pré-sal exportação", "pt", "latam", "pt-BR", "BR", "pt-419"),
]


def google_news_queries() -> list[dict]:
    out = []
    for q, lang, region, hl, gl, lc in _GOOGLE_QUERIES:
        url = _GN.format(q=urllib.parse.quote(q), hl=hl, gl=gl, lc=lc)
        out.append({"url": url, "lang": lang, "region": region,
                    "label": f"Google News · {q}", "via": "googlenews"})
    return out


# --------------------------------------------------------------------------- #
#  Curated specialist feeds — high reliability, direct from the outlet.        #
#  (source, url, lang, region, tier). Tier 0..1 — see DOMAIN_TIER notes.       #
# --------------------------------------------------------------------------- #
RSS_FEEDS = [
    ("EIA Today in Energy", "https://www.eia.gov/rss/todayinenergy.xml", "en", "us", 0.96),
    ("OilPrice", "https://oilprice.com/rss/main", "en", "global", 0.62),
    ("Rigzone", "https://www.rigzone.com/news/rss/rigzone_latest.aspx", "en", "global", 0.66),
    ("World Oil", "https://www.worldoil.com/rss?feed=news", "en", "us", 0.66),
    ("gCaptain", "https://gcaptain.com/feed/", "en", "global", 0.6),
    ("Hellenic Shipping News", "https://www.hellenicshippingnews.com/feed/", "en", "global", 0.55),
    ("Offshore Technology", "https://www.offshore-technology.com/feed/", "en", "global", 0.58),
    ("NS Energy", "https://www.nsenergybusiness.com/feed/", "en", "global", 0.55),
    ("SHANA (Iran Oil Ministry)", "https://en.shana.ir/rss", "en", "middle_east", 0.5),
    ("TASS Economy", "https://tass.com/rss/v2.xml", "en", "russia", 0.5),
]


# --------------------------------------------------------------------------- #
#  Credibility tiers by outlet (0.2 .. 1.0). Wires & official agencies top;    #
#  specialist trade press high; aggregators/unknown low but still ingested —   #
#  the frontend lifts them only when several independent sources corroborate.  #
# --------------------------------------------------------------------------- #
DOMAIN_TIER = {
    # Tier 1 — agencies, official, top wires
    "reuters.com": 0.98, "bloomberg.com": 0.97, "eia.gov": 0.96, "iea.org": 0.96,
    "opec.org": 0.95, "apnews.com": 0.92, "ft.com": 0.92, "wsj.com": 0.9,
    "spglobal.com": 0.9, "argusmedia.com": 0.9, "cnbc.com": 0.82, "afp.com": 0.9,
    "energyintel.com": 0.88, "platts.com": 0.9, "upstreamonline.com": 0.82,
    # Tier 2 — specialist trade press
    "oilprice.com": 0.62, "rigzone.com": 0.66, "worldoil.com": 0.66,
    "ogj.com": 0.68, "gcaptain.com": 0.6, "hellenicshippingnews.com": 0.55,
    "offshore-technology.com": 0.58, "nsenergybusiness.com": 0.55,
    "naturalgasintel.com": 0.6, "tankterminals.com": 0.5, "kpler.com": 0.7,
    # Tier 2 — big general press that covers oil well
    "nytimes.com": 0.85, "theguardian.com": 0.8, "aljazeera.com": 0.72,
    "scmp.com": 0.72, "economictimes.indiatimes.com": 0.66, "livemint.com": 0.64,
    "hindustantimes.com": 0.6, "business-standard.com": 0.62, "nikkei.com": 0.8,
    # State / national agencies — valuable signal, lower independent weight
    "tass.com": 0.5, "interfax.com": 0.55, "rbc.ru": 0.55, "kommersant.ru": 0.6,
    "shana.ir": 0.5, "xinhuanet.com": 0.5, "globaltimes.cn": 0.45,
    "presstv.ir": 0.4, "sputnikglobe.com": 0.35, "rt.com": 0.35,
    "arabnews.com": 0.62, "thenationalnews.com": 0.66, "zawya.com": 0.6,
    "argaam.com": 0.6, "spa.gov.sa": 0.6,
}
DEFAULT_TIER = 0.33          # unknown outlet — ingested, lifted only by corroboration


def _clean_domain(domain: str) -> str:
    d = (domain or "").lower().strip()
    d = d.split("://")[-1]           # drop any scheme
    d = d.split("/")[0]              # drop any path
    d = d.split("@")[-1]             # drop userinfo
    d = d.split(":")[0]             # drop port
    if d.startswith("www."):
        d = d[4:]
    return d


def tier_for(domain: str, fallback: float | None = None) -> float:
    # Boundary match only — "notreuters.com.evil" must NOT inherit reuters' tier.
    d = _clean_domain(domain)
    for key, val in DOMAIN_TIER.items():
        if d == key or d.endswith("." + key):
            return val
    return fallback if fallback is not None else DEFAULT_TIER


# Rough region inference for outlets we did not pin to a feed (display only).
# Matched against the cleaned domain: TLD suffixes OR a registered domain.
_REGION_TLD = {
    ".ru": "russia", ".cn": "china", ".ir": "middle_east", ".sa": "middle_east",
    ".ae": "middle_east", ".qa": "middle_east", ".in": "asia",
}
_REGION_DOMAIN = {
    "russia": ["tass.com", "interfax.com", "rbc.ru", "kommersant.ru", "sputnikglobe.com", "rt.com"],
    "middle_east": ["shana.ir", "arabnews.com", "thenationalnews.com", "zawya.com",
                    "argaam.com", "spa.gov.sa", "presstv.ir", "aljazeera.com"],
    "china": ["xinhuanet.com", "globaltimes.cn", "scmp.com", "caixin.com", "chinadaily.com.cn"],
    "us": ["eia.gov", "cnbc.com", "wsj.com", "houstonchronicle.com"],
    "asia": ["economictimes.indiatimes.com", "livemint.com", "hindustantimes.com",
             "business-standard.com", "nikkei.com"],
}


def region_for(domain: str, fallback: str = "global") -> str:
    d = _clean_domain(domain)
    if not d:
        return fallback
    for region, domains in _REGION_DOMAIN.items():
        if any(d == k or d.endswith("." + k) for k in domains):
            return region
    for tld, region in _REGION_TLD.items():
        if d.endswith(tld):
            return region
    return fallback


# --------------------------------------------------------------------------- #
#  Crude-oil relevance. English headlines must clearly be about the crude      #
#  market; the usual "oil" false-friends are rejected. Foreign-language items  #
#  come from oil-specific queries, so topicality is already guaranteed there.  #
# --------------------------------------------------------------------------- #
_ACCEPT = re.compile(
    r"(crude|\bwti\b|\bbrent\b|\bopec\b|\bopec\+|petroleum|\bbbl\b|"
    r"barrel|shale|\bspr\b|strategic petroleum|urals|\bdubai crude\b|"
    r"oil (price|prices|output|production|export|exports|import|imports|demand|"
    r"supply|futures|cargo|tanker|rig|refinery|refineries|inventory|inventories|"
    r"stocks|embargo|sanction|pipeline|field|major|minister|glut|market)|"
    r"(price|output|production|export|import|demand|supply|futures|cargo|tanker|"
    r"rig|refinery|inventory|barrel)s? of oil|oil and gas|crude)", re.I)
_REJECT = re.compile(
    r"(palm oil|olive oil|vegetable oil|cooking oil|sunflower oil|soybean oil|"
    r"coconut oil|essential oil|cbd oil|hemp oil|fish oil|castor oil|snake oil|"
    r"oil painting|oil change|motor oil|engine oil|castrol|edmonton oilers|"
    r"\boilers\b|baby oil|hair oil|mustard oil|tea tree|canola|olive-oil)", re.I)


def is_crude(title: str, foreign: bool = False) -> bool:
    t = title or ""
    if _REJECT.search(t):
        return False
    if foreign:                       # came from an oil-specific foreign query
        return True
    return bool(_ACCEPT.search(t))
