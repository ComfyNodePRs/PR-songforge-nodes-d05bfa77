"""Custom mode (own lyrics + style) and prompt helper nodes.

The helper vocabulary and the genre recipes come from the project's
"SUNO Lyrics, Styles & Exclude" reference guide.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .generate import (CATEGORY, CUSTOM_MODEL_INPUT, DRY_RUN, DURATION_GUIDANCE, DURATION_STRICT, MAX_MODE,
                       RUN_NUMBER_FIXED, VOICE_INPUT, SunoError, add_duration_options, add_identity, create_songs)

HELPER_CATEGORY = f"{CATEGORY}/prompt helpers"

MAX_LYRICS = 5000
MAX_STYLE = 1000
MAX_EXCLUDE = 1000

# Lyrics cues from the guide. Core = documented, Try = common practice,
# Experimental = audition it.
SECTION_CUES = [
    # core song form
    "Intro", "Verse", "Verse 1", "Verse 2", "Verse 3", "Pre-Chorus", "Chorus", "Bridge", "Outro",
    # try
    "Hook", "Refrain", "Post-Chorus", "Final Chorus", "Break", "Interlude", "Instrumental",
    "Instrumental Break", "Ending", "Fade Out", "Build", "Build-Up", "Drop", "Drop 2", "Breakdown",
    "Guitar Solo", "Sax Solo", "Crescendo", "Silence", "Big Finish",
    # experimental
    "Cold Open", "Reprise", "Coda", "Hard Stop", "Drum Break", "Percussion Break", "Bass Break",
    "Synth Solo", "Piano Solo", "Fiddle Solo", "Kick Re-Entry", "Acid Break", "Filter Sweep",
    "DJ Intro", "DJ Outro", "Drums Only", "Wind Ambience", "Crowd Noise", "Tape Stop",
]
CORE_CUES = {"Intro", "Verse", "Verse 1", "Verse 2", "Verse 3", "Pre-Chorus", "Chorus", "Bridge", "Outro"}

VOCAL_CUES = [
    "female vocals", "Male Lead", "Female Lead", "Duet", "Spoken Word", "Spoken", "Whispered", "Belted",
    "Harmony", "Harmonized", "Ad-lib", "Rap Verse", "Chant", "Gang Vocals", "Call and Response",
    "Backing Vocals", "Choir", "Humming", "A Cappella", "Clean Vocals", "Harsh Vocals", "Vocal Chops",
]

NONE = "(none)"


def load_recipes() -> list[dict[str, str]]:
    path = Path(__file__).parent / "data" / "recipes.json"
    return json.loads(path.read_text(encoding="utf-8"))


def recipe_label(r: dict[str, str]) -> str:
    return f"{r['genre']} - {r['title']}"


def _sentence(text: str) -> str:
    text = " ".join((text or "").split()).strip().rstrip(",;")
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?" else text + "."


def build_style(genre: str = "", bpm: int = 0, key: str = "", meter: str = "", mood: str = "",
                groove: str = "", bass: str = "", lead: str = "", vocals: str = "",
                arrangement: str = "", mix: str = "") -> str:
    """Join style parts in the guide's order: subgenre and energy, groove, bass and
    lead sounds, vocal character, arrangement, mix character."""
    head = " ".join(genre.split())
    if bpm:
        head += f" at {bpm} BPM"
    if key.strip():
        head += f" in {key.strip()}"
    if meter.strip():
        head += f", {meter.strip()}"
    parts = [_sentence(head.strip()), _sentence(mood), _sentence(groove), _sentence(bass),
             _sentence(lead), _sentence(vocals), _sentence(arrangement), _sentence(mix)]
    return " ".join(p for p in parts if p)


def build_section(section: str, qualifier: str, delivery: str, text: str) -> str:
    lines = []
    if section and section != NONE:
        q = " ".join((qualifier or "").split())
        lines.append(f"[{section} - {q}]" if q else f"[{section}]")
    if delivery and delivery != NONE:
        lines.append(f"[{delivery}]")
    body = "\n".join(ln.rstrip() for ln in (text or "").strip("\n").splitlines())
    if body.strip():
        lines.append(body)
    return "\n".join(lines)


_CUE_RE = re.compile(r"^\s*\[([^\]]*)\]\s*$")


def check_prompt(lyrics: str, style: str, exclude: str, instrumental: bool = False) -> list[str]:
    """Lint a custom-mode prompt using the guide's troubleshooting advice."""
    notes: list[str] = []
    lyrics = lyrics or ""
    if len(lyrics) > MAX_LYRICS:
        notes.append(f"Lyrics are {len(lyrics)} characters; Suno accepts at most {MAX_LYRICS}.")
    if len(style or "") > MAX_STYLE:
        notes.append(f"Style is {len(style)} characters; Suno accepts at most {MAX_STYLE}.")
    if len(exclude or "") > MAX_EXCLUDE:
        notes.append(f"Exclude is {len(exclude)} characters; Suno accepts at most {MAX_EXCLUDE}.")
    if not lyrics.strip() and not instrumental:
        notes.append("No lyrics. Write lyrics, or turn on instrumental.")
    if not (style or "").strip():
        notes.append("Style is empty. Lead it with the exact subgenre and two defining sounds.")
    for n, line in enumerate(lyrics.splitlines(), 1):
        m = _CUE_RE.match(line)
        if m:
            cue = m.group(1)
            if len(cue) > 40 or cue.count(",") >= 2:
                notes.append(f"Line {n}: long cue [{cue[:30]}...] may get sung. Keep cues short; "
                             "move production language to Style.")
        elif "[" in line or "]" in line:
            notes.append(f"Line {n}: put a bracketed cue on its own line.")
        elif re.search(r"\([^)]*\)", line):
            notes.append(f"Line {n}: words in (parentheses) may be sung as backing vocals or ad-libs.")
    terms = [t.strip().lower() for t in (exclude or "").split(",") if t.strip()]
    if len(terms) > 4:
        notes.append(f"Exclude has {len(terms)} terms. The guide suggests starting with 1-3 "
                     "and adding a fourth only for a recurring problem.")
    style_l = (style or "").lower()
    for t in terms:
        if len(t) > 3 and t in style_l:
            notes.append(f"'{t}' is both in Style and in Exclude.")
    return notes


