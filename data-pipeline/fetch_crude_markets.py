"""CRUDE-OIL market indicators → `crude_metrics` (one latest row per metric).

Free / keyless except EIA (key already in .env). Each indicator is fetched
independently and best-effort: a source that fails is skipped, never fatal.

  Prices / risk   Yahoo Finance chart API (keyless): WTI CL=F, Brent BZ=F, OVX
  Fundamentals    EIA v2 weekly petroleum: US crude stocks, SPR, production,
                  Cushing, imports, exports; STEO world supply/demand balance
  Positioning     CFTC Commitments of Traders (Socrata, keyless): WTI managed-
                  money net length

    python fetch_crude_markets.py
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
import store as db

UA = {"User-Agent": "Mozilla/5.0 (compatible; energy-map-crude/1.0)"}
NOW = datetime.now(timezone.utc).isoformat()


def _get_json(url: str, timeout: int = 40):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def _pct(cur, prev):
    if cur is None or prev in (None, 0):
        return None
    return round(100.0 * (cur - prev) / abs(prev), 2)


# --------------------------------------------------------------------------- #
#  Yahoo Finance — prices + volatility                                        #
# --------------------------------------------------------------------------- #
def _yahoo(symbol: str, rng: str = "3mo"):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?interval=1d&range={rng}")
    for _ in range(3):
        try:
            data = _get_json(url)
            res = (data.get("chart") or {}).get("result") or []
            if res:
                return res[0]
        except Exception as e:  # noqa: BLE001
            print(f"    yahoo {symbol} retry ({e})", file=sys.stderr)
    return None


def _yahoo_metric(metric, label, symbol, unit):
    r = _yahoo(symbol)
    if not r:
        return None
    ts = (r.get("timestamp") or [])
    closes = (((r.get("indicators") or {}).get("quote") or [{}])[0].get("close") or [])
    pts = [[datetime.utcfromtimestamp(t).strftime("%Y-%m-%d"), c]
           for t, c in zip(ts, closes) if c is not None]
    if len(pts) < 2:
        return None
    value, prev = pts[-1][1], pts[-2][1]
    return {"metric": metric, "label": label, "value": round(value, 2),
            "prev_value": round(prev, 2), "change_abs": round(value - prev, 2),
            "change_pct": _pct(value, prev), "unit": unit, "asof": NOW,
            "period": pts[-1][0], "source": "Yahoo Finance",
            "meta": {"series": pts[-60:]}}


# --------------------------------------------------------------------------- #
#  EIA v2 — weekly petroleum fundamentals                                     #
# --------------------------------------------------------------------------- #
def _eia_series(sid: str, key: str):
    # EIA 403s a browser-style User-Agent on urllib; use requests (plain UA), as
    # the rest of the pipeline's EIA fetchers do. Pass the key via params and
    # never log the URL/exception string — a raise_for_status() message embeds
    # the full URL incl. api_key, so we log only the error type + HTTP status.
    import requests
    try:
        resp = requests.get(f"{config.EIA_BASE}/seriesid/{sid}",
                            params={"api_key": key}, timeout=40)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        status = getattr(getattr(e, "response", None), "status_code", "?")
        print(f"    EIA {sid} failed ({type(e).__name__} {status})", file=sys.stderr)
        return None
    rows = ((data.get("response") or {}).get("data") or [])
    clean = []
    for d in rows:
        try:
            clean.append((d.get("period"), float(d.get("value"))))
        except (TypeError, ValueError):
            continue
    clean.sort(key=lambda x: x[0])
    return clean or None


def _eia_metric(metric, label, sid, unit, key, prefer_month=None):
    s = _eia_series(sid, key)
    if not s or len(s) < 2:
        return None
    idx = len(s) - 1
    if prefer_month:
        # STEO carries forecast months to end-2027; anchor on the current month
        # so the headline value reflects now, not the forecast horizon.
        for i, (p, _) in enumerate(s):
            if (p or "").startswith(prefer_month):
                idx = i
                break
    value, prev = s[idx][1], s[idx - 1][1]
    return {"metric": metric, "label": label, "value": round(value, 1),
            "prev_value": round(prev, 1), "change_abs": round(value - prev, 1),
            "change_pct": _pct(value, prev), "unit": unit, "asof": NOW,
            "period": s[idx][0], "source": "EIA",
            "meta": {"series": [[p, round(v, 1)] for p, v in s[max(0, idx - 59):idx + 1]]}}


# --------------------------------------------------------------------------- #
#  CFTC Commitments of Traders — WTI managed-money positioning                #
# --------------------------------------------------------------------------- #
def _cftc_net():
    base = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
    where = ("market_and_exchange_names like '%CRUDE OIL, LIGHT SWEET-WTI%'")
    url = (base + "?$where=" + urllib.parse.quote(where) +
           "&$order=" + urllib.parse.quote("report_date_as_yyyy_mm_dd DESC") +
           "&$limit=2")
    try:
        rows = _get_json(url)
    except Exception as e:  # noqa: BLE001
        print(f"    CFTC failed ({e})", file=sys.stderr)
        return None
    if not rows:
        return None

    def net(r):
        try:
            return (int(float(r["m_money_positions_long_all"])) -
                    int(float(r["m_money_positions_short_all"])))
        except (KeyError, TypeError, ValueError):
            return None
    value = net(rows[0])
    prev = net(rows[1]) if len(rows) > 1 else None
    if value is None:
        return None
    return {"metric": "cot_mm_net", "label": "Managed-money net (WTI)",
            "value": value, "prev_value": prev,
            "change_abs": (value - prev) if prev is not None else None,
            "change_pct": _pct(value, prev), "unit": "contracts",
            "asof": NOW, "period": rows[0].get("report_date_as_yyyy_mm_dd", "")[:10],
            "source": "CFTC COT"}


def run() -> dict:
    metrics = []

    # Prices + volatility (keyless)
    for m, lbl, sym, unit in [
        ("wti", "WTI crude", "CL=F", "$/bbl"),
        ("brent", "Brent crude", "BZ=F", "$/bbl"),
        ("ovx", "Crude volatility (OVX)", "^OVX", "index"),
    ]:
        r = _yahoo_metric(m, lbl, sym, unit)
        if r:
            metrics.append(r)
    wti = next((x for x in metrics if x["metric"] == "wti"), None)
    brent = next((x for x in metrics if x["metric"] == "brent"), None)
    if wti and brent:
        spread = round(brent["value"] - wti["value"], 2)
        metrics.append({"metric": "brent_wti_spread", "label": "Brent–WTI spread",
                        "value": spread, "unit": "$/bbl", "asof": NOW,
                        "source": "Yahoo Finance"})

    # EIA weekly fundamentals
    key = config.optional_key("EIA_KEY")
    if key:
        for m, lbl, sid, unit in [
            ("us_crude_stocks", "US crude stocks (ex-SPR)", "PET.WCESTUS1.W", "kbbl"),
            ("spr", "Strategic Petroleum Reserve", "PET.WCSSTUS1.W", "kbbl"),
            ("us_production", "US crude production", "PET.WCRFPUS2.W", "kbbl/d"),
            ("cushing", "Cushing, OK stocks", "PET.W_EPC0_SAX_YCUOK_MBBL.W", "kbbl"),
            ("us_crude_imports", "US crude imports", "PET.WCRIMUS2.W", "kbbl/d"),
            ("us_crude_exports", "US crude exports", "PET.WCREXUS2.W", "kbbl/d"),
            ("refinery_util", "US refinery utilization", "PET.WPULEUS3.W", "%"),
            ("gasoline_stocks", "US gasoline stocks", "PET.WGTSTUS1.W", "kbbl"),
            ("distillate_stocks", "US distillate stocks", "PET.WDISTUS1.W", "kbbl"),
        ]:
            r = _eia_metric(m, lbl, sid, unit, key)
            if r:
                metrics.append(r)
        # STEO world supply / demand balance (monthly, incl. forecast). Anchor on
        # the current month so the balance reflects now, not the forecast horizon.
        this_month = datetime.now(timezone.utc).strftime("%Y-%m")
        sup = _eia_metric("world_supply", "World oil supply", "STEO.PAPR_WORLD.M",
                          "Mbbl/d", key, prefer_month=this_month)
        dem = _eia_metric("world_demand", "World oil demand", "STEO.PATC_WORLD.M",
                          "Mbbl/d", key, prefer_month=this_month)
        for r in (sup, dem):
            if r:
                metrics.append(r)
        if sup and dem:
            bal = round(sup["value"] - dem["value"], 2)
            metrics.append({"metric": "balance", "label": "Supply − demand balance",
                            "value": bal, "unit": "Mbbl/d", "asof": NOW,
                            "period": sup.get("period"), "source": "EIA STEO"})
    else:
        print("  (no EIA_KEY — skipping fundamentals)", file=sys.stderr)

    # CFTC positioning
    cot = _cftc_net()
    if cot:
        metrics.append(cot)

    conn = db.get_connection()
    db.init_db(conn)
    n = db.upsert_crude_metrics(conn, metrics)
    conn.close()
    return {"metrics": n, "names": [m["metric"] for m in metrics]}


def main() -> None:
    rep = run()
    print(f"\nCrude markets: {rep['metrics']} indicators → {', '.join(rep['names'])}")


if __name__ == "__main__":
    main()
