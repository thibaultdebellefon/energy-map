"""CRUDE-OIL newsroom ingestion — the wide global net.

Pulls Google News RSS (English + Russian / Chinese / Arabic / Spanish) plus a
set of curated specialist wires, keeps only genuinely crude-market stories,
tags each with an outlet credibility tier + region + language, and writes them
to the `news` table (commodities_tags = ["crude"]). Foreign-language headlines
are translated to English in a capped backfill pass (title_en).

    python fetch_crude_news.py

Keyless and free. Idempotent — UNIQUE(url) upsert + 30-day pruning. The frontend
does the cross-source corroboration + scoring, so here we optimise for *reach*
and clean metadata, not for ranking.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import crude_sources as src
import news_rubrics
import store as db
import translate

UA = {"User-Agent": "Mozilla/5.0 (compatible; energy-map-crude/1.0)"}
PER_QUERY_CAP = 30          # keep volume sane; corroboration matters more than count
TRANSLATE_CAP = 90          # foreign headlines translated per run (free-tier friendly)


def _fetch(url: str) -> str | None:
    try:
        req = urllib.request.Request(url, headers=UA)
        return urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
    except Exception as e:  # noqa: BLE001
        # Some outlets (e.g. eia.gov) 403 a browser UA on urllib; retry with requests.
        try:
            import requests
            r = requests.get(url, headers={"User-Agent": "energy-map/1.0"}, timeout=25)
            r.raise_for_status()
            return r.text
        except Exception:
            print(f"    fetch failed ({type(e).__name__}): {url[:60]}…", file=sys.stderr)
            return None


def _http_link(link: str) -> bool:
    return bool(link) and bool(re.match(r"https?://", link, re.I))


def _clean(s: str | None) -> str:
    if not s:
        return ""
    s = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s, flags=re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _first(patterns, block) -> str | None:
    for p in patterns:
        m = re.search(p, block, re.S | re.I)
        if m:
            return m.group(1).strip()
    return None


def _items(raw: str) -> list[str]:
    b = re.findall(r"<item\b.*?</item>", raw, re.S | re.I)
    return b or re.findall(r"<entry\b.*?</entry>", raw, re.S | re.I)


def _parse_dt(block: str) -> str | None:
    raw = _first([r"<pubDate>(.*?)</pubDate>", r"<published>(.*?)</published>",
                  r"<updated>(.*?)</updated>", r"<dc:date>(.*?)</dc:date>"], block)
    if not raw:
        return None
    raw = _clean(raw)
    for parse in (parsedate_to_datetime,
                  lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))):
        try:
            dt = parse(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except Exception:
            continue
    return None


def _image(block: str) -> str | None:
    for pat in (r'<media:content[^>]+url="([^"]+)"',
                r'<media:thumbnail[^>]+url="([^"]+)"',
                r'<enclosure[^>]+url="([^"]+)"[^>]*type="image'):
        m = re.search(pat, block, re.I)
        if m and re.match(r"https?://", m.group(1)):
            return html.unescape(m.group(1))
    m = re.search(r'<img[^>]+src="([^"]+)"', block, re.I)
    if m and re.match(r"https?://", m.group(1)) and \
            re.search(r"\.(jpg|jpeg|png|webp)", m.group(1), re.I):
        return html.unescape(m.group(1))
    return None


def _domain(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url or "").split("/")[0].lower()


def _row(title, link, source, domain, ts, image, lang, region, tier) -> dict:
    date = ts[:10] if ts else None
    rubric = news_rubrics.classify(title, source_domain=domain)
    return {
        "id": hashlib.md5(link.encode()).hexdigest(), "title": title, "url": link,
        "source": source, "published_date": date, "published_at": ts,
        "snippet": None, "commodities_tags": json.dumps(["crude"]),
        "image": image, "rubric": rubric, "lang": lang, "region": region,
        "source_tier": round(float(tier), 3),
    }


def _harvest_google(feed: dict, seen: set) -> list[dict]:
    raw = _fetch(feed["url"])
    if not raw:
        return []
    foreign = feed["lang"] != "en"
    out = []
    for block in _items(raw)[:PER_QUERY_CAP]:
        title = _clean(_first([r"<title>(.*?)</title>"], block))
        link = _clean(_first([r"<link>(.*?)</link>"], block))
        if not title or not _http_link(link) or link in seen:
            continue
        # Google News appends " - Outlet"; the real outlet is in <source>.
        outlet = _clean(_first([r'<source[^>]*>(.*?)</source>'], block)) or ""
        src_url = _first([r'<source[^>]+url="([^"]+)"'], block) or ""
        dom = _domain(src_url) or "news.google.com"
        if outlet:
            title = re.sub(r"\s*[-–]\s*" + re.escape(outlet) + r"\s*$", "", title).strip()
        if not src.is_crude(title, foreign=foreign):
            continue
        ts = _parse_dt(block)
        tier = src.tier_for(dom, fallback=src.DEFAULT_TIER)
        region = src.region_for(dom, fallback=feed["region"])
        out.append(_row(title, link, outlet or "Google News", dom, ts,
                        _image(block), feed["lang"], region, tier))
        seen.add(link)
    print(f"  {feed['label'][:48]:48} {len(out):3} kept")
    return out


def _harvest_rss(name, url, lang, region, tier, seen) -> list[dict]:
    raw = _fetch(url)
    if not raw:
        return []
    dom = _domain(url)
    foreign = lang != "en"
    out = []
    for block in _items(raw)[:PER_QUERY_CAP]:
        title = _clean(_first([r"<title>(.*?)</title>"], block))
        link = _clean(_first([r"<link>(.*?)</link>", r'<link[^>]+href="([^"]+)"'], block))
        if not title or not _http_link(link) or link in seen:
            continue
        if not src.is_crude(title, foreign=foreign):
            continue
        ts = _parse_dt(block)
        out.append(_row(title, link, name, dom, ts, _image(block),
                        lang, region, tier))
        seen.add(link)
    print(f"  {name[:48]:48} {len(out):3} kept")
    return out


def _backfill_translations(conn, cap: int) -> int:
    """Translate recent foreign headlines that still lack an English version."""
    if db.BACKEND != "supabase":
        return 0
    cur = conn.cursor()
    cur.execute(
        "select url, title, lang from news where lang is not null and lang <> 'en' "
        "and title_en is null and published_date >= (current_date - 30) "
        "order by published_at desc nulls last limit %s", (cap,))
    todo = cur.fetchall()
    done = 0
    for url, title, lang in todo:
        en = translate.to_english(title, lang)
        if en:
            cur.execute("update news set title_en = %s where url = %s", (en, url))
            done += 1
    conn.commit()
    return done


def run() -> dict:
    seen: set = set()
    rows: list[dict] = []
    print("Google News (global net):")
    for feed in src.google_news_queries():
        rows += _harvest_google(feed, seen)
    print("Curated wires:")
    for name, url, lang, region, tier in src.RSS_FEEDS:
        rows += _harvest_rss(name, url, lang, region, tier, seen)

    conn = db.get_connection()
    db.init_db(conn)
    written = db.upsert_news(conn, rows)
    translated = _backfill_translations(conn, TRANSLATE_CAP)
    pruned = db.prune_news(conn, 30) if hasattr(db, "prune_news") else 0
    conn.close()
    return {"kept": len(rows), "written": written, "translated": translated,
            "pruned": pruned}


def main() -> None:
    rep = run()
    print(f"\nCrude news: {rep['kept']} crude-relevant items, "
          f"{rep['translated']} translated, {rep['pruned']} pruned.")


if __name__ == "__main__":
    main()
