"""Deterministic ICT glossary tests; do not require installed Argos or internet."""
from pathlib import Path
import sys
import re

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import glossary
import subtitles
from subtitles import Cue


def test_bullish_candle_cannot_turn_into_bullying():
    def bogus_translator(text):
        return text.replace("bullish candle", "zorbalık mumu")
    actual = glossary.translate_tr_with_terms("This bullish candle is important.", bogus_translator)
    assert "yükseliş mumu" in actual
    assert "zorbalık" not in actual
    assert "ZXQICT" not in actual


def test_order_of_longest_terms():
    result = glossary.translate_tr_with_terms(
        "A bullish candle after a bearish candle next to a fair value gap.",
        lambda s: s,
    )
    assert result == "A yükseliş mumu after a düşüş mumu next to a fair value gap (FVG)."


def test_case_insensitive_term_match():
    actual = glossary.translate_tr_with_terms("BULLISH CANDLE; Bearish candle", lambda s: s)
    assert actual == "yükseliş mumu; düşüş mumu"


def test_no_replacement_in_other_words():
    assert glossary.translate_tr_with_terms("unbullishness", lambda s: "normal") == "normal"


def test_missing_marker_fallback():
    # A machine translation system could remove the marker entirely. Terms
    # must still be retained, even if non-term pieces are translated separately.
    output = glossary.translate_tr_with_terms(
        "Watch this bullish candle now.", lambda s: re.sub(r"ZXQICT\d{4}QXZ", "", s)
    )
    assert "yükseliş mumu" in output
    assert "zorbalık" not in output


def test_argos_integration_without_install(monkeypatch):
    class FakeArgos:
        def translate(self, text):
            return text.replace("The", "Bu").replace("bullish", "zorbalık")
    monkeypatch.setattr(subtitles, "_local_translator", lambda target: FakeArgos())
    translated = subtitles.translate_cues(
        [Cue(10, 15, "The bullish candle"), Cue(20, 24, "bearish displacement")],
        "tr", subtitles.ENGINES[0]
    )
    assert translated == [
        Cue(10, 15, "Bu yükseliş mumu"),
        Cue(20, 24, "düşüş yönlü displacement"),
    ]


def test_other_languages_unchanged(monkeypatch):
    class FakeArgos:
        def translate(self, text): return "translated:" + text
    monkeypatch.setattr(subtitles, "_local_translator", lambda target: FakeArgos())
    translated = subtitles.translate_cues([Cue(0, 1, "bullish candle")], "fr", subtitles.ENGINES[0])
    assert translated == [Cue(0, 1, "translated:bullish candle")]


def test_revision_excludes_old_srt_cache(tmp_path, monkeypatch):
    old = tmp_path / "abcdefghijk.tr.argos.srt"
    old.write_text(subtitles.render_srt([Cue(1, 3, "zorbalık")]), encoding="utf-8-sig")
    monkeypatch.setattr(subtitles, "fetch_english", lambda *args, **kwargs: [Cue(1, 3, "bullish candle")])
    monkeypatch.setattr(subtitles, "translate_cues", lambda cues, target, engine: [Cue(1, 3, "yükseliş mumu")])
    result = subtitles.prepare_cues("https://youtu.be/abcdefghijk", "abcdefghijk", "tr", subtitles.ENGINES[0], cache_dir=tmp_path)
    assert result[0].text == "yükseliş mumu"
    new = tmp_path / "abcdefghijk.tr.argos.ict-v2-terms.srt"
    assert new.exists()


def test_custom_glossary_file_is_optional():
    assert glossary.terms_tr()["bullish candle"] == "yükseliş mumu"
    assert glossary.terms_tr()["fair value gap"] == "fair value gap (FVG)"


def test_plural_and_caption_asr_false_friend():
    text = "These bullish candles matter. The bullying candle forms later."
    actual = glossary.translate_tr_with_terms(text, lambda s: s)
    assert "yükseliş mumları" in actual
    assert "yükseliş mumu" in actual
    assert "zorbalık" not in actual
