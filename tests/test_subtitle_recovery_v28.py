"""v2.8: allow a generative model to merge cues, but never lose timestamps."""
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import subtitles
from subtitles import Cue


def _resp(d):
    return {"message": {"content": json.dumps(d, ensure_ascii=False)}}


def test_split_multiple_levels_and_keep_cue_timestamps(monkeypatch):
    calls = []
    def fake(payload):
        items = json.loads(payload['messages'][1]['content'])['subtitles_to_translate']
        calls.append(list(items))
        if len(items) > 2:
            return _resp({'translations': ['model merged cues']})
        return _resp({'translations': [f'Çeviri {x}' for x in items]})
    monkeypatch.setattr(subtitles, '_ollama_request', fake)
    src = [Cue(i+2, i+2.8, f'line-{i}') for i in range(8)]
    out = subtitles.translate_cues(src, 'tr', subtitles.ENGINES[2])
    assert len(out) == 8
    assert [(c.start,c.end) for c in out] == [(c.start,c.end) for c in src]
    assert [c.text for c in out] == [f'Çeviri line-{i}' for i in range(8)]
    assert len(calls) == 7  # 1x8, 2x4, 4x2


def test_missing_json_splits_and_recovers(monkeypatch):
    def fake(payload):
        items = json.loads(payload['messages'][1]['content'])['subtitles_to_translate']
        if len(items) > 1:
            return {'message': {'content': 'not valid json'}}
        return _resp({'translations': ['TR ' + items[0]]})
    monkeypatch.setattr(subtitles, '_ollama_request', fake)
    assert subtitles._ollama_translate(['X', 'Y'], 'tr') == ['TR X', 'TR Y']


def test_one_cue_fallback_keeps_context(monkeypatch):
    sent = []
    def fake(payload):
        sent.append(payload)
        if 'text_to_translate' in payload['messages'][1]['content']:
            return _resp({'translation': 'Doğal Türkçe'})
        return _resp({'translations': []})
    monkeypatch.setattr(subtitles, '_ollama_request', fake)
    assert subtitles._ollama_translate(['The engine is running lean.'], 'tr') == ['Doğal Türkçe']
    assert sent[-1]['think'] is False
    assert json.loads(sent[-1]['messages'][1]['content'])['text_to_translate'] == 'The engine is running lean.'


def test_connection_failures_are_not_masked_or_retried(monkeypatch):
    counter = {'n': 0}
    def fake(payload):
        counter['n'] += 1
        raise RuntimeError('Ollama bağlantısı kesildi')
    monkeypatch.setattr(subtitles, '_ollama_request', fake)
    with pytest.raises(RuntimeError, match='bağlantısı kesildi'):
        subtitles._ollama_translate(['a', 'b'], 'tr')
    assert counter['n'] == 1


def test_empty_single_fallback_does_not_silently_fall_back_to_english(monkeypatch):
    monkeypatch.setattr(subtitles, '_ollama_request', lambda _: _resp({'translation':''}))
    with pytest.raises(RuntimeError):
        subtitles._ollama_translate(['English sentence'], 'tr')
