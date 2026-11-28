"""Caption retrieval, AI translation and SRT authoring for permissioned video downloads.

No keys are bundled. Local Argos models are optional; OpenAI API is optional,
paid separately, and uses OPENAI_API_KEY from the user's environment.
"""
from __future__ import annotations

from dataclasses import dataclass
from html import unescape
from pathlib import Path
import json
import os
import re
import tempfile
import urllib.request
import urllib.error

from glossary import translate_tr_with_terms, terms_tr

LANGUAGES = {
    "Kapalı (altyazı yok)": "",
    "Türkçe": "tr",
    "Deutsch": "de",
    "Français": "fr",
    "Español": "es",
    "Italiano": "it",
    "Português": "pt",
    "English (orijinal)": "en",
}
ENGINES = ["Yerel AI (Argos)", "OpenAI API (ücretli)", "Yerel AI (Ollama • bağlamsal)"]


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def _timestamp(raw: str) -> float:
    raw = raw.strip().replace(",", ".")
    parts = raw.split(":")
    if len(parts) not in (2, 3):
        raise ValueError("Altyazı zaman damgası tanınamadı")
    try:
        vals = [float(p) for p in parts]
    except ValueError as exc:
        raise ValueError("Altyazı zaman damgası tanınamadı") from exc
    if len(vals) == 2:
        minute, second = vals
        return 60 * minute + second
    hour, minute, second = vals
    return 3600 * hour + 60 * minute + second


def parse_captions(raw: str) -> list[Cue]:
    """Parse WebVTT and SubRip (including YouTube auto-caption rollups)."""
    raw = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", raw)
    cues: list[Cue] = []
    for block in blocks:
        lines = [s.strip() for s in block.splitlines() if s.strip()]
        stamp = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if stamp is None:
            continue
        parts = lines[stamp].split("-->", 1)
        try:
            start = _timestamp(parts[0].strip())
            end = _timestamp(parts[1].strip().split()[0])
        except (ValueError, IndexError):
            continue
        if end <= start:
            continue
        fragments = []
        for line in lines[stamp + 1:]:
            # YouTube WebVTT sometimes uses inline timestamp tags: <00:01:03.000>
            line = re.sub(r"<[^>]+>", "", line)
            text = unescape(line).replace("\u200b", "").strip()
            if text and (not fragments or text != fragments[-1]):
                fragments.append(text)
        combined = " ".join(fragments)
        combined = re.sub(r"\s+", " ", combined).strip()
        if not combined:
            continue
        # Skip exact duplicate adjacent auto-caption rollups; preserve timing.
        if cues and cues[-1].text == combined and start <= cues[-1].end + 0.2:
            prev = cues[-1]
            cues[-1] = Cue(prev.start, max(prev.end, end), prev.text)
        else:
            cues.append(Cue(start, end, combined))
    return cues


