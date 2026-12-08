import pytest

from suno_ext import custom as c
from suno_ext import generate as g


class FakeClient:
    def __init__(self):
        self.calls = []

    def call_tool(self, name, args):
        self.calls.append((name, args))
        return {"clip_ids": ["a1", "b2"], "status": "submitted"}


@pytest.fixture
def fc(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(g, "shared_client", lambda: client)
    return client


def test_recipes_load_and_are_complete():
    recipes = c.load_recipes()
    assert len(recipes) == 19
    for r in recipes:
        assert r["style"] and r["exclude"] and r["title"]
        assert len(r["style"]) <= c.MAX_STYLE
    assert c.SunoGenreRecipe().run("Acid techno - Resonance Current")[3] == "Resonance Current"


def test_custom_sends_custom_fields(fc):
    out = c.SunoGenerateCustom().run("[Verse 1]\nhi", "acid techno at 145 BPM", "T", False, 2,
                                     exclude="supersaw chord stacks", vocal_gender="female",
                                     weirdness=0.4, style_influence=-1, variety=2)
    name, args = fc.calls[0]
    assert name == "audio-create"
    assert args["lyrics"] == "[Verse 1]\nhi" and args["style"].startswith("acid")
    assert args["negative_style"] == "supersaw chord stacks"
    assert args["vocal_gender"] == "female"
    assert args["controls"] == {"weirdness": 0.4, "variety": 2}
    assert "description" not in args and args["idempotency_key"].startswith("comfyui-suno-")
    assert out["result"][1] == "a1"


def test_custom_defaults_send_no_advanced_fields(fc):
    c.SunoGenerateCustom().run("[Chorus]\nla", "dream pop", "", False, 1)
    args = fc.calls[0][1]
    assert not {"negative_style", "vocal_gender", "controls", "title"} & set(args)


def test_custom_validation(fc):
    with pytest.raises(g.SunoError, match="lyrics"):
        c.SunoGenerateCustom().run("", "x", "", False, 1)
    with pytest.raises(g.SunoError, match="style"):
        c.SunoGenerateCustom().run("", "", "", True, 1)
    with pytest.raises(g.SunoError, match="Exclude"):
        c.SunoGenerateCustom().run("la", "", "", False, 1, exclude="trap")
    assert not fc.calls


def test_lyrics_sections_chain():
    a = c.SunoLyricsSection().run("Intro", "", "Spoken Word", "Follow the pulse.")[0]
    b = c.SunoLyricsSection().run("Drop", "kick and sub", "(none)", "", lyrics_in=a)[0]
    assert b == "[Intro]\n[Spoken Word]\nFollow the pulse.\n[Drop - kick and sub]"


def test_style_builder_order():
    s = c.build_style(genre="warehouse techno", bpm=142, key="", meter="4/4", mood="cold and mechanical",
                      groove="short kick, swung hats", bass="", lead="", vocals="dry spoken line",
                      arrangement="", mix="")
    assert s == ("Warehouse techno at 142 BPM, 4/4. Cold and mechanical. Short kick, swung hats. "
                 "Dry spoken line.")


def test_prompt_check():
    notes = c.check_prompt("[Drop - huge, wide, distorted, festival style lead]\nhey (hold on)\nla [x]",
                           "trap drums", "a, b, c, d, trap drums")
    text = "\n".join(notes)
    assert "may get sung" in text and "parentheses" in text and "own line" in text
    assert "5 terms" in text and "both in Style and in Exclude" in text
    assert c.check_prompt("[Verse]\nla", "dream pop", "trap hats") == []


def test_style_builder_presets_and_language():
    from suno_ext import custom as c
    fields = {k: "" for k in ("genre", "key", "meter", "mood", "groove", "bass", "lead", "vocals",
                              "arrangement", "mix")}
    out = c.SunoStyleBuilder().run(bpm=138, **{**fields, "genre": "acid techno"},
                                   groove_preset="four-on-the-floor kick", language="Danish")
    style = out["result"][0]
    assert style.startswith("Acid techno at 138 BPM.")
    assert "Four-on-the-floor kick." in style and "Modern Danish lyrics, clear Danish diction." in style


def test_exclude_helper():
    from suno_ext import custom as c
    ex, style, tip = c.SunoExcludeHelper().run("The track turns into trap", "polka", "Warehouse techno at 142 BPM.")["result"]
    assert ex == "polka, trap snare patterns, triplet hi-hat rolls"
    assert style == "Warehouse techno at 142 BPM. Straight four-on-the-floor, offbeat open hat."
    assert c.SunoExcludeHelper().run("A cue gets sung")["result"][2].startswith("Simplify")
