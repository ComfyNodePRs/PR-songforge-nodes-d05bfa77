"""Build the example workflows from the nodes' own INPUT_TYPES (run: python tools/make_examples.py)."""
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from suno_ext.nodes import NODE_CLASS_MAPPINGS as M  # noqa: E402


class WF:
    def __init__(self):
        self.nodes, self.links = [], []

    def node(self, ntype, pos, values=None, size=(360, 260)):
        cls = M[ntype]
        spec = cls.INPUT_TYPES()
        values = values or {}
        inputs, wv = [], []
        for group in ("required", "optional"):
            for name, (typ, *rest) in spec.get(group, {}).items():
                opts = rest[0] if rest else {}
                t = "COMBO" if isinstance(typ, list) else typ
                entry = {"localized_name": name, "name": name, "type": t, "link": None}
                if not opts.get("forceInput"):
                    entry["widget"] = {"name": name}
                    default = values.get(name, opts.get("default", typ[0] if isinstance(typ, list) else ""))
                    wv.append(default)
                    if opts.get("control_after_generate"):
                        wv.append(values.get(name + "__control", opts["control_after_generate"]))
                inputs.append(entry)
        outputs = [{"localized_name": n, "name": n, "type": t, "links": None}
                   for n, t in zip(cls.RETURN_NAMES, cls.RETURN_TYPES)]
        nid = len(self.nodes) + 1
        self.nodes.append({"id": nid, "type": ntype, "pos": list(pos), "size": list(size), "flags": {},
                           "order": nid - 1, "mode": 0, "inputs": inputs, "outputs": outputs,
                           "properties": {"Node name for S&R": ntype}, "widgets_values": wv})
        return nid

    def link(self, src, out_name, dst, in_name):
        s, d = self.nodes[src - 1], self.nodes[dst - 1]
        oi = next(i for i, o in enumerate(s["outputs"]) if o["name"] == out_name)
        ii = next(i for i, x in enumerate(d["inputs"]) if x["name"] == in_name)
        lid = len(self.links) + 1
        typ = s["outputs"][oi]["type"]
        self.links.append([lid, src, oi, dst, ii, typ])
        s["outputs"][oi]["links"] = (s["outputs"][oi]["links"] or []) + [lid]
        d["inputs"][ii]["link"] = lid

    def dump(self, path):
        data = {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, path.name)), "revision": 0,
                "last_node_id": len(self.nodes), "last_link_id": len(self.links),
                "nodes": self.nodes, "links": self.links, "groups": [], "config": {},
                "extra": {"ds": {"scale": 1, "offset": [0, 0]}}, "version": 0.4}
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def simple():
    w = WF()
    gen = w.node("SunoGenerateSimple", (0, 0), {
        "description": "An upbeat synthwave song about driving through a neon city at night"}, (380, 320))
    a = w.node("SunoLoadAudio", (440, 0), {"song": 1}, (340, 220))
    b = w.node("SunoLoadAudio", (440, 280), {"song": 2}, (340, 220))
    w.link(gen, "clip_ids", a, "clip_id")
    w.link(gen, "clip_ids", b, "clip_id")
    w.dump(ROOT / "examples" / "01-simple-song.json")


def custom():
    w = WF()
    rec = w.node("SunoGenreRecipe", (0, 0), {"recipe": "Hypnotic trance - Subharmonic Orbit"}, (340, 140))
    gen = w.node("SunoGenerateCustom", (400, 0), {}, (400, 560))
    chk = w.node("SunoPromptCheck", (400, 620), {}, (400, 200))
    a = w.node("SunoLoadAudio", (860, 0), {"song": 1}, (340, 220))
    b = w.node("SunoLoadAudio", (860, 280), {"song": 2}, (340, 220))
    for out, inp in (("lyrics", "lyrics"), ("style", "style"), ("title", "title"), ("exclude", "exclude")):
        w.link(rec, out, gen, inp)
    for out in ("lyrics", "style", "exclude"):
        w.link(rec, out, chk, out)
    w.link(gen, "clip_ids", a, "clip_id")
    w.link(gen, "clip_ids", b, "clip_id")
    w.dump(ROOT / "examples" / "02-custom-song-from-recipe.json")


def builders():
    w = WF()
    s1 = w.node("SunoLyricsSection", (0, 0), {"section": "Intro", "delivery": "Spoken Word",
                                              "text": "The room remembers.\nThe floor replies."}, (340, 260))
    s2 = w.node("SunoLyricsSection", (0, 300), {"section": "Build", "text": ""}, (340, 260))
    s3 = w.node("SunoLyricsSection", (0, 600), {"section": "Drop", "qualifier": "kick and sub", "text": ""}, (340, 260))
    s4 = w.node("SunoLyricsSection", (0, 900), {"section": "Outro", "text": ""}, (340, 260))
    st = w.node("SunoStyleBuilder", (400, 0), {
        "genre": "warehouse techno", "bpm": 142, "mood": "cold and mechanical",
        "groove": "short four-on-the-floor kick, swung closed hats, metallic rim shots",
        "bass": "centered sub rumble with a controlled tail", "lead": "two-note filtered stab",
        "vocals": "short dry spoken line", "arrangement": "drum-led DJ intro and outro, stripped break before the kick returns",
    }, (400, 480))
    gen = w.node("SunoGenerateCustom", (860, 0), {"title": "Concrete Signal",
                                                  "exclude": "festival supersaw leads, trap hi-hat rolls"}, (400, 560))
    chk = w.node("SunoPromptCheck", (860, 620), {}, (400, 200))
    a = w.node("SunoLoadAudio", (1320, 0), {"song": 1}, (340, 220))
    w.link(s1, "lyrics", s2, "lyrics_in")
    w.link(s2, "lyrics", s3, "lyrics_in")
    w.link(s3, "lyrics", s4, "lyrics_in")
    w.link(s4, "lyrics", gen, "lyrics")
    w.link(st, "style", gen, "style")
    w.link(s4, "lyrics", chk, "lyrics")
    w.link(st, "style", chk, "style")
    w.link(gen, "clip_ids", a, "clip_id")
    w.dump(ROOT / "examples" / "03-custom-song-builders.json")


if __name__ == "__main__":
    simple()
    custom()
    builders()
    print("ok")