def srt_timestamp(value: float) -> str:
    ms = max(0, round(float(value) * 1000))
    h, rest = divmod(ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, milli = divmod(rest, 1_000)
    return f"{h:02}:{m:02}:{s:02},{milli:03}"


def render_srt(cues: list[Cue], *, clip_start: float | None = None,
               clip_end: float | None = None) -> str:
    """Trim to a clip and shift cue time to start at zero in the saved media."""
    lines = []
    start = 0 if clip_start is None else float(clip_start)
    for cue in cues:
        a = max(start, cue.start)
        b = min(cue.end, float(clip_end)) if clip_end is not None else cue.end
        if b <= a:
            continue
        lines.append(f"{len(lines) + 1}\n{srt_timestamp(a-start)} --> {srt_timestamp(b-start)}\n{cue.text}\n")
    return "\n".join(lines) + ("\n" if lines else "")


def visible_cue(cues: list[Cue], position: float) -> str:
    # Reverse search favors the latest cue for overlapping auto-caption blocks.
    for cue in reversed(cues):
        if cue.start <= position < cue.end:
            return cue.text
    return ""


def subtitle_cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    folder = Path(base) / "YouTubeVideoDownloader" / "subtitles"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _english_track(info: dict) -> tuple[str, bool] | None:
    """Prefer creator captions, then English automatic captions."""
    for auto, section in ((False, info.get("subtitles") or {}),
                          (True, info.get("automatic_captions") or {})):
        codes = [k for k, value in section.items() if k.lower().startswith("en") and value]
        if codes:
            codes.sort(key=lambda code: (code not in ("en", "en-orig", "en-US"), len(code)))
            return codes[0], auto
    return None


def fetch_english(video_url: str, video_id: str, cache_dir: Path | None = None, *, browser: str = "Kapalı") -> list[Cue]:
    """Download *only captions*, not the video. Cache the resulting WebVTT."""
    import yt_dlp
    from core import browser_cookie_options

    if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id):
        raise ValueError("Video kimliği geçersiz")
    cache = cache_dir or subtitle_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    cache_file = cache / f"{video_id}.en.srt"
    if cache_file.exists():
        cues = parse_captions(cache_file.read_text(encoding="utf-8-sig"))
        if cues:
            return cues

    with tempfile.TemporaryDirectory(prefix="ytd_captions_") as scratch:
        common = {"quiet": True, "no_warnings": True, "noplaylist": True,
                  "socket_timeout": 25, "retries": 3, "skip_download": True,
                  **browser_cookie_options(browser)}
        with yt_dlp.YoutubeDL(common) as ydl:
            info = ydl.extract_info(video_url, download=False)
        track = _english_track(info or {})
        if not track:
            raise RuntimeError("Bu videoda İngilizce altyazı (manuel veya otomatik) bulunamadı.")
        lang, automatic = track
        options = {**common,
                   "writesubtitles": not automatic,
                   "writeautomaticsub": automatic,
                   "subtitleslangs": [lang],
                   "subtitlesformat": "vtt/srt/best",
                   "outtmpl": f"{video_id}.%(ext)s",
                   "paths": {"home": scratch},
                   "overwrites": True}
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([video_url])
        paths = [p for p in Path(scratch).iterdir() if p.is_file() and p.suffix.lower() in (".vtt", ".srt")]
        if not paths:
            raise RuntimeError("Altyazı kaynağı bulundu fakat indirme başarısız oldu.")
        path = sorted(paths, key=lambda p: (p.suffix.lower() != ".vtt", p.name))[0]
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        cues = parse_captions(raw)
        if not cues:
            raise RuntimeError("İndirilen altyazı okunamadı veya boş.")
        cache_file.write_text(render_srt(cues), encoding="utf-8")
        return cues


def _local_translator(target: str):
    try:
        from argostranslate import package, translate
    except ImportError as exc:
        raise RuntimeError(
            "Yerel çeviri için Argos Translate kurulu değil. CMD'de: "
            r".\.venv\Scripts\python.exe -m pip install argostranslate"
        ) from exc

    def find():
        languages = {lang.code: lang for lang in translate.get_installed_languages()}
        if "en" in languages and target in languages:
            try:
                return languages["en"].get_translation(languages[target])
            except Exception:
                return None
        return None

    translator = find()
    if translator is None:
        package.update_package_index()
        matches = [p for p in package.get_available_packages()
                   if p.from_code == "en" and p.to_code == target]
        if not matches:
            raise RuntimeError(f"Yerel İngilizce → {target} çeviri modeli bulunamadı.")
        model_path = matches[0].download()
        package.install_from_path(model_path)
        translator = find()
    if translator is None:
        raise RuntimeError("Yerel çeviri modeli kurulamadı.")
    return translator


# The contextual translator uses only the user's local Ollama API; no cloud key,
# no online text submission, and no additional Python package are required.
OLLAMA_DEFAULT_MODEL = "qwen3:14b"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"


def _ollama_model() -> str:
    model = os.environ.get("YTD_OLLAMA_MODEL", OLLAMA_DEFAULT_MODEL).strip()
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,72}(?::[a-zA-Z0-9_.-]{1,24})?", model):
        raise RuntimeError("Ollama model adı geçersiz. Örnek: qwen3:14b")
    return model