# ------------------------------------------------------------------ nodes

def _opt_float(v: float) -> float | None:
    return None if v is None or v < 0 else round(float(v), 3)


class SunoGenerateCustom:
    """Your own lyrics and style (Suno Custom mode). Spends credits (2 songs per run)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "lyrics": ("STRING", {"multiline": True, "default": "[Verse 1]\n\n[Chorus]\n",
                                      "tooltip": "Lyrics with short [Section] cues on their own lines."}),
                "style": ("STRING", {"multiline": True, "default": "",
                                     "tooltip": "Genre, tempo, groove, sounds, vocal character, arrangement, mix."}),
                "title": ("STRING", {"default": ""}),
                "instrumental": ("BOOLEAN", {"default": False}),
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": {
                "exclude": ("STRING", {"multiline": True, "default": "",
                                       "tooltip": "Sounds to steer away from, comma separated. "
                                                  "Needs Suno's advanced controls on your plan."}),
                "model": ("STRING", {"default": "", "tooltip": "Leave empty for your plan's default model."}),
                "duration_seconds": ("INT", {"default": 0, "min": 0, "max": 360,
                                             "tooltip": "0 = let Suno choose. Otherwise 15-360."}),
                "vocal_gender": (["auto", "male", "female"], {"default": "auto",
                                 "tooltip": "Anything but auto needs advanced controls."}),
                "weirdness": ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                                        "tooltip": "-1 = Suno's default. 0-1: conventional to experimental. "
                                                   "Needs advanced controls."}),
                "style_influence": ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                                              "tooltip": "-1 = Suno's default. 0-1: loose to strict Style. "
                                                         "Needs advanced controls."}),
                "variety": ("INT", {"default": -1, "min": -1, "max": 4,
                                    "tooltip": "-1 = default. 0 Off, 1 Normal, 2 High, 3 Extra, 4 Max."}),
                "workspace_id": ("STRING", {"default": ""}),
                # New inputs go last, so workflows saved before them still line up.
                "duration_strict": DURATION_STRICT,
                "duration_guidance": DURATION_GUIDANCE,
                "dry_run": DRY_RUN,
                "max_mode": MAX_MODE,
                "audio_influence": ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                                    "tooltip": "-1 = default. With a voice: how closely the vocals follow it."}),
                "voice_id": VOICE_INPUT,
                "custom_model_id": CUSTOM_MODEL_INPUT,
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("clip_ids", "clip_id_1", "clip_id_2", "raw_json")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Creates songs from your own lyrics and style (Suno Custom mode). Spends Suno credits: "
                   "2 songs per run (about 10 credits). Identical inputs and run_number replay the same songs for free; "
                   "change run_number for new songs.")

    def run(self, lyrics: str, style: str, title: str, instrumental: bool, run_number: int,
            exclude: str = "", model: str = "", duration_seconds: int = 0, vocal_gender: str = "auto",
            weirdness: float = -1.0, style_influence: float = -1.0, variety: int = -1,
            workspace_id: str = "", duration_strict: str = "auto", duration_guidance: str = "auto",
            dry_run: bool = False, max_mode: bool = False, audio_influence: float = -1.0, voice_id: str = "",
            custom_model_id: str = ""):
        lyrics = (lyrics or "").strip()
        style = (style or "").strip()
        exclude = (exclude or "").strip()
        if not lyrics and not instrumental:
            raise SunoError("Write lyrics, or turn on instrumental.")
        if instrumental and not lyrics and not style:
            raise SunoError("An instrumental needs a style.")
        for name, value, limit in (("lyrics", lyrics, MAX_LYRICS), ("style", style, MAX_STYLE),
                                   ("exclude", exclude, MAX_EXCLUDE)):
            if len(value) > limit:
                raise SunoError(f"{name} is {len(value)} characters; Suno accepts at most {limit}.")
        if exclude and not style:
            raise SunoError("Exclude only works together with a style.")
        if duration_seconds and not 15 <= duration_seconds <= 360:
            raise SunoError("duration_seconds must be 0 (auto) or 15-360.")
        args: dict[str, Any] = {"instrumental": bool(instrumental)}
        if lyrics:
            args["lyrics"] = lyrics
        if style:
            args["style"] = style
        if title.strip():
            args["title"] = title.strip()
        if exclude:
            args["negative_style"] = exclude
        if model.strip():
            args["model"] = model.strip()
        if duration_seconds:
            args["duration"] = int(duration_seconds)
        if vocal_gender in ("male", "female"):
            args["vocal_gender"] = vocal_gender
        controls: dict[str, Any] = {}
        if _opt_float(weirdness) is not None:
            controls["weirdness"] = _opt_float(weirdness)
        if _opt_float(style_influence) is not None:
            controls["style_influence"] = _opt_float(style_influence)
        if variety is not None and variety >= 0:
            controls["variety"] = int(variety)
        if _opt_float(audio_influence) is not None:
            if not (voice_id or "").strip():
                raise SunoError("audio_influence only works together with a voice (voice_id).")
            controls["audio_influence"] = _opt_float(audio_influence)
        if controls:
            args["controls"] = controls
        if workspace_id.strip():
            args["workspace_id"] = workspace_id.strip()
        add_duration_options(args, duration_strict, duration_guidance)
        add_identity(args, voice_id, custom_model_id, max_mode)
        return create_songs(args, run_number, label="Generate Custom", dry_run=dry_run)


class SunoGenreRecipe:
    """Pick one of the guide's genre recipes: lyrics, style, exclude and title."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"recipe": ([recipe_label(r) for r in load_recipes()],)}}

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("lyrics", "style", "exclude", "title")
    FUNCTION = "run"
    CATEGORY = HELPER_CATEGORY
    DESCRIPTION = "Starting prompts from the lyrics/styles reference guide. Edit them or connect them to Suno Generate (Custom)."

    def run(self, recipe: str):
        for r in load_recipes():
            if recipe_label(r) == recipe:
                return (r["lyrics"], r["style"], r["exclude"], r["title"])
        raise SunoError(f"Unknown recipe: {recipe}")


