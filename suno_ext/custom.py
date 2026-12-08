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

# Phrase lists from the guide's "Styles vocabulary" and "Arrangement and mix language" pages.
STYLE_VOCAB = {
    "genre": ["warehouse techno", "deep hypnotic trance", "1990s breakbeat rave", "melodic hard trance",
              "intimate Nordic neofolk"],
    "mood": ["cold and mechanical", "nocturnal and hypnotic", "bright and euphoric", "weathered and solemn",
             "exposed and confessional"],
    "meter": ["4/4", "half-time breakdown", "rolling 6/8", "straight sixteenths", "lightly swung hats",
              "push-and-pull pulse"],
    "groove": ["four-on-the-floor kick", "syncopated breakbeat", "offbeat open hat", "shuffled closed hats",
               "gated snare", "brushed snare", "short punchy kick", "long saturated kick", "industrial toms",
               "rim clicks", "live drum ghost notes", "restrained cymbal wash"],
    "bass": ["rolling sub-bass", "offbeat bass pulse", "mono sine sub", "kick-driven rumble", "sliding 808",
             "picked electric bass"],
    "lead": ["resonant acid bass", "filtered analog arpeggio", "slow LFO on filter cutoff", "subtle pitch drift",
             "detuned supersaw", "FM bell", "repeated two-note motif", "suspended chords", "gradual chord lift",
             "bowed lyre drone", "frame drum", "nyckelharpa response", "upright bass", "felt piano", "cello",
             "plucked gayageum accents"],
    "vocals": ["close-miked lead", "low breathy register", "dry spoken vocal", "gritty alto", "clean tenor",
               "unison chant", "intimate double-tracking", "sparse voice before the drop", "dry centered speech",
               "airy backing harmony", "lead vocal forward", "whispered doubles"],
    "arrangement": ["drum-led DJ intro", "gradual layer entry", "percussion-only outro", "held final chord",
                    "exposed single voice at the end", "slow filter opening", "denser hats into the peak",
                    "short snare lift", "bass returns after a pad-only break", "brief half-time bridge",
                    "quiet verse and wide chorus", "slow crescendo", "contained riser", "stripped-back bridge"],
    "mix": ["short dark room", "long hall tail on pads", "dub delay on isolated hits", "narrow drum image",
            "wide upper synths", "short kick with a separated sub tail", "centered low end",
            "tight kick and bass interplay", "tape-softened keys", "warm analog saturation", "gritty drum bus",
            "clean transient edges", "raw live-room ambience", "centered kick and bass",
            "wide pads above the low end", "dry punchy drums", "intelligible lead over dense layers"],
}
LANGUAGES = {
    "Danish": "modern Danish lyrics, clear Danish diction",
    "English": "English lyrics, clear diction",
    "Korean hook, English verses": "Korean hook with English verses",
    "Swedish": "Swedish lyrics, clear Swedish diction",
    "Norwegian": "Norwegian lyrics, clear Norwegian diction",
    "German": "German lyrics, clear German diction",
    "Spanish": "Spanish lyrics, clear Spanish diction",
    "French": "French lyrics, clear French diction",
    "Japanese": "Japanese lyrics, clear Japanese diction",
}

# The guide's Exclude table plus its troubleshooting rows: problem -> (exclude, keep in style, tip).
EXCLUDE_FIXES = {
    "The track turns into trap": ("trap snare patterns, triplet hi-hat rolls",
                                  "straight four-on-the-floor, offbeat open hat", ""),
    "An underground build gets too glossy": ("festival brass leads, constant white-noise risers",
                                             "slow filter opening, denser percussion, dry kick", ""),
    "Folk becomes a trailer cue": ("trailer brass, stadium drum hits", "bowed lyre, close frame drum, small room", ""),
    "The lead sounds too theatrical": ("arena belting, operatic vibrato",
                                       "intimate, close-miked lead with restrained phrasing", ""),
    "Low end turns into a special effect": ("dubstep growls, sliding 808s",
                                            "rolling bass with a tight note envelope", ""),
    "Genre drifts": ("", "", "Lead Style with the exact subgenre and two defining sounds; add one or two "
                             "recurring artifacts to Exclude."),
    "Kick and bass blur together": ("", "short kick tail, separated bass envelope",
                                    "Check the kick/bass relationship in mono."),
    "A cue gets sung": ("", "", "Simplify it to a short bracketed label and move production words to Style."),
    "A chorus or drop disappears": ("", "", "Put the key section on its own line and write out repeated "
                                            "chorus words."),
    "A drop gains unwanted singing": ("", "instrumental drop",
                                      "Leave that passage free of lyric text; use Instrumental for a vocal-free track."),
    "The track ends abruptly": ("", "closing texture, held final chord",
                                "Try [Outro] or [Fade Out] in the lyrics, or Suno Extend. With duration_seconds, "
                                "set duration_strict to off."),
}