def _ollama_request(payload: dict) -> dict:
    """POST exclusively to loopback. Bypass system proxies for privacy."""
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=240) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:350]
        if exc.code == 404:
            raise RuntimeError(
                f"Ollama modeli bulunamadı: {_ollama_model()}. CMD'de 'ollama pull {_ollama_model()}' çalıştır."
            ) from exc
        raise RuntimeError(f"Yerel Ollama hata verdi (HTTP {exc.code}): {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            "Yerel yapay zekâya bağlanılamadı. Ollama kurulu ve açık mı? "
            f"Önce CMD'de 'ollama pull {_ollama_model()}' komutunu çalıştır."
        ) from exc
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError("Ollama geçerli bir JSON yanıtı göndermedi.") from exc


def _contextual_prompt(target: str) -> str:
    names = {"tr": "Turkish", "de": "German", "fr": "French",
             "es": "Spanish", "it": "Italian", "pt": "Portuguese"}
    language = names.get(target, target)
    return (
        f"You are an expert subtitling translator. Translate spoken English into natural {language}. "
        "Infer the actual subject (everyday conversation, humor, gaming, engineering, finance, "
        "science, interviews, entertainment, etc.) from the surrounding transcript; do not assume "
        "the content is about trading. Translate idioms by meaning, not word by word. "
        "Only use finance/ICT jargon if the actual context is finance; otherwise use ordinary language. "
        + ("In financial market chart commentary, a candlestick's body is called 'body' in Turkish "
           "trading jargon: translate 'candle body' or 'body of the candle' as 'mumun body kısmı', "
           "not 'mumun vücudu' or 'mumun gövdesi'. Preserve jargon such as body, wick, FVG, "
           "order block when they refer to trading. In non-financial contexts translate body "
           "normally (vücut, gövde, etc.) according to meaning. " if target == "tr" else "")
        + "Preserve names, figures, intent, uncertainty and speaker tone. Do not invent missing details, "
        "censor content, summarize, or add explanations. Avoid excessively verbose subtitles. "
        "Each input element is one subtitle cue and MUST produce exactly one output string in the same order. "
        "Neighboring subtitles are provided solely for context and MUST NOT be included in the output. "
        "Return only a JSON object with a 'translations' array of strings."
    )


def _checked_translations(payload: object, count: int) -> list[str]:
    try:
        values = payload["translations"]
    except (TypeError, KeyError) as exc:
        raise RuntimeError("AI yanıtında 'translations' listesi yok.") from exc
    if (not isinstance(values, list) or len(values) != count
            or any(not isinstance(value, str) or not value.strip() for value in values)):
        raise RuntimeError("AI, altyazı sayısını koruyamadı. Başka bir modelle tekrar dene.")
    return [value.strip() for value in values]


def _ollama_translations_from_response(response: dict, expected: int) -> list[str]:
    """Validate one-to-one caption mapping before attaching original timestamps."""
    try:
        content = response["message"]["content"]
        return _checked_translations(json.loads(content), expected)
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Yerel AI, beklenen JSON altyazı biçiminde yanıt vermedi.") from exc


def _ollama_translate_one(texts: list[str], index: int, target: str, model: str) -> str:
    """Last-resort single cue retry. Never map one answer onto multiple cues."""
    before = texts[max(0, index - 3):index]
    after = texts[index + 1:index + 4]
    lang = {"tr": "Turkish", "de": "German", "fr": "French", "es": "Spanish",
            "it": "Italian", "pt": "Portuguese"}.get(target, target)
    payload = {
        "model": model, "stream": False, "think": False,
        "format": {
            "type": "object", "properties": {"translation": {"type": "string"}},
            "required": ["translation"], "additionalProperties": False,
        },
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 600},
        "messages": [
            {"role": "system", "content": (
                f"Translate exactly ONE English subtitle into natural {lang}. "
                "Use surrounding transcript only to understand meaning; do not translate context. "
                + ("For trading candlesticks, preserve English 'body': 'candle body' means "
                   "'mumun body kısmı', never 'mumun vücudu'. Outside financial chart analysis, "
                   "translate 'body' naturally by context. " if target == "tr" else "")
                + "Keep names, numbers and speaker intent. Reply ONLY as a JSON object "
                "with a nonempty string field called 'translation'."
            )},
            {"role": "user", "content": json.dumps({
                "previous_context": before, "text_to_translate": texts[index],
                "following_context": after,
            }, ensure_ascii=False)},
        ],
    }
    response = _ollama_request(payload)
    try:
        text = json.loads(response["message"]["content"])["translation"]
        if isinstance(text, str) and text.strip():
            return text.strip()
    except (KeyError, TypeError, ValueError):
        pass
    raise RuntimeError(
        f"Yerel AI {index + 1}. altyazıyı çeviremedi. "
        "Tek satır yeniden denendi; sonuç geçersiz. "
        "Başka bir model veya Argos çevirisini deneyebilirsin."
    )


