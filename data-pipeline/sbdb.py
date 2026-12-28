"""Supabase (Postgres) write layer — a drop-in for db.py used by the fetchers
when running against Supabase (env SUPABASE_POOLER_URL / SUPABASE_DB_URL set).
Same function names as db.py so callers just swap the import. The pipeline in
GitHub Actions uses the Transaction pooler (IPv4) via SUPABASE_POOLER_URL.
"""
from __future__ import annotations

import json
import os

import psycopg2
from psycopg2.extras import Json, execute_values


def _dsn() -> str:
    dsn = (os.environ.get("SUPABASE_POOLER_URL")
           or os.environ.get("SUPABASE_DB_URL") or "").strip()
    if not dsn:
        raise RuntimeError("No SUPABASE_POOLER_URL / SUPABASE_DB_URL in env")
    return dsn


def get_connection(*_a, **_k):
    return psycopg2.connect(_dsn(), sslmode="require", connect_timeout=20)


def init_db(conn) -> None:
    """Base schema is created by supabase_migrate.py. We additively ensure the
    newer columns/tables exist here (idempotent, cheap) so an already-provisioned
    database gains them on the next pipeline run without a manual migration —
    `create table if not exists` never alters a live table."""
    cur = conn.cursor()
    cur.execute("alter table news add column if not exists published_at timestamptz")
    # Crude-intelligence enrichment: English translation of foreign headlines,
    # the original language, a geographic region, and a source-credibility tier.
    cur.execute("alter table news add column if not exists title_en text")
    cur.execute("alter table news add column if not exists lang text")
    cur.execute("alter table news add column if not exists region text")
    cur.execute("alter table news add column if not exists source_tier real")
    cur.execute("create index if not exists ix_news_published_at "
                "on news (published_at desc)")
    # Latest-snapshot board of crude-oil market indicators (one row per metric).
    cur.execute(
        "create table if not exists crude_metrics ("
        "metric text primary key, label text, value double precision, unit text, "
        "asof timestamptz, prev_value double precision, change_abs double precision, "
        "change_pct double precision, period text, meta jsonb, source text, "
        "updated_at timestamptz default now())")
    # Public read for the browser's anon key (RLS + grant), same as other tables.
    cur.execute("alter table crude_metrics enable row level security")
    cur.execute('drop policy if exists "public_read_crude_metrics" on crude_metrics')
    cur.execute('create policy "public_read_crude_metrics" on crude_metrics '
                "for select to anon, authenticated using (true)")
    cur.execute("grant select on crude_metrics to anon, authenticated")
    conn.commit()


def upsert_news(conn, rows: list[dict]) -> int:
    if not rows:
        return 0
    def _tags(v):
        if not v:
            return None
        return Json(v) if isinstance(v, (list, dict)) else Json(json.loads(v))

    vals = [(
        r["id"], r["title"], r["url"], r.get("source"), r.get("published_date"),
        r.get("snippet"), _tags(r.get("commodities_tags")), r.get("image"),
        r.get("rubric"), _tags(r.get("tickers")), r.get("sentiment"),
        r.get("published_at"), r.get("title_en"), r.get("lang"), r.get("region"),
        r.get("source_tier"),
    ) for r in rows]
    cur = conn.cursor()
    execute_values(
        cur,
        "insert into news (id,title,url,source,published_date,snippet,commodities_tags,"
        "image,rubric,tickers,sentiment,published_at,title_en,lang,region,source_tier) "
        "values %s on conflict (url) do update set "
        "title=excluded.title, source=excluded.source, "
        "published_date=excluded.published_date, snippet=excluded.snippet, "
        "commodities_tags=excluded.commodities_tags, "
        "image=coalesce(excluded.image, news.image), rubric=excluded.rubric, "
        "tickers=coalesce(excluded.tickers, news.tickers), "
        "sentiment=coalesce(excluded.sentiment, news.sentiment), "
        "published_at=coalesce(excluded.published_at, news.published_at), "
        "title_en=coalesce(excluded.title_en, news.title_en), "
        "lang=coalesce(excluded.lang, news.lang), "
        "region=coalesce(excluded.region, news.region), "
        "source_tier=coalesce(excluded.source_tier, news.source_tier)",
        vals, page_size=500)
    conn.commit()
    return len(rows)


def prune_news(conn, days: int = 30) -> int:
    cur = conn.cursor()
    # Drop anything older than the window, plus undated rows: without a date they
    # can't sit on the timeline and otherwise linger at the tail of the feed.
    cur.execute(
        "delete from news where published_date < (current_date - %s::int) "
        "or published_date is null", (days,))
    conn.commit()
    return cur.rowcount