def _join(*parts: str) -> str:
    return ", ".join(p.strip().strip(",") for p in parts if p and p.strip() and p != NONE)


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
            # Optional phrases from the guide; added after what you typed in the same field.
            "optional": {**{f"{k}_preset": ([NONE] + v, {"default": NONE}) for k, v in STYLE_VOCAB.items()},
                         "language": ([NONE] + list(LANGUAGES), {"default": NONE,
                                      "tooltip": "Adds the guide's language and diction phrase."})},
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("style",)
    FUNCTION = "run"
    CATEGORY = HELPER_CATEGORY
    OUTPUT_NODE = True

    def run(self, language: str = NONE, **fields):
        for k in STYLE_VOCAB:
            preset = fields.pop(f"{k}_preset", NONE)
            if preset and preset != NONE:
                fields[k] = _join(str(fields.get(k, "")), preset)
        if language and language != NONE:
            fields["vocals"] = _join(str(fields.get("vocals", "")), LANGUAGES[language])
        style = build_style(**fields)
        note = f"{len(style)}/{MAX_STYLE} characters"
        if len(style) > MAX_STYLE:
            note += " - too long for Suno, shorten it"
        return {"ui": {"text": [f"{style}\n\n({note})"]}, "result": (style,)}


class SunoExcludeHelper:
    """Fix a recurring problem the guide's way: what to put in Exclude, what to keep in Style."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"problem": (list(EXCLUDE_FIXES), {"default": "The track turns into trap"})},
            "optional": {
                "exclude_in": ("STRING", {"forceInput": True, "tooltip": "Exclude terms you already have."}),
                "style_in": ("STRING", {"forceInput": True, "tooltip": "The Style you already have."}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("exclude", "style", "tip")
    FUNCTION = "run"
    CATEGORY = HELPER_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("From the guide's Exclude and troubleshooting tables: adds the right Exclude terms and the "
                   "sounds to keep in Style for a problem you hear. Start with one to three exclusions.")

    def run(self, problem: str, exclude_in: str = "", style_in: str = ""):
        exclude, keep, tip = EXCLUDE_FIXES[problem]
        new_exclude = _join(exclude_in or "", exclude)
        new_style = (style_in or "").strip()
        if keep and keep.lower() not in new_style.lower():
            new_style = f"{new_style.rstrip('. ')}. {_sentence(keep)}" if new_style else _sentence(keep)
        notes = [n for n in check_prompt("", new_style, new_exclude, instrumental=True) if "Exclude" in n
                 or "both in Style" in n]
        text = "\n".join(x for x in (f"Exclude: {new_exclude or '-'}", f"Style: {new_style or '-'}",
                                     f"Tip: {tip}" if tip else "", *notes) if x)
        return {"ui": {"text": [text]}, "result": (new_exclude, new_style, tip)}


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
    "SunoExcludeHelper": SunoExcludeHelper,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "SunoGenerateCustom": "Suno Generate (Custom)",
    "SunoGenreRecipe": "Suno Genre Recipe",
    "SunoLyricsSection": "Suno Lyrics Section",
    "SunoStyleBuilder": "Suno Style Builder",
    "SunoPromptCheck": "Suno Prompt Check",
    "SunoExcludeHelper": "Suno Exclude Helper",
}