def _ollama_translate(texts: list[str], target: str) -> list[str]:
    """Context-aware translation with bounded adaptive split/retry on cue mismatch.

    A model can merge two subtitle sentences despite a JSON schema; never
    silently discard text or infer timestamps. Only use the exact number of
    validated outputs. On malformed/mismatched JSON split the window in half;
    if needed retry each subtitle individually while retaining its neighbors.
    """
    model = _ollama_model()

    def window(begin: int, end: int) -> list[str]:
        current = texts[begin:end]
        context_before = texts[max(0, begin - 4):begin]
        context_after = texts[end:end + 4]
        count = len(current)
        schema = {
            "type": "object",
            "properties": {"translations": {
                "type": "array", "items": {"type": "string"},
                "minItems": count, "maxItems": count,
            }},
            "required": ["translations"], "additionalProperties": False,
        }
        request = {
            "model": model, "stream": False, "think": False, "format": schema,
            "options": {"temperature": 0.1, "num_ctx": 8192,
                        "num_predict": min(4096, max(1024, count * 180))},
            "messages": [
                {"role": "system", "content": _contextual_prompt(target)},
                {"role": "user", "content": json.dumps({
                    "previous_context": context_before,
                    "subtitles_to_translate": current,
                    "following_context": context_after,
                }, ensure_ascii=False)},
            ],
        }
        response = _ollama_request(request)
        try:
            return _ollama_translations_from_response(response, count)
        except RuntimeError:
            # Only repair malformed/mismatched answers. Real connection and
            # timeout exceptions from _ollama_request are never swallowed.
            if count == 1:
                return [_ollama_translate_one(texts, begin, target, model)]
            middle = begin + count // 2
            return window(begin, middle) + window(middle, end)

    outputs: list[str] = []
    for begin in range(0, len(texts), 16):
        outputs.extend(window(begin, min(len(texts), begin + 16)))
    if len(outputs) != len(texts):
        # An invariant guard even if the batching implementation changes.
        raise RuntimeError("Altyazı sayısı korunamadı; çeviri kaydedilmedi.")
    return outputs


def _finance_context(texts: list[str]) -> bool:
    """Prevent finance-only Argos glossary from altering general conversations."""
    combined = " ".join(texts).lower()
    signals = (
        r"\bbullish\s+(?:candle|candlestick|order block|trend)\b",
        r"\b(?:candle|candlestick)\s+bod(?:y|ies)\b",
        r"\bbod(?:y|ies)\s+of\s+(?:the|a|this|that)?\s*(?:bullish\s+|bearish\s+)?(?:candle|candlestick)\b",
        r"\bbearish\s+(?:candle|candlestick|order block|trend)\b",
        r"\b(?:fvg|sibi|bisi|mss|liquidity sweep|fair value gap|order block|"
        r"market structure|stop hunt|price action|buy.side liquidity|sell.side liquidity)\b",
    )
    return any(re.search(signal, combined) for signal in signals)


