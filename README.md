# ComfyUI Suno Extension

ComfyUI nodes that connect to **Suno's official MCP server** (`https://api.suno.com/mcp`) with your own Suno account. You sign in through Suno's OAuth page once. You don't need an API key, and the tokens refresh automatically.

> Status: **step 4 of 4**, apart from the Ace Data Cloud backend (postponed). Sign-in, Simple and Custom generation, lyrics/style helpers, extend, cover and stems.

## Nodes

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Suno Sign In** | `sign in` opens Suno's approval page in your browser, only when no working token is saved. `sign in again` forces a new login. `status` shows the connection. `sign out` removes the saved tokens. | No |
| **Suno Account** | Shows your account, credits, plan and available models. | No |
| **Suno List MCP Tools** | Exports every tool your account can see, with full input schemas, to `output/suno/Suno-MCP-Live-Tools.md`. | No |
| **Suno Generate (Simple)** | Describe a song; Suno writes lyrics and style. Outputs the clip ids (2 songs per run). `run_number` goes up after each run; set it to `fixed` to replay the same songs without a new charge. | **Yes**, 2 songs per run |
| **Suno Generate (Custom)** | Your own lyrics, style, title and exclude. Optional vocal gender, weirdness, style influence and variety (these need Suno's advanced controls on your plan). | **Yes**, 2 songs per run |
| **Suno Wait** | Waits until the songs are playable or complete, and shows their status and links. | No |
| **Suno Load Audio** | Waits for a song, loads it as ComfyUI `AUDIO`, saves it to `output/suno/<title>_<run>-<song>` and shows a player. `song` picks song 1 or 2 of a run. Uses the free stream file when Suno offers one. | No (asks before using a download credit) |

### Edit nodes

These nodes take the `clip_ids` from a Generate node, with `song` picking which one. Their `run_number` is **fixed** by default, so running the workflow again replays the result instead of paying twice.

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Suno Extend** | Continues a song from `continue_at` seconds (0 = from the end), with optional new lyrics, style and `variety` (0-4). The result is only the new part. | **Yes** |
| **Suno Full Song (join)** | Joins an extension and everything before it into one track. | No |
| **Suno Cover** | Re-makes a song in a new style. Suno doesn't carry the lyrics over, so pass them in to keep vocals. | **Yes** |
| **Suno Stems** | Splits a song into stems, in two takes. `two` gives vocals and instrumental; `twelve` gives 12 parts. | **Yes**: 10 credits (two) or 50 (twelve) |
| **Suno Pick Stem** | Picks one stem (part and take) for Suno Load Audio. If a split comes back `partial`, failed stems are skipped; pick the other take. | No |

### Prompt helpers (from the Suno lyrics/styles reference guide)

| Node | What it does |
| --- | --- |
| **Suno Genre Recipe** | 19 ready recipes (techno, trance, rave, pop, folk, metalcore and more): lyrics, style, exclude and title. |
| **Suno Lyrics Section** | Adds one section: a `[cue]` with an optional qualifier, an optional delivery cue such as `[Spoken Word]`, and the words. Chain several to build a song. |
| **Suno Style Builder** | Writes the Style field in the guide's order: genre, tempo/key/meter, mood, groove, bass, lead, vocals, arrangement, mix. |
| **Suno Prompt Check** | Flags common problems before you spend credits: long cues that may get sung, words in parentheses, too many exclude terms, style/exclude conflicts and length limits. |

Example workflows, in `examples/`. Sign in first.

- `01-simple-song.json`: Generate (Simple), then Load Audio for both songs.
- `02-custom-song-from-recipe.json`: Genre Recipe, Prompt Check, Generate (Custom) and Load Audio.
- `03-custom-song-builders.json`: Lyrics Section chain and Style Builder, then Generate (Custom).
- `04-extend-to-full-song.json`: Generate, Extend, Full Song, then Load Audio.
- `05-stems.json`: Generate, Stems, then Pick Stem and Load Audio for the vocals and the instrumental (costs 10 credits extra).

## MozartAI backend

The **Mozart** nodes (category `Mozart`) use the [MozartAI developer API](https://mozartai.com/developers) (`https://api.mozartai.com/v1`, model Hans 2) instead of Suno. They sit beside the Suno nodes, so you can use either service or both in one workflow. The Suno prompt helpers work here too: connect a Style Builder or Genre Recipe `style` to Mozart's `prompt`, and `lyrics` to `lyrics`.

**API key.** Create one at https://mozartai.com/developers/account. Paste it into the `api_key` box of **Mozart API Key** and run the workflow. The node saves it to `ComfyUI/user/suno/mozart.json` and the box is emptied right after, so the key isn't kept in the workflow file. From then on the box can stay empty. Connect the node's `has_key` output to Mozart Generate (and the other paid nodes) so it always runs first; the example workflows already do. Setting the `MOZART_API_KEY` environment variable works too and wins over the saved key. Use `remove saved key` to delete it.

**Credit safety.** Every spending node sends an `idempotency-key` built from its inputs and `run_number`. Running it again with the same inputs returns the first job and charges nothing, even after a restart. Rate-limited (429) and temporary (5xx) failures are retried with the same key, so a retry can't charge twice. Turn on `dry_run` to see the price and your balance without starting anything. Mozart refunds failed jobs.

Two more guards:

- **`max_credits`** on every paid node. Above 0, the node first asks Mozart for the price (free) and stops without spending if it costs more, or more than your balance. Edit Section and Stems, which are priced by song length, default to 100, and Instrument Loop to 66; the others default to 0 (no check). For a hard daily cap, set a credit limit on the key in Mozart's dashboard as well.
- **Replay window.** Mozart only promises the free replay for 24 hours. When you rerun an old workflow on a later day, change `run_number` first. If Mozart refuses an old key, the node tells you to do that.

Limits that a wait can't fix (daily limits, a key's daily credit limit, a full project) stop the node at once and show when the limit resets. Short rate limits, a busy project and "too many jobs at once" are retried with the same key. Pressing Cancel in ComfyUI stops any Mozart wait.

REST keys need a Mozart API plan or prepaid API credits. An app plan (Creator, Pro and so on) alone gives `PUBLIC_API_CREDITS_REQUIRED`.

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Mozart API Key** | Saves a pasted API key (then empties the box), shows which key is in use, or removes it. Its `has_key` output goes into the paid Mozart nodes so it runs first. | No |
| **Mozart Account** | Shows your account, plan, available credits, today's spend and per-operation costs. | No |
| **Mozart Generate** | A prompt plus optional lyrics and title. `duration_seconds` is only sent to models that take a length; hans-2 picks its own, and the price is per request either way. Empty lyrics = Mozart writes them. Outputs the 2 song ids and the job id. | **Yes**, 25 per run (2 songs) |
| **Mozart Instrument Loop** | Two solo loops of one instrument (drums, bass, keys, guitar, synth, strings, pad, vocal chops, other) in your key and tempo, 8-64 bars of 4/4 at 60-200 BPM, cut exactly on the bar so they repeat cleanly. Load them with Mozart Load Audio. | **Yes**, 33 per started minute of loop (8 bars at 120 BPM = 16 s = 33) |
| **Mozart Wait** | Waits for one or more jobs (any number of ids) to finish and shows their status and charge. | No |
| **Mozart Load Audio** | Waits for a song, downloads it, loads it as `AUDIO`, saves it to `output/mozart` and shows a player. Use mp3 or wav (44.1 kHz, 16-bit); Mozart serves flac and m4a only for mastered songs, so other songs fall back to wav. | No |
| **Mozart Cover** | Restyles a song and keeps its melody (`hans-2-cover`), with optional lyrics, prompt strength and variation. | **Yes**, 27 per run |
| **Mozart Edit Section** | Rewrites 3-60 s of a song with a new prompt and/or lyrics, and returns 2 new full songs. Mozart has no "extend"; this is its edit tool. | **Yes**, 33 per minute of song |
| **Mozart Stems** | Splits a song: `twoStem` (vocals, instrumental, backing vocals) or `fourStem` (up to nine instruments). Waits for the result. | **Yes**, about 23 per minute of song |
| **Mozart Load Stem** | Loads one stem by label (e.g. `vocals`, `drums`). Fetches a fresh link if the old one has expired. | No |
| **Mozart MIDI** | Converts a song to MIDI and saves the `.mid` file to `output/mozart`. Has `dry_run`. | **Yes**, 16 per run |
| **Mozart Lyrics** | Writes lyrics and a title from a short prompt (optional language). Connect them to Mozart Generate. Same prompt + same `run_number` gives the same lyrics back. | No (500 a day) |
| **Mozart Song Info** | A song's title, lyrics, prompt, length and Mozart link. | No |
| **Mozart Library** | Lists your songs, newest first (filter: made here, by MCP, or any), and outputs the one you pick. Load, cover, split or edit an old song without generating again. | No |
| **Mozart Cover Art** | Makes new cover art for a song (replaces its cover) or loads the current one, as an `IMAGE`. | No (300 a day) |
| **Mozart Upload** | Sends ComfyUI audio (for example from Suno Load Audio) or an audio file to Mozart, and outputs a `source_id` for the `song_id` input of Mozart Cover, Edit Section or MIDI. The same audio again reuses the first upload. Covers and section edits of an upload need lyrics, or instrumental on. | No (300 files a day) |
| **Mozart Limits** | Your daily and per-minute limits, what you've used and when they reset. | No |

The edit nodes' `run_number` is fixed by default, like the Suno edit nodes. Mastering (725 credits) is not wrapped as a node on purpose.

Example workflows:

- `06-mozart-song.json`: API Key and Account, then Generate and Load Audio for both songs.
- `07-mozart-stems.json`: Generate, Stems (twoStem), then Load Stem for the vocals and the instrumental.
- `08-mozart-lyrics-to-song.json`: Lyrics writes the words and title, Generate sings them, then Load Audio and the song's cover art.
- `09-mozart-library.json`: Library picks your newest song made here, then Song Info and Load Audio. Plus Limits. Spends nothing.
- `10-mozart-upload-cover-midi.json`: Upload a file from ComfyUI's `input` folder (`my_song.mp3`), then Cover it as an instrumental and turn it into MIDI. Cover and MIDI start with `dry_run` on, so it spends nothing until you turn that off (27 + 16 credits).
- `11-mozart-instrument-loop.json`: an 8-bar techno drum loop at 124 BPM in A minor, both takes loaded as wav. `dry_run` is on until you turn it off (33 credits).

### Mozart troubleshooting

| Message or code | What it means | What to do |
| --- | --- | --- |
| `PUBLIC_API_CREDITS_REQUIRED` | The REST API needs an API plan or prepaid API credits. | Get an API plan or credits at mozartai.com/developers/pricing. |
| `INSUFFICIENT_CREDITS` | Not enough credits. Nothing was started. | Check Mozart Account; top up. |
| `limit_reached`, `PUBLIC_API_DAILY_LIMIT_REACHED` | A daily limit is used up. | The node shows when it resets. Mozart Limits lists them all. |
| `PUBLIC_API_KEY_CREDIT_LIMIT_REACHED` | The key's own daily credit limit is reached. | Raise it in Mozart's dashboard, or wait for the reset. |
| `PUBLIC_API_IDEMPOTENCY_KEY_REUSED` | This `run_number` was used before with other inputs, or over 24 hours ago. | Change `run_number`. |
| `content_refused` (422) | The prompt or lyrics name a real artist or song, or match an existing song. | Describe the sound instead. |
| `... would cost N credits, more than max_credits` | The spend guard stopped the node; nothing was spent. | Raise `max_credits` if the price is fine. |
| `needs a song from your Mozart library, not an uploaded file` | Stems, Load Audio, Song Info and Cover Art only work on library songs. | Cover, Edit Section and MIDI take uploads. |
| `A cover of an uploaded file needs lyrics, or instrumental turned on` | Mozart can't reuse the words of an uploaded file. | Add lyrics, or turn on `instrumental`. |

If you can't drag a workflow file onto the canvas, copy it into `ComfyUI/user/default/workflows`. It then shows up in the Workflows panel (press W).

## Install (manual, for now)

```bat
cd E:\ComfyUI\ComfyUI-Installs\<your install>\ComfyUI\custom_nodes
git clone https://github.com/KennethEhmsen/ComfyUI_Suno_Extension.git
cd ComfyUI_Suno_Extension
..\..\..\python_embeded\python.exe -m pip install -r requirements.txt
```

If your install isn't the portable build, use whichever Python runs ComfyUI. Then restart ComfyUI.

## First run

1. Add **Suno Sign In**, set `action` to `sign in`, and queue the prompt.
2. Your browser opens Suno's approval page. The link is also printed in the ComfyUI console. Approve it, and the tab shows "Suno is connected to ComfyUI".
3. Add **Suno Account** and queue it to confirm your credits are shown.
4. Optionally, run **Suno List MCP Tools** to save the exact tool schemas for your account.

### How sign-in works

The extension registers itself with Suno as a public OAuth client, using dynamic client registration. It then uses an authorization code with PKCE (S256). A small listener on `http://localhost:8765/callback` receives the result and closes after sign-in.

Tokens are stored in `ComfyUI/user/suno/credentials.json`. Treat that file like a password.

| Setting (environment variable) | Default | Purpose |
| --- | --- | --- |
| `SUNO_OAUTH_PORT` | `8765` | Port for the sign-in callback, if 8765 is already in use |
| `SUNO_OAUTH_HOST` | `localhost` | Callback host: `localhost` or `127.0.0.1` |
| `SUNO_EXT_CONFIG_DIR` | `ComfyUI/user/suno` | Where credentials are stored |

ComfyUI must run on the same computer as the browser you sign in with, because the callback goes to `localhost`.

## Publishing

See [PUBLISHING.md](PUBLISHING.md) for the Comfy Registry and ComfyUI Manager.

## Development

```bash
python -m pip install -r requirements.txt pytest
python -m pytest -q
```

## Roadmap

1. Foundation: MCP client, OAuth sign-in and an account node.
2. Simple-mode generation, wait/retrieve, and load audio into ComfyUI `AUDIO`.
3. Custom mode, plus lyrics and style helper nodes based on the Suno lyrics/styles guide.
4. Extend, cover and stems nodes, and Comfy Registry publishing. The Ace Data Cloud backend option comes later.
5. MozartAI backend (REST API with an API key): generate, cover, section edit, stems and MIDI.
6. Mozart hardening (spend guard, limit handling), free helper nodes (lyrics, library, cover art, limits), uploads and instrument loops. *(this release)*
