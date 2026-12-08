# Writing prompts with the helper nodes

Suno's **Custom** mode gives you three text fields: **Lyrics**, **Style** and **Exclude**. Getting them right is most of the work. The prompt helper nodes (category `Suno/prompt helpers`) are based on a lyrics and styles reference guide for Suno, and turn its advice into nodes. They are all free: they only build text.

They also work for Mozart: connect `style` to Mozart Generate's `prompt` and `lyrics` to `lyrics`.

## The three fields in short

- **Lyrics**: the words, with short section cues in square brackets on their own lines, such as `[Verse 1]`, `[Chorus]`, `[Bridge]`. Keep cues short, or Suno may sing them. Write a repeated chorus out each time.
- **Style**: what the song sounds like, most important first: exact subgenre and era, then tempo, key and meter, mood, groove, bass, lead sounds, vocals, arrangement and mix.
- **Exclude**: a few sounds to steer away from, comma separated. Start with one to three terms.

## Genre Recipe: start from a working prompt

**Suno Genre Recipe** has 19 ready recipes with lyrics, style, exclude and title:

Hypnotic trance, warehouse techno, hard industrial techno, acid techno, old-school breakbeat rave, hard trance and peak-time rave, dance-pop, Nordic neofolk, Korean-inspired dance-pop, dream pop, uplifting trance-pop, arena synth-rock ballad, jazz-rap, Americana folk, progressive metalcore, minimal chamber pop, indie vocal ensemble pop, dark melodic trap and cinematic folk-orchestral pop.

Connect its four outputs to **Suno Generate (Custom)**, queue, and change things from there. See `example_workflows/suno-02-custom-recipe.json`.

## Lyrics Section: build lyrics a section at a time

Each **Suno Lyrics Section** node adds one section:

- `section`: the cue, such as `Intro`, `Verse 1`, `Pre-Chorus`, `Chorus`, `Bridge`, `Drop`, `Outro`. Intro, Verse, Pre-Chorus, Chorus, Bridge and Outro are the documented ones; the rest are common practice or experimental.
- `qualifier` (optional): a short addition, for example `kick and sub` gives `[Drop - kick and sub]`.
- `delivery` (optional): a delivery cue such as `Spoken Word`, `Whispered`, `Female Lead`, `Duet`.
- `text`: the words. Leave it empty for an instrumental passage.

Chain them: connect each node's `lyrics` output to the next node's `lyrics_in`. The last one goes to Generate (Custom). See `example_workflows/suno-03-custom-builders.json`.

## Style Builder: write the Style field in the right order

**Suno Style Builder** has one field per aspect (genre, bpm, key, meter, mood, groove, bass, lead, vocals, arrangement, mix) and joins them in the guide's order. Leave a field empty to skip it.

Every field also has a `_preset` dropdown with the guide's tested phrases, for example `warehouse techno`, `nocturnal and hypnotic`, `rolling sub-bass`, `dry spoken vocal`, `drum-led DJ intro`. `language` adds the guide's phrase for singing in Danish, English, Korean, Swedish, Norwegian, German, Spanish and more.

## Exclude Helper: fix a problem you hear

Listen to a result, then pick the problem in **Suno Exclude Helper**, for example:

- The track turns into trap
- An underground build gets too glossy
- Folk becomes a trailer cue
- The lead sounds too theatrical
- Low end turns into a special effect
- Genre drifts
- Kick and bass blur together
- A cue gets sung

It outputs the Exclude terms to add, the sounds to keep in Style, and a tip. Connect your current exclude and style to `exclude_in` and `style_in` to add to them instead of replacing them.

## Prompt Check: catch problems before you pay

**Suno Prompt Check** reads your lyrics, style and exclude and lists common problems:

- no lyrics (and instrumental off), or an empty style
- long cues that may get sung
- a cue on the same line as words
- words in (parentheses), which Suno may sing as backing vocals or ad-libs
- more than four exclude terms
- a term that is both in Style and in Exclude

Put it next to Generate (Custom) with `dry_run` on to check everything for free.

## Tips

- Change one thing at a time between runs, and change `run_number` only when you want a new result.
- For a short test, set `duration_seconds` (for example 30) with `duration_strict` set to `off`.
- If a song ignores your style, move the most important sound to the front of Style.
- If a cue gets sung, shorten it and move production words to Style.
- `weirdness`, `style_influence`, `vocal_gender` and `exclude` need Suno's advanced controls on your plan.