def _openai_translate(texts: list[str], target: str) -> list[str]:
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError(
            "OpenAI API anahtarı bulunamadı. API ayrı ücretlendirilir; "
            "OPENAI_API_KEY ortam değişkenini ayarla veya Yerel AI seç."
        )
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError(
            r"OpenAI seçeneği için: .\.venv\Scripts\python.exe -m pip install openai"
        ) from exc
    client = OpenAI(timeout=90, max_retries=2)
    result: list[str] = []
    names = {"tr": "Turkish", "de": "German", "fr": "French", "es": "Spanish",
             "it": "Italian", "pt": "Portuguese"}
    for begin in range(0, len(texts), 20):
        chunk = texts[begin:begin + 20]
        response = client.chat.completions.create(
            model="gpt-4.1-mini", temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": (
                    f"Translate each English subtitle into {names.get(target, target)}. "
                    "Return JSON with one key 'translations', containing a list of "
                    "exactly the same length and order as the input. "
                    "Do not add notes or timestamps. Interpret idioms and casual speech by meaning. "
                    "Infer the subject from the provided subtitles; adapt terminology to the actual "
                    "topic. Do not assume finance or ICT. In finance, bullish candle means yükseliş "
                    "mumu, never zorbalık; a trading candle body is 'mumun body kısmı', "
                    "never 'mumun vücudu'; outside finance bullish can mean optimistic "
                    "and body should be translated normally by context. "
                    "Preserve speaker intent, names and numbers, and never invent details. "
                    "Use concise, natural phrasing appropriate for subtitles.")},
                {"role": "user", "content": json.dumps({"subtitles": chunk}, ensure_ascii=False)},
            ],
        )
        try:
            values = json.loads(response.choices[0].message.content or "{}")['translations']
            if not isinstance(values, list) or len(values) != len(chunk) or any(not isinstance(s, str) for s in values):
                raise ValueError("Farklı sayıda altyazı")
        except (KeyError, ValueError, TypeError) as exc:
            raise RuntimeError("AI çeviri yanıtının biçimi beklenenden farklı.") from exc
        result.extend(values)
    return result


def _polish_candle_body_translation(source: str, translated: str,
                                    nearby_english: str = "") -> str:
    """Correct 'mumun vücudu' only for English captions about candle bodies.

    Never globally replace 'vücut': in interviews, biology, athletics and
    everyday English 'body' should be translated normally. Neighboring cues
    are only consulted to recover short ASR segments such as 'the body'.
    """
    if not re.search(r"\bbod(?:y|ies)\b", source, re.I):
        return translated
    source_window = f"{nearby_english} {source}"
    finance_candle = bool(re.search(
        r"\b(candles?|candlesticks?|wicks?|bullish|bearish|fvg|order blocks?)\b",
        source_window, re.I))
    if not finance_candle:
        return translated
    # Case endings must remain grammatical: mumun vücuduna -> mumun body kısmına.
    # Match whole Turkish words only, never replace every occurrence of 'vücut'.
    suffix_map = {
        "vücudu": "body kısmı", "vücudunu": "body kısmını",
        "vücuduna": "body kısmına", "vücudunun": "body kısmının",
        "vücudunda": "body kısmında", "vücuduyla": "body kısmıyla",
        "gövdesi": "body kısmı", "gövdesini": "body kısmını",
        "gövdesine": "body kısmına", "gövdesinin": "body kısmının",
        "gövdesinde": "body kısmında", "gövdesiyle": "body kısmıyla",
        "vücut kısmı": "body kısmı", "vücut kısmını": "body kısmını",
        "vücut kısmına": "body kısmına", "vücut kısmının": "body kısmının",
        "vücut kısmında": "body kısmında",
        "gövde kısmı": "body kısmı", "gövde kısmını": "body kısmını",
        "gövde kısmına": "body kısmına",
        "bedeni": "body kısmı", "bedenini": "body kısmını",
        "bedenine": "body kısmına",
    }
    forms = sorted(suffix_map, key=lambda x: (-len(x), x))
    pattern = re.compile(
        r"\b(?P<owner>mumun|mumunun|mumların|mumlarının)\s+"
        r"(?P<word>" + "|".join(map(re.escape, forms)) + r")\b", re.I)
    return pattern.sub(
        lambda m: m.group("owner") + " " + suffix_map[m.group("word").lower()],
        translated,
    )