class SunoLyricsSection:
    """Add one section to the lyrics: a [cue], an optional delivery cue, and the words."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "section": ([NONE] + SECTION_CUES, {"default": "Verse 1",
                            "tooltip": "Intro/Verse/Pre-Chorus/Chorus/Bridge/Outro are documented; "
                                       "the rest are common practice or experimental."}),
                "qualifier": ("STRING", {"default": "",
                              "tooltip": "Optional short qualifier, e.g. 'kick and sub' gives [Drop - kick and sub]."}),
                "delivery": ([NONE] + VOCAL_CUES, {"default": NONE}),
                "text": ("STRING", {"multiline": True, "default": "",
                                    "tooltip": "The words. Leave empty for an instrumental passage. "
                                               "Write out a repeated chorus each time."}),
            },
            "optional": {"lyrics_in": ("STRING", {"forceInput": True,
                                                  "tooltip": "Chain sections: connect the previous section's lyrics."})},
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("lyrics",)
    FUNCTION = "run"
    CATEGORY = HELPER_CATEGORY

    def run(self, section: str, qualifier: str, delivery: str, text: str, lyrics_in: str = ""):
        part = build_section(section, qualifier, delivery, text)
        prev = (lyrics_in or "").rstrip()
        return ("\n".join(p for p in (prev, part) if p),)


class SunoStyleBuilder:
    """Write the Style field in the guide's order, one field per aspect."""

    @classmethod
    def INPUT_TYPES(cls):
        def field(hint: str):
            return ("STRING", {"default": "", "tooltip": hint})
        return {
            "required": {
                "genre": field("Exact subgenre and era, e.g. 'warehouse techno', '1990s breakbeat rave'."),
                "bpm": ("INT", {"default": 0, "min": 0, "max": 300, "tooltip": "0 = leave out."}),
                "key": field("e.g. 'F-sharp minor'. Empty = leave out."),
                "meter": field("e.g. '4/4', 'half-time feel', 'rolling 6/8'."),
                "mood": field("e.g. 'nocturnal and hypnotic', 'bright and euphoric'."),
                "groove": field("Drum pattern and character, e.g. 'short four-on-the-floor kick, swung closed hats'."),
                "bass": field("e.g. 'rolling mono sub-bass', 'sliding 808'."),
                "lead": field("Synths/instruments, e.g. 'two-note arpeggio with slowly opening filter'."),
                "vocals": field("e.g. 'dry sparse spoken vocal', 'airy female hook'."),
                "arrangement": field("e.g. 'pad-led breakdown, instrumental drops, drum-led DJ outro'."),
                "mix": field("e.g. 'centered kick and bass, wide pads above the low end'."),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("style",)
    FUNCTION = "run"
    CATEGORY = HELPER_CATEGORY
    OUTPUT_NODE = True

    def run(self, **fields):
        style = build_style(**fields)
        note = f"{len(style)}/{MAX_STYLE} characters"
        if len(style) > MAX_STYLE:
            note += " - too long for Suno, shorten it"
        return {"ui": {"text": [f"{style}\n\n({note})"]}, "result": (style,)}


class SunoPromptCheck:
    """Check lyrics, style and exclude against the guide's troubleshooting tips. Spends nothing."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "lyrics": ("STRING", {"forceInput": True}),
                "style": ("STRING", {"forceInput": True}),
            },
            "optional": {
                "exclude": ("STRING", {"forceInput": True}),
                "instrumental": ("BOOLEAN", {"default": False}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("report",)
    FUNCTION = "run"
    CATEGORY = HELPER_CATEGORY
    OUTPUT_NODE = True

    def run(self, lyrics: str, style: str, exclude: str = "", instrumental: bool = False):
        notes = check_prompt(lyrics, style, exclude or "", instrumental)
        report = "\n".join(f"- {n}" for n in notes) if notes else "Looks good."
        return {"ui": {"text": [report]}, "result": (report,)}


NODE_CLASS_MAPPINGS = {
    "SunoGenerateCustom": SunoGenerateCustom,
    "SunoGenreRecipe": SunoGenreRecipe,
    "SunoLyricsSection": SunoLyricsSection,
    "SunoStyleBuilder": SunoStyleBuilder,
    "SunoPromptCheck": SunoPromptCheck,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "SunoGenerateCustom": "Suno Generate (Custom)",
    "SunoGenreRecipe": "Suno Genre Recipe",
    "SunoLyricsSection": "Suno Lyrics Section",
    "SunoStyleBuilder": "Suno Style Builder",
    "SunoPromptCheck": "Suno Prompt Check",
}
