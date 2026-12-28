"""Free, keyless headline translation to English.

Two providers, tried in order, both free and without an account:
  1. MyMemory  — https://api.mymemory.translated.net (generous anonymous tier)
  2. Google gtx — translate.googleapis.com/translate_a (unofficial, no key)

We only translate short headlines, and the caller caches results in the DB
(title_en), so volume stays low. Any failure returns None and the caller keeps
the original title — translation is best-effort, never a hard dependency.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (compatible; energy-map/1.0)"}
_LANG = {"zh-Hans": "zh", "zh-CN": "zh", "es-419": "es"}


def _norm(src: str) -> str:
    return _LANG.get(src, (src or "auto").split("-")[0]) or "auto"


def _get(url: str, timeout: int = 12) -> str | None:
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "ignore")
    except Exception:
        return None


def _mymemory(text: str, src: str) -> str | None:
    q = urllib.parse.quote(text[:450])
    raw = _get(f"https://api.mymemory.translated.net/get?q={q}&langpair={src}|en")
    if not raw:
        return None
    try:
        data = json.loads(raw)
        out = (data.get("responseData") or {}).get("translatedText")
        if out and data.get("responseStatus") in (200, "200"):
            return out.strip()
    except Exception:
        pass
    return None


def _gtx(text: str, src: str) -> str | None:
    q = urllib.parse.quote(text[:450])
    raw = _get("https://translate.googleapis.com/translate_a/single?client=gtx"
               f"&sl={src}&tl=en&dt=t&q={q}")
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
    except Exception:
        return None


def to_english(text: str, src_lang: str) -> str | None:
    """Translate `text` from `src_lang` to English. None on failure."""
    text = (text or "").strip()
    if not text:
        return None
    src = _norm(src_lang)
    if src in ("en", "auto"):
        return None
    out = _mymemory(text, src) or _gtx(text, src)
    time.sleep(0.4)                        # gentle pacing for the free tiers
    if not out:
        return None
    # Guard against echoed input / obvious non-translations.
    if out.lower() == text.lower():
        return None
    return out
