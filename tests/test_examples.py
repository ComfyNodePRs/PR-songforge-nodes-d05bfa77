"""Every example workflow lines up with the nodes' current INPUT_TYPES, as ComfyUI's frontend reads it."""

import json
from pathlib import Path

import pytest

from suno_ext.nodes import NODE_CLASS_MAPPINGS as M

FOLDER = Path(__file__).parent.parent / "example_workflows"
EXAMPLES = sorted(FOLDER.glob("*.json"))


def test_examples_found():
    assert len(EXAMPLES) >= 17
    assert all(p.name.startswith(("suno-", "mozart-")) for p in EXAMPLES), "name examples suno-* or mozart-*"
    # ComfyUI's template browser shows <name>.jpg as the thumbnail.
    assert all(p.with_suffix(".jpg").exists() for p in EXAMPLES), "run tools/make_thumbnails (see docs/examples.md)"


def widget_specs(cls):
    out = []
    for group in ("required", "optional"):
        for name, (typ, *rest) in cls.INPUT_TYPES().get(group, {}).items():
            opts = rest[0] if rest else {}
            if opts.get("forceInput"):
                continue
            out.append((name, typ, opts))
            if opts.get("control_after_generate"):
                out.append((name + "__control", ["fixed", "increment", "decrement", "randomize"], {}))
    return out


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_example_matches_nodes(path):
    wf = json.loads(path.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in wf["nodes"]}
    for n in wf["nodes"]:
        assert n["type"] in M, f"{path.name}: unknown node {n['type']}"
        specs = widget_specs(M[n["type"]])
        values = n["widgets_values"]
        assert len(values) == len(specs), f"{path.name} node {n['id']} {n['type']}"
        for (name, typ, opts), v in zip(specs, values):
            if isinstance(typ, list):
                assert v in typ, f"{n['type']}.{name}={v!r}"
            elif typ == "INT":
                assert isinstance(v, int) and opts.get("min", v) <= v <= opts.get("max", v), f"{n['type']}.{name}"
            elif typ == "FLOAT":
                assert isinstance(v, (int, float)) and opts.get("min", v) <= v <= opts.get("max", v)
            elif typ == "BOOLEAN":
                assert isinstance(v, bool)
            elif typ == "STRING":
                assert isinstance(v, str)
    for lid, src, si, dst, di, typ in wf["links"]:
        out_t = M[nodes[src]["type"]].RETURN_TYPES[si]
        in_name = nodes[dst]["inputs"][di]["name"]
        spec = {**M[nodes[dst]["type"]].INPUT_TYPES().get("required", {}),
                **M[nodes[dst]["type"]].INPUT_TYPES().get("optional", {})}
        assert typ == out_t == spec[in_name][0], f"{path.name} link {lid}"
