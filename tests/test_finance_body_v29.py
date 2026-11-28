
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import subtitles
import glossary
from subtitles import Cue

def test_candle_body_glossary_argos():
    assert 'body kısmı' in glossary.translate_tr_with_terms('the candle body is large', lambda s: s)
    assert glossary.translate_tr_with_terms('the human body', lambda s: s) == 'the human body'

def test_trading_bad_body_repaired_v29():
    assert subtitles._polish_candle_body_translation('Look at the candle body', 'Mumun vücudu büyük') == 'Mumun body kısmı büyük'
    assert subtitles._polish_candle_body_translation('Look at the candle body', 'Mumun vücuduna bak') == 'Mumun body kısmına bak'
    assert subtitles._polish_candle_body_translation('Look at the candlestick body', 'Mumun gövdesini izle') == 'Mumun body kısmını izle'

def test_vucut_in_general_video_not_changed():
    assert subtitles._polish_candle_body_translation('The human body is complex', 'İnsan vücudu karmaşıktır.') == 'İnsan vücudu karmaşıktır.'
    assert subtitles._polish_candle_body_translation('I hurt my body', 'Vücudumu incittim.') == 'Vücudumu incittim.'

def test_neighbor_candle_context_allows_repair():
    got = subtitles._polish_candle_body_translation('Notice the body.', 'Mumun vücudu.', 'Look at this candle.')
    assert got == 'Mumun body kısmı.'

def test_no_body_in_english_no_repair():
    assert subtitles._polish_candle_body_translation('See that candle', 'Mumun vücudu') == 'Mumun vücudu'

def test_ollama_prompt_conditions_finance():
    p = subtitles._contextual_prompt('tr')
    assert 'mumun body kısmı' in p and 'non-financial' in p
    assert 'mumun body kısmı' not in subtitles._contextual_prompt('de')

def test_ollama_output_repaired(monkeypatch):
    def fake(payload):
        inp=json.loads(payload['messages'][1]['content'])
        return {'message':{'content':json.dumps({'translations':['Mumun vücudu']*len(inp['subtitles_to_translate'])})}}
    monkeypatch.setattr(subtitles,'_ollama_request',fake)
    out=subtitles.translate_cues([Cue(1,2,'The candle body')],'tr',subtitles.ENGINES[2])
    assert out[0].text=='Mumun body kısmı'

def test_cache_bump(monkeypatch, tmp_path):
    monkeypatch.setattr(subtitles,'fetch_english',lambda *a,**kw:[Cue(0,2,'The candle body')])
    monkeypatch.setattr(subtitles,'_ollama_translate',lambda *a,**kw:['Mumun body kısmı'])
    subtitles.prepare_cues('https://youtu.be/abcdefghijk','abcdefghijk','tr',subtitles.ENGINES[2],cache_dir=tmp_path)
    assert (tmp_path/'abcdefghijk.tr.ollama-qwen3-14b.context-v3-terms.srt').exists()
