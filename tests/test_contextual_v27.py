"""Contextual subtitles, no model, GPU, network or Qt required."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import subtitles
from subtitles import Cue


def test_engine_preserves_previous_selection_indices():
    assert subtitles.ENGINES[0] == 'Yerel AI (Argos)'
    assert subtitles.ENGINES[1] == 'OpenAI API (ücretli)'
    assert 'Ollama' in subtitles.ENGINES[2]


def test_contextual_batch_uses_neighbors_and_original_order(monkeypatch):
    payloads = []
    def fake(payload):
        payloads.append(payload)
        inp = json.loads(payload['messages'][1]['content'])
        return {'message': {'content': json.dumps({
            'translations': ['Türkçe:' + s for s in inp['subtitles_to_translate']]
        }, ensure_ascii=False)}}
    monkeypatch.setattr(subtitles, '_ollama_request', fake)
    cues = [Cue(i * 1.5, i * 1.5 + 1, f'line {i}') for i in range(34)]
    result = subtitles.translate_cues(cues, 'tr', subtitles.ENGINES[2])
    assert len(payloads) == 3
    assert payloads[0]['model'] == 'qwen3:14b'
    assert payloads[0]['stream'] is False
    assert payloads[0]['think'] is False
    assert json.loads(payloads[0]['messages'][1]['content'])['following_context'] == ['line 16', 'line 17', 'line 18', 'line 19']
    assert json.loads(payloads[1]['messages'][1]['content'])['previous_context'] == ['line 12', 'line 13', 'line 14', 'line 15']
    assert [(c.start,c.end,c.text) for c in result] == [(c.start,c.end,'Türkçe:'+c.text) for c in cues]


def test_ollama_repairs_wrong_number_by_splitting(monkeypatch):
    calls = []
    def fake(payload):
        inp = json.loads(payload['messages'][1]['content'])
        values = inp['subtitles_to_translate']
        calls.append(values)
        # A two-line subtitle chunk produces a single-line answer (merged).
        if len(values) == 2:
            values = ['merged']
        else:
            values = ['TR:' + t for t in values]
        return {'message': {'content': json.dumps({'translations': values})}}
    monkeypatch.setattr(subtitles, '_ollama_request', fake)
    assert subtitles._ollama_translate(['a', 'b'], 'tr') == ['TR:a', 'TR:b']
    assert calls == [['a', 'b'], ['a'], ['b']]


def test_ollama_rejects_empty_translation_even_on_single_retry(monkeypatch):
    monkeypatch.setattr(subtitles, '_ollama_request', lambda payload: {
        'message': {'content': json.dumps({'translations': ['']})}
    })
    with pytest.raises(RuntimeError, match='1. altyazıyı çeviremedi'):
        subtitles._ollama_translate(['a'], 'tr')


def test_ollama_missing_connection_reports_actionable_error(monkeypatch):
    import urllib.error
    class Broken:
        def open(self,*args,**kwargs):
            raise urllib.error.URLError('connection refused')
    monkeypatch.setattr(subtitles.urllib.request, 'build_opener', lambda *args: Broken())
    with pytest.raises(RuntimeError, match='Ollama kurulu ve açık mı'):
        subtitles._ollama_request({'model': 'qwen3:14b'})


def test_local_url_always_loopback():
    assert subtitles.OLLAMA_URL == 'http://127.0.0.1:11434/api/chat'
    assert 'api.openai.com' not in subtitles._contextual_prompt('tr')


def test_ict_glossary_not_for_general_english(monkeypatch):
    class Fake:
        def translate(self,s): return 'GENEL:' + s
    monkeypatch.setattr(subtitles, '_local_translator', lambda target: Fake())
    res=subtitles.translate_cues([Cue(0,1,'He is bullish about our future')], 'tr', subtitles.ENGINES[0])
    assert res[0].text == 'GENEL:He is bullish about our future'
    res2=subtitles.translate_cues([Cue(0,1,'That bullish candle is huge')], 'tr', subtitles.ENGINES[0])
    assert 'yükseliş mumu' in res2[0].text


def test_cache_by_engine_model_without_reusing_argos(tmp_path,monkeypatch):
    monkeypatch.setattr(subtitles,'fetch_english',lambda *a,**kw:[Cue(1,3,'He is pulling your leg')])
    monkeypatch.setattr(subtitles,'_ollama_translate',lambda *a,**kw:['Seninle dalga geçiyor'])
    monkeypatch.setenv('YTD_OLLAMA_MODEL','qwen3:14b')
    a=subtitles.prepare_cues('https://youtu.be/abcdefghijk','abcdefghijk','tr',subtitles.ENGINES[2],cache_dir=tmp_path)
    assert a[0].text=='Seninle dalga geçiyor'
    assert (tmp_path/'abcdefghijk.tr.ollama-qwen3-14b.context-v3-terms.srt').exists()
    monkeypatch.setenv('YTD_OLLAMA_MODEL','qwen3:8b')
    monkeypatch.setattr(subtitles,'_ollama_translate',lambda *a,**kw:['Seni işletiyor'])
    b=subtitles.prepare_cues('https://youtu.be/abcdefghijk','abcdefghijk','tr',subtitles.ENGINES[2],cache_dir=tmp_path)
    assert b[0].text=='Seni işletiyor'
    assert (tmp_path/'abcdefghijk.tr.ollama-qwen3-8b.context-v3-terms.srt').exists()


def test_invalid_model_env_is_rejected(monkeypatch):
    monkeypatch.setenv('YTD_OLLAMA_MODEL','http://evil.example.com')
    with pytest.raises(RuntimeError,match='model adı geçersiz'):
        subtitles._ollama_model()