def upsert_crude_metrics(conn, rows: list[dict]) -> int:
    """Latest snapshot per crude-oil indicator (price, stocks, positioning …)."""
    if not rows:
        return 0
    vals = [(
        r["metric"], r.get("label"), r.get("value"), r.get("unit"), r.get("asof"),
        r.get("prev_value"), r.get("change_abs"), r.get("change_pct"),
        r.get("period"), Json(r["meta"]) if r.get("meta") is not None else None,
        r.get("source"),
    ) for r in rows]
    cur = conn.cursor()
    execute_values(
        cur,
        "insert into crude_metrics (metric,label,value,unit,asof,prev_value,"
        "change_abs,change_pct,period,meta,source) values %s "
        "on conflict (metric) do update set label=excluded.label, value=excluded.value, "
        "unit=excluded.unit, asof=excluded.asof, prev_value=excluded.prev_value, "
        "change_abs=excluded.change_abs, change_pct=excluded.change_pct, "
        "period=excluded.period, meta=excluded.meta, source=excluded.source, "
        "updated_at=now()",
        vals, page_size=200)
    conn.commit()
    return len(rows)


def upsert_prices(conn, rows: list[dict]) -> int:
    if not rows:
        return 0
    vals = [(r["commodity"], r["date"], r.get("price"), r.get("unit"), r.get("source"))
            for r in rows]
    cur = conn.cursor()
    execute_values(
        cur,
        "insert into price_history (commodity,date,price,unit,source) values %s "
        "on conflict (commodity,date,source) do update set price=excluded.price, "
        "unit=excluded.unit",
        vals, page_size=1000)
    conn.commit()
    return len(rows)


def upsert_quotes(conn, rows: list[dict]) -> int:
    if not rows:
        return 0
    vals = [(r["company_id"], r.get("ticker"), r.get("exchange"), r.get("currency"),
             r.get("price_native"), r.get("price_usd"), r.get("prev_close_usd"),
             r.get("change_pct")) for r in rows]
    cur = conn.cursor()
    execute_values(
        cur,
        "insert into company_quotes (company_id,ticker,exchange,currency,price_native,"
        "price_usd,prev_close_usd,change_pct) values %s "
        "on conflict (company_id) do update set ticker=excluded.ticker, "
        "exchange=excluded.exchange, currency=excluded.currency, "
        "price_native=excluded.price_native, price_usd=excluded.price_usd, "
        "prev_close_usd=excluded.prev_close_usd, change_pct=excluded.change_pct, "
        "asof=now()",
        vals, page_size=200)
    conn.commit()
    return len(rows)


def upsert_price_history(conn, rows: list[dict]) -> int:
    """Daily USD share-price history for the listed companies (chart series)."""
    if not rows:
        return 0
    vals = [(r["company_id"], r["date"], r.get("price_usd")) for r in rows]
    cur = conn.cursor()
    execute_values(
        cur,
        "insert into company_price_history (company_id,date,price_usd) values %s "
        "on conflict (company_id,date) do update set price_usd=excluded.price_usd",
        vals, page_size=1000)
    conn.commit()
    return len(rows)


# --- raw map/production tables (so Comtrade/EIA/USGS fetchers can target Supabase) ---
_FACILITY_COLS = ("id", "name", "type", "country_iso", "lat", "lon", "commodity",
                  "operator_company", "production_volume", "production_year",
                  "unit", "capacity", "status", "start_date", "photo_url",
                  "photo_source", "source")


def upsert_flows(conn, rows: list[dict]) -> int:
    if not rows:
        return 0
    vals = [(r["reporter_iso"], r["partner_iso"], r["hs_code"], r["year"],
             r.get("trade_value_usd"), r.get("quantity"), r.get("quantity_unit"),
             r.get("flow_source", "direct")) for r in rows]
    cur = conn.cursor()
    execute_values(
        cur,
        "insert into export_flows (reporter_iso,partner_iso,hs_code,year,"
        "trade_value_usd,quantity,quantity_unit,flow_source) values %s "
        "on conflict (reporter_iso,partner_iso,hs_code,year,flow_source) do update set "
        "trade_value_usd=excluded.trade_value_usd, quantity=excluded.quantity, "
        "quantity_unit=excluded.quantity_unit",
        vals, page_size=1000)
    conn.commit()
    return len(rows)


def upsert_production(conn, rows: list[dict]) -> int:
    if not rows:
        return 0
    vals = [(r["country_iso"], r["commodity"], r["year"], r.get("volume"),
             r.get("unit"), r.get("source")) for r in rows]
    cur = conn.cursor()
    execute_values(
        cur,
        "insert into production (country_iso,commodity,year,volume,unit,source) values %s "
        "on conflict (country_iso,commodity,year,source) do update set "
        "volume=excluded.volume, unit=excluded.unit",
        vals, page_size=1000)
    conn.commit()
    return len(rows)


def upsert_facilities(conn, rows: list[dict]) -> int:
    if not rows:
        return 0
    vals = [tuple(r.get(c) for c in _FACILITY_COLS) for r in rows]
    updates = ", ".join(f"{c}=excluded.{c}" for c in _FACILITY_COLS
                        if c not in ("source", "id"))
    cur = conn.cursor()
    execute_values(
        cur,
        f"insert into facility ({','.join(_FACILITY_COLS)}) values %s "
        f"on conflict (source, id) do update set {updates}",
        vals, page_size=1000)
    conn.commit()
    return len(rows)
