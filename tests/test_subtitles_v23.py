"""Pure subtitle tests that do not require Qt, network, or translation models."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import subtitles
from subtitles import Cue, parse_captions, render_srt, visible_cue


def test_vtt_parser_decodes_markup_and_time():
    s = """WEBVTT

00:00:04.000 --> 00:00:05.250 align:start position:0%
<b>Fair value</b> gap &amp; liquidity

00:01:00.100 --> 00:01:04.000
<00:01:00.100>Market structure shift
"""
    cues = parse_captions(s)
    assert [(c.start, c.end, c.text) for c in cues] == [
        (4.0, 5.25, "Fair value gap & liquidity"),
        (60.1, 64.0, "Market structure shift"),
    ]


def test_srt_parser_and_unicode_roundtrip():
    src = [Cue(1.2, 2.3, "Likidite alındı"), Cue(10, 11, "FVG, MSS")]
    assert parse_captions(render_srt(src)) == src


def test_clip_adjusts_timestamps():
    cues = [Cue(535, 550, "Önce"), Cue(600, 610, "Sonra"), Cue(719, 724, "Son")]
    parsed = parse_captions(render_srt(cues, clip_start=540, clip_end=720))
    assert [(c.start, c.end) for c in parsed] == [(0, 10), (60, 70), (179, 180)]


def test_no_overlapping_cue_in_clip():
    assert render_srt([Cue(0, 10, "a")], clip_start=100, clip_end=140) == ""


def test_visible_cue():
    assert visible_cue([Cue(1, 3, "Merhaba"), Cue(3, 5, "Dünya")], 3.5) == "Dünya"
    assert visible_cue([], 3.5) == ""


def test_prefer_manual_english():
    track = subtitles._english_track({"subtitles": {"fr": [{}], "en-US": [{"ext":"vtt"}]},
                                     "automatic_captions": {"en": [{"ext":"vtt"}]}})
    assert track == ("en-US", False)


def test_fallback_auto_english():
    assert subtitles._english_track({"subtitles": {}, "automatic_captions": {"en": [{"ext":"vtt"}]}}) == ("en", True)


def test_no_english_source():
    assert subtitles._english_track({"subtitles": {"tr": [{"ext":"vtt"}]}}) is None


def test_original_english_doesnt_require_ai():
    original = [Cue(1,2,"No translation")]
    assert subtitles.translate_cues(original, "en", subtitles.ENGINES[0]) == original


def test_translate_preserves_timestamp(monkeypatch):
    class StubTranslator:
        def translate(self, text): return "tr-" + text
    monkeypatch.setattr(subtitles, "_local_translator", lambda lang: StubTranslator())
    result = subtitles.translate_cues([Cue(10, 12, "FVG")], "tr", subtitles.ENGINES[0])
    assert result == [Cue(10, 12, "FVG")]


def test_srt_saved_with_matching_video_name(tmp_path, monkeypatch):
    file = tmp_path / "ICT [abcdefghijk] [kesit 540-720].mp4"
    file.touch()
    monkeypatch.setattr(subtitles, "prepare_cues", lambda *args, **kwargs: [
        Cue(541, 546, "Türkçe altyazı"), Cue(610, 620, "MSS")])
    output = subtitles.save_sidecar(tmp_path, "abcdefghijk", "https://youtu.be/abcdefghijk",
                                    "tr", subtitles.ENGINES[0], clip_start=540, clip_end=720,
                                    clip_suffix=" [kesit 540-720]")
    assert output.name == "ICT [abcdefghijk] [kesit 540-720].tr.srt"
    assert "00:00:01,000 --> 00:00:06,000" in output.read_text(encoding="utf-8-sig")


def test_sidecar_raises_when_media_missing(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(subtitles, "prepare_cues", lambda *args, **kwargs: [Cue(1,2,"a")])
    with pytest.raises(RuntimeError, match="medya dosyası"):
        subtitles.save_sidecar(tmp_path, "abcdefghijk", "https://youtu.be/abcdefghijk", "tr", subtitles.ENGINES[0])


def test_download_only_metadata_and_captions_statically():
    text = Path(subtitles.__file__).read_text(encoding="utf-8")
    assert '"skip_download": True' in text
    assert '"writeautomaticsub": automatic' in text
    assert '"writesubtitles": not automatic' in text


def test_model_install_and_paid_api_are_explicit():
    text = Path(subtitles.__file__).read_text(encoding="utf-8")
    assert "argostranslate" in text and "OPENAI_API_KEY" in text


def test_preview_title_contains_ai_and_window_controls():
    text = (Path(subtitles.__file__).parent / "preview.py").read_text(encoding="utf-8")
    assert "AI altyazıyı hazırla (30 sn)" in text
    assert "İndirilmiş videoyu oynat" in text
    assert "_render_subtitle" in text
