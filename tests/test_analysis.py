import json

import pytest

from suno_ext import analysis as an
from suno_ext import generate as g


class FakeClient:
    def __init__(self, replies):
        self.replies, self.calls = replies, []

    def call_tool(self, name, args=None):
        self.calls.append((name, args))
        rep = self.replies[name]
        return rep(args) if callable(rep) else rep.pop(0)


@pytest.fixture
def patch(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(an.time, "sleep", lambda s: None)

    def _p(replies):
        fc = FakeClient(replies)
        monkeypatch.setattr(g, "shared_client", lambda: fc)
        return fc
    return _p


ANALYSIS = {"status": "complete", "bpm": 128.0, "key": "F# minor", "time_signature": "4/4",
            "beats": [{"t": 0.47, "bar_position": 1}, {"t": 0.94, "bar_position": 2}],
            "sections": [{"label": "A", "start_s": 0.0, "duration_s": 15.0}, {"label": "B", "duration_s": 30.0}],
            "terms": ["female vocal", "synthwave"], "labels": {"mood": ["nocturnal"]}}


def test_analyze_polls_until_done(patch):
    fc = patch({"audio-analysis": [{"status": "processing"}, ANALYSIS]})
    out = an.SunoAnalyze().run("x,y", 2, 60)
    bpm, key, meter, sections, tags, beats, _ = out["result"]
    assert (bpm, key, meter) == (128.0, "F# minor", "4/4")
    assert sections.splitlines() == ["0:00.00  A  (15.0 s)", "0:15.00  B  (30.0 s)"]
    assert "synthwave" in tags and "mood: nocturnal" in tags
    assert len(json.loads(beats)) == 2 and fc.calls[0] == ("audio-analysis", {"id": "y"})


def test_analyze_unavailable_gives_empty_outputs(patch):
    patch({"audio-analysis": [{"status": "unavailable"}]})
    out = an.SunoAnalyze().run("x", 1, 60)
    assert out["result"][:6] == (0.0, "", "", "", "", "[]")
    assert "couldn't analyse" in out["ui"]["text"][0]


def test_lyric_timing_unavailable_does_not_stop_the_workflow(patch, tmp_path):
    patch({"audio-lyrics-alignment": [{"status": "processing"}, {"status": "unavailable", "words": []}]})
    out = an.SunoLyricTiming().run("abc", 1, True, 60)
    assert out["result"] == ("", "", "[]") and "no word timings" in out["ui"]["text"][0]
    assert not (tmp_path / "output").exists()


WORDS = [{"word": "[Verse]\n", "start_s": 0.0, "end_s": 0.1},
         {"word": "Hello ", "start_s": 1.0, "end_s": 1.4}, {"word": "night\n", "start_s": 1.5, "end_s": 2.0},
         {"word": "goodbye ", "start_s": 3.25, "end_s": 3.8}, {"word": "day", "start_s": 3.9, "end_s": 4.6,
                                                                "success": False}]


def test_lyric_lines_srt_lrc():
    lines = an.lyric_lines(WORDS)
    assert lines == [(1.0, 2.0, "Hello night"), (3.25, 4.6, "goodbye day")]
    srt = an.to_srt(lines)
    assert "1\n00:00:01,000 --> 00:00:02,000\nHello night" in srt
    assert an.to_lrc(lines, "T").splitlines() == ["[ti:T]", "[00:01.00]Hello night", "[00:03.25]goodbye day"]


def test_lyric_timing_saves_files(patch, tmp_path):
    patch({"audio-lyrics-alignment": [{"status": "complete", "words": WORDS}]})
    srt, lrc, words = an.SunoLyricTiming().run("abcdef12-0000", 1, True, 60)["result"]
    assert (tmp_path / "output" / "suno" / "abcdef12.srt").read_text(encoding="utf-8") == srt
    assert "[00:03.25]goodbye day" in lrc and len(json.loads(words)) == 5


def test_listen_waits_and_extracts_json(patch):
    fc = patch({"audio-listen": lambda a: {"id": "L1", "status": "processing"},
                "audio-listen-wait": [{"status": "processing"},
                                      {"status": "complete", "answer": 'Dreamy.\n```json\n{"bpm": 92}\n```'}]})
    answer, js = an.SunoListen().run("c1", 1, "What tempo?", 60)["result"]
    assert answer.startswith("Dreamy") and json.loads(js) == {"bpm": 92}
    assert fc.calls[0] == ("audio-listen", {"id": "c1", "question": "What tempo?"})


def test_lyric_lines_join_sub_word_tokens():
    from suno_ext.analysis import lyric_lines
    words = [{"word": "Every ", "start_s": 1, "end_s": 1.2}, {"word": "block ", "start_s": 1.2, "end_s": 1.4},
             {"word": "pi", "start_s": 1.4, "end_s": 1.5}, {"word": "cks ", "start_s": 1.5, "end_s": 1.6},
             {"word": "turn", "start_s": 1.6, "end_s": 1.7}, {"word": " , ", "start_s": 1.7, "end_s": 1.7},
             {"word": "we\n", "start_s": 1.7, "end_s": 1.9}, {"word": "Next ", "start_s": 2, "end_s": 2.1}]
    assert [t for _, _, t in lyric_lines(words)] == ["Every block picks turn, we", "Next"]
    whole = [{"word": "Hello", "start_s": 0, "end_s": 1}, {"word": "world", "start_s": 1, "end_s": 2}]
    assert lyric_lines(whole)[0][2] == "Hello world"


def test_analysis_labels_are_readable():
    from suno_ext.analysis import summarize_analysis
    s = summarize_analysis({"labels": [{"label": "vocal:singing", "probability": 0.991665},
                                       {"label": "genre:electronic", "probability": 0.875449}]})
    assert s["tags"] == "singing 99%, electronic 88%"