def translate_cues(cues: list[Cue], target: str, engine: str) -> list[Cue]:
    if not target or target == "en":
        return cues[:]
    texts = [cue.text for cue in cues]
    if engine == ENGINES[1]:
        outputs = _openai_translate(texts, target)
    elif engine == ENGINES[2]:
        outputs = _ollama_translate(texts, target)
    elif engine == ENGINES[0]:
        translator = _local_translator(target)
        if target == "tr" and _finance_context(texts):
            outputs = [translate_tr_with_terms(text, translator.translate) for text in texts]
        else:
            outputs = [translator.translate(text) for text in texts]
    else:
        raise ValueError("Desteklenmeyen çeviri motoru")
    if target == "tr":
        # The glossary protects clear English terms during Argos translation;
        # for context-aware LLMs also repair narrowly scoped false friends.
        outputs = [
            _polish_candle_body_translation(
                cue.text, translated,
                " ".join(texts[max(0, i-2):i] + texts[i+1:i+3]),
            )
            for i, (cue, translated) in enumerate(zip(cues, outputs))
        ]
    return [Cue(cue.start, cue.end, text.strip() or cue.text)
            for cue, text in zip(cues, outputs)]


def prepare_cues(video_url: str, video_id: str, target: str, engine: str,
                 *, start: float | None = None, end: float | None = None,
                 cache_dir: Path | None = None, browser: str = "Kapalı") -> list[Cue]:
    if not target:
        return []
    cache = cache_dir or subtitle_cache_dir()
    # Translation cache revision: do not reuse old incorrect 'bullish' captions.
    if engine == ENGINES[2]:
        # Distinguish cached translations by model. Never reuse an Argos subtitle.
        model_id = re.sub(r"[^a-zA-Z0-9_-]", "-", _ollama_model())
        cache_tag = f"ollama-{model_id}.context-v3-terms"
    elif engine == ENGINES[1]:
        cache_tag = "openai.general-v3-terms"
    elif engine == ENGINES[0]:
        cache_tag = "argos.ict-v2-terms" if target == "tr" else "argos"
    else:
        raise ValueError("Desteklenmeyen çeviri motoru")
    translated = cache / f"{video_id}.{target}.{cache_tag}.srt"
    if translated.exists():
        cached = parse_captions(translated.read_text(encoding="utf-8-sig"))
        if cached:
            return [cue for cue in cached if (end is None or cue.start < end)
                    and (start is None or cue.end > start)]
    cues = fetch_english(video_url, video_id, cache, browser=browser)
    if start is not None or end is not None:
        cues = [cue for cue in cues if (end is None or cue.start < end)
                and (start is None or cue.end > start)]
    if not cues:
        raise RuntimeError("Seçilen aralıkta altyazı bulunamadı.")
    translated_cues = translate_cues(cues, target, engine)
    if start is None and end is None:
        translated.write_text(render_srt(translated_cues), encoding="utf-8-sig")
    return translated_cues


def find_download(folder: Path, video_id: str, clip_suffix: str = "") -> Path | None:
    """Match the saved video by ID (and section label if present)."""
    suffixes = {".mp4", ".mkv", ".webm", ".mov", ".mp3", ".m4a"}
    candidates = [p for p in folder.iterdir()
                  if p.is_file() and p.suffix.lower() in suffixes
                  and f"[{video_id}]" in p.stem and clip_suffix in p.stem]
    return max(candidates, key=lambda p: p.stat().st_mtime) if candidates else None


def save_sidecar(folder: Path, video_id: str, source: str,
                 target: str, engine: str, *, clip_start: float | None = None,
                 clip_end: float | None = None, clip_suffix: str = "", browser: str = "Kapalı") -> Path:
    cues = prepare_cues(source, video_id, target, engine, browser=browser)
    media = find_download(folder, video_id, clip_suffix)
    if media is None:
        raise RuntimeError("Altyazıya bağlanacak medya dosyası kayıt klasöründe bulunamadı.")
    output = media.with_name(f"{media.stem}.{target}.srt")
    output.write_text(render_srt(cues, clip_start=clip_start, clip_end=clip_end), encoding="utf-8-sig")
    return output
