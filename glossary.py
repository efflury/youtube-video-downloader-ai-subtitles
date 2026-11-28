"""ICT terminology protection for subtitle translation.

Local machine translation systems frequently misinterpret 'bullish' as
'bullying'. Protect finance-specific spans with opaque markers, translate
surrounding prose, and restore chosen Turkish wording afterwards.

This is a terminology aid, not a contextual LLM. Users can edit
ict_glossary_tr.json to add/override entries; no network or API key needed.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from collections.abc import Callable
import json
import re

# Built-in defaults remain available if the optional JSON file is missing.
DEFAULT_TERMS_TR: dict[str, str] = {
    # Do not protect bare 'body': it also describes the human body in general videos.
    "candlestick bodies": "mumların body kısımları",
    "candle bodies": "mumların body kısımları",
    "candlestick body": "mumun body kısmı",
    "candle body": "mumun body kısmı",
    "body of the candle": "mumun body kısmı",
    "body of a candle": "bir mumun body kısmı",
    "body of this candle": "bu mumun body kısmı",
    "body of that candle": "o mumun body kısmı",
    "real body of the candle": "mumun body kısmı",
    "bullish candlesticks": "yükseliş mumları",
    "bearish candlesticks": "düşüş mumları",
    "bullish candlestick": "yükseliş mumu",
    "bearish candlestick": "düşüş mumu",
    "bullish candles": "yükseliş mumları",
    "bearish candles": "düşüş mumları",
    "bullish candle": "yükseliş mumu",
    "bearish candle": "düşüş mumu",
    # Some automatic captions misrecognize the technical adjective itself.
    # Restrict this correction to the candle phrase, not arbitrary 'bullying'.
    "bullying candle": "yükseliş mumu",
    "bullying candles": "yükseliş mumları",
    "bullish order block": "bullish order block",
    "bearish order block": "bearish order block",
    "bullish breaker": "bullish breaker",
    "bearish breaker": "bearish breaker",
    "bullish fair value gap": "bullish fair value gap (FVG)",
    "bearish fair value gap": "bearish fair value gap (FVG)",
    "fair value gap": "fair value gap (FVG)",
    "inversion fair value gap": "inversion fair value gap (IFVG)",
    "buy-side liquidity": "buy-side liquidity (BSL)",
    "sell-side liquidity": "sell-side liquidity (SSL)",
    "buyside liquidity": "buy-side liquidity (BSL)",
    "sellside liquidity": "sell-side liquidity (SSL)",
    "buy side liquidity": "buy-side liquidity (BSL)",
    "sell side liquidity": "sell-side liquidity (SSL)",
    "market structure shift": "market structure shift (MSS)",
    "change of character": "change of character (CHoCH)",
    "consequent encroachment": "consequent encroachment (CE)",
    "liquidity sweep": "likidite süpürmesi",
    "liquidity grab": "likidite alımı",
    "order block": "order block",
    "breaker block": "breaker block",
    "mitigation block": "mitigation block",
    "displacement": "displacement",
    "imbalance": "imbalance",
    "swing high": "swing high",
    "swing low": "swing low",
    "higher high": "daha yüksek tepe",
    "higher low": "daha yüksek dip",
    "lower high": "daha düşük tepe",
    "lower low": "daha düşük dip",
    "price action": "fiyat hareketi",
    "dealing range": "dealing range",
    "stop hunt": "stop avı",
    "premium zone": "premium bölgesi",
    "discount zone": "discount bölgesi",
    "bullish": "yükseliş yönlü",
    "bearish": "düşüş yönlü",
    "bull candle": "yükseliş mumu",
    "bear candle": "düşüş mumu",
    "FVG": "FVG",
    "MSS": "MSS",
    "CHoCH": "CHoCH",
    "BSL": "BSL",
    "SSL": "SSL",
    "ICT": "ICT",
}


@lru_cache(maxsize=1)
def terms_tr() -> dict[str, str]:
    """Read custom terms once per process; tolerate missing/invalid JSON."""
    terms = {key.casefold(): value for key, value in DEFAULT_TERMS_TR.items()}
    p = Path(__file__).with_name("ict_glossary_tr.json")
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                for key, value in data.items():
                    if isinstance(key, str) and isinstance(value, str) and key.strip() and value.strip():
                        terms[key.strip().casefold()] = value.strip()
        except (OSError, ValueError):
            pass
    return terms


@lru_cache(maxsize=1)
def _pattern() -> re.Pattern[str]:
    keys = sorted(terms_tr(), key=lambda s: (-len(s), s))
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, keys)) + r")(?!\w)", re.I)


def translate_tr_with_terms(source: str, translator: Callable[[str], str]) -> str:
    """Translate prose using an existing engine while protecting glossary terms.

    If the engine drops or alters markers, fall back to separately translating
    the non-term spans so technical terms are still not mistranslated.
    """
    pattern = _pattern()
    matches = list(pattern.finditer(source))
    if not matches:
        return translator(source)

    gloss = terms_tr()
    targets = [gloss[match.group().casefold()] for match in matches]
    sentinel = lambda i: f"ZXQICT{i:04d}QXZ"
    parts = []
    last = 0
    for i, match in enumerate(matches):
        parts.extend((source[last:match.start()], sentinel(i)))
        last = match.end()
    parts.append(source[last:])
    # An entirely technical cue needs no machine translation at all. This
    # also avoids corrupting standalone acronyms (FVG, MSS, BSL, etc.).
    if all(not part.strip() for part in parts[::2]):
        return "".join(targets[i // 2] if i % 2 else part
                       for i, part in enumerate(parts)).strip()
    protected = "".join(parts)
    translated = translator(protected)

    # Marker changes occur in some MT systems. Restore only when every token
    # survives exactly once, otherwise use guaranteed terminology fallback.
    token_matches = list(re.finditer(r"ZXQICT(\d{4})QXZ", translated, re.I))
    actual_ids = [int(m.group(1)) for m in token_matches]
    if sorted(actual_ids) == list(range(len(targets))):
        return re.sub(r"ZXQICT(\d{4})QXZ", lambda m: targets[int(m.group(1))],
                      translated, flags=re.I).strip()

    # Safe fallback: preserve every specialized term and translate only the
    # ordinary text spans. Quality is lower, but 'bullish' cannot become
    # 'zorbalık' when its matched English source is in our glossary.
    repaired = []
    for index, part in enumerate(parts):
        if index % 2:
            repaired.append(targets[index // 2])
        elif part:
            repaired.append(translator(part))
    return "".join(repaired).strip()
