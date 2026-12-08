# SongForge (ComfyUI Suno Extension)

SongForge is a ComfyUI node pack for AI music, listed on the Comfy Registry as `songforge-nodes`. It has Suno and MozartAI nodes. The Suno nodes connect to **Suno's official MCP server** (`https://api.suno.com/mcp`) with your own Suno account. You sign in through Suno's OAuth page once. You don't need an API key, and the tokens refresh automatically.

> Status: not published yet. Sign-in, Simple and Custom generation, lyrics/style helpers, extend, cover, stems, mashup, remix, sounds, speech, MIDI, uploads, your library, voices and custom models, and free analysis. The Ace Data Cloud backend is postponed; image and video tools are not wrapped yet.

## Nodes

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Suno Sign In** | `sign in` opens Suno's approval page in your browser, only when no working token is saved. `sign in again` forces a new login. `status` shows the connection. `sign out` removes the saved tokens. Faster: **Extensions → Suno → Suno: Sign in** in the menu signs in without holding the queue. | No |
| **Suno Account** | Shows your account, credits, plan and available models. | No |
| **Suno List MCP Tools** | Exports every tool your account can see, with full input schemas, to `output/suno/Suno-MCP-Live-Tools.md`. | No |
| **Suno Generate (Simple)** | Describe a song; Suno writes lyrics and style. Outputs the clip ids (2 songs per run). Change `run_number` for new songs; the same number replays the songs you already paid for. | **Yes**, 2 songs per run |
| **Suno Generate (Custom)** | Your own lyrics, style, title and exclude. Optional vocal gender, weirdness, style influence and variety (these need Suno's advanced controls on your plan). | **Yes**, 2 songs per run |
| **Suno Wait** | Waits until the songs are playable or complete, and shows their status and links. | No |
| **Suno Load Audio** | Waits for a song, loads it as ComfyUI `AUDIO`, saves it to `output/suno/<title>_<run>-<song>` and shows a player. `song` picks song 1 or 2 of a run. Uses the free stream file when Suno offers one. | No (asks before using a download credit) |

### Credit safety

- **`run_number` is fixed on every paid node.** Queueing the same workflow again, also after a failed or interrupted run, replays the first result for free (Suno keeps it for 24 hours). To make something new, change `run_number` by hand, or set its control to `increment`.
- **Network errors are retried with the same idempotency key.** A timeout, a lost connection, a Suno server error (5xx) or a rate limit (429) is retried up to 3 times, and Suno returns the first result instead of charging again. If it still fails, the node says so: queue again with the same `run_number`.
- **`dry_run`** on Generate, Extend, Cover and Stems checks the inputs and shows the estimated price and your credits, without creating anything. The nodes after it are skipped.
- **Plain error messages** for Suno's refusals: not enough credits, a feature not on your plan, the daily limit, a song Suno can't find.
- **Model check before spending.** Suno Account (and any dry run) remembers the model labels your plan allows. A `model` that isn't on the list stops the node before anything is sent.
- **`max_mode`** on Generate (Custom), Extend, Cover and Mashup turns on suno.com's Max Mode, which costs a multiple of the song price. It is off by default and only for plans that include it.
- **`duration_strict` and `duration_guidance`** (Generate, only with `duration_seconds`): with `auto` or `on`, Suno cuts the song at that length, so short test songs can end abruptly. Set `duration_strict` to `off` to let the song end naturally.

Suno's MCP tools don't quote prices in advance, so the dry run uses suno.com's usual prices:

| Action | Credits (about) |
| --- | --- |
| Generate, Extend, Cover, Mashup or Remix (2 songs per run) | 10 |
| Sounds (2 sounds) | 2 |
| MIDI | 10 (free for Suno Stems stems and repeats) |
| Speech | not known in advance |
| Stems `two` (2 takes) | 10 |
| Stems `twelve` (2 takes) | 50 |
| Full Song (join), Wait, Load Audio | 0 |
| Load Audio as `wav`, or mp3 without a free link | may use 1 download credit; asks first |

Max Mode, when it arrives, costs a multiple of the song price.

### Edit nodes

These nodes take the `clip_ids` from a Generate node, with `song` picking which one. Like the Generate nodes, their `run_number` is **fixed** by default, so running the workflow again replays the result instead of paying twice.

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Suno Extend** | Continues a song from `continue_at` seconds (0 = from the end), with optional new lyrics, style and `variety` (0-4). The result is only the new part. | **Yes** |
| **Suno Full Song (join)** | Joins an extension and everything before it into one track. | No |
| **Suno Cover** | Re-makes a song in a new style. Suno doesn't carry the lyrics over, so pass them in to keep vocals. | **Yes** |
| **Suno Stems** | Splits a song into stems, in two takes. `two` gives vocals and instrumental; `twelve` gives 12 parts. | **Yes**: 10 credits (two) or 50 (twelve) |
| **Suno Pick Stem** | Picks one stem (part and take) for Suno Load Audio. If a split comes back `partial`, failed stems are skipped; pick the other take. | No |

### More ways to make audio

All paid nodes here have a fixed `run_number` and a `dry_run` switch, like Generate.

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Suno Sounds** | 2 short sounds from a description: effects, one-shots or seamless loops, with optional tempo and key. Pro plan or higher. | **Yes**, about 1 per sound |
| **Suno Speech** | Spoken word: your `script` read verbatim (with a delivery style), or a `prompt` Suno writes the words for. Optional music bed, voice and length. | **Yes** |
| **Suno Mashup** | Blends two finished songs into 2 new ones, with optional lyrics, style and influence sliders. | **Yes**, 2 songs per run |
| **Suno Remix / Replace Section** | Up to 10 of your songs plus an instruction: change sung words, redo a time range, add or cut a section, drop an instrument, remaster, restyle or sample. | **Yes**, 2 songs per run |
| **Suno MIDI** | Transcribes a song or stem to a multi-track `.mid` in `output/suno`. Premier plan. | **Yes**, 10; free for Suno Stems stems and repeats |
| **Suno MIDI Upload** | Uploads a `.mid` (up to 256 KB, e.g. from Mozart MIDI). Connect `midi_upload_id` to Generate (Simple), which then plays your score (model v6-wild). | No |

### Library and upload nodes (free)

Work with songs you already have instead of paying for new ones.

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Suno Library** | Lists your suno.com songs (newest first), searches them by title or style, or lists songs you liked. Filters: origin (upload, cover, extension, remaster), public/private, liked, workspace. `pick` chooses which song goes to `clip_id`; `clip_ids` has them all. | No |
| **Suno Upload Audio** | Sends a ComfyUI `AUDIO` (mp3 320 kbps or wav) or an audio file (`file_path`, relative to ComfyUI's `input` folder) to your Suno library and outputs its clip id, ready for Cover, Extend, Stems and Load Audio. Each distinct file is uploaded once; running it again reuses the first upload (remembered in `user/suno/uploads.json`). Needs Suno's upload feature on your plan. Suno transcribes the lyrics. | No |
| **Suno Voice** | Lists your suno.com voices (own or loved) and outputs a `voice_id` for Generate, Cover, Extend and Speech. With none, it gives the suno.com link to make one. | No |
| **Suno Custom Model** | Lists your custom models (own or shared) and outputs a `custom_model_id` for Generate, Cover, Extend and Mashup. Leave `model` empty when you use one. | No |
| **Suno Song Info** | Title, lyrics, style, length, suno.com link and cover image (`IMAGE`) of a song. Connect `lyrics` and `style` to Generate (Custom) or Cover to reuse them. | No |

### Analysis nodes (free)

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Suno Analyze** | BPM, key, time signature, sections with start times, every beat (`beats_json`, for cutting video on downbeats) and tags for the voice, instruments, genre and mood. Waits while Suno computes it the first time. | No |
| **Suno Lyric Timing** | When each word is sung, as SRT subtitles and LRC karaoke text; saves `<id>.srt` and `<id>.lrc` to `output/suno`. | No |
| **Suno Listen** | Ask Suno's music agent anything about a song. Ask for a JSON block and the fields come out in `answer_json`. Suno allows 200 questions a day. | No |

### Prompt helpers (from the Suno lyrics/styles reference guide)

| Node | What it does |
| --- | --- |
| **Suno Genre Recipe** | 19 ready recipes (techno, trance, rave, pop, folk, metalcore and more): lyrics, style, exclude and title. |
| **Suno Lyrics Section** | Adds one section: a `[cue]` with an optional qualifier, an optional delivery cue such as `[Spoken Word]`, and the words. Chain several to build a song. |
| **Suno Style Builder** | Writes the Style field in the guide's order: genre, tempo/key/meter, mood, groove, bass, lead, vocals, arrangement, mix. Each field also has a `_preset` dropdown with the guide's phrases, and `language` adds the guide's language and diction phrase (Danish, English, Korean and more). |
| **Suno Exclude Helper** | Pick a problem you hear (the track turns into trap, the lead is too theatrical, the song ends abruptly...) and get the guide's Exclude terms, the sounds to keep in Style, and a tip. Chain it onto your own Exclude and Style. |
| **Suno Prompt Check** | Flags common problems before you spend credits: long cues that may get sung, words in parentheses, too many exclude terms, style/exclude conflicts and length limits. |

Example workflows, in `examples/suno/`. Sign in first.

- `01-simple-song.json`: Generate (Simple), then Load Audio for both songs.
- `02-custom-recipe.json`: Genre Recipe, Prompt Check, Generate (Custom) and Load Audio.
- `03-custom-builders.json`: Lyrics Section chain and Style Builder, then Generate (Custom).
- `04-extend.json`: Generate, Extend, Full Song, then Load Audio.
- `05-stems.json`: Generate, Stems, then Pick Stem and Load Audio for the vocals and the instrumental (costs 10 credits extra).
- `06-library.json`: Library (your newest song), Song Info and Load Audio. Free.
- `07-upload-cover.json`: Upload Audio from `input/my-demo.mp3`, then Cover with `dry_run` on (turn it off to make the cover).
- `08-analyze.json`: Library, then Analyze, Lyric Timing and Listen on your newest song. Free.
- `09-sounds-speech.json`: a drum loop and a radio intro, both with `dry_run` on.
- `10-midi-song.json`: MIDI Upload from `input/my-melody.mid`, then Generate (Simple) plays it (`dry_run` on).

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
| **Mozart Master** | Masters a song for release loudness, in place. Mozart replaces the song's audio for good, so the node has three guards: `dry_run` is on by default and only shows the price; you must type the price (725) into `confirm`; and it saves the unmastered song as wav to `output/mozart` first. Afterwards Load Audio gets the master, and flac and m4a work for it. | **Yes**, 725 per song |
| **Mozart Lyrics** | Writes lyrics and a title from a short prompt (optional language). Connect them to Mozart Generate. Same prompt + same `run_number` gives the same lyrics back. | No (500 a day) |
| **Mozart Song Info** | A song's title, lyrics, prompt, length and Mozart link. | No |
| **Mozart Library** | Lists your songs, newest first (filter: made here, by MCP, or any), and outputs the one you pick. Load, cover, split or edit an old song without generating again. | No |
| **Mozart Cover Art** | Makes new cover art for a song (replaces its cover) or loads the current one, as an `IMAGE`. | No (300 a day) |
| **Mozart Upload** | Sends ComfyUI audio (for example from Suno Load Audio) or an audio file to Mozart, and outputs a `source_id` for the `song_id` input of Mozart Cover, Edit Section or MIDI. The same audio again reuses the first upload. Covers and section edits of an upload need lyrics, or instrumental on. | No (300 files a day) |
| **Mozart Limits** | Your daily and per-minute limits, what you've used and when they reset. | No |

Mozart Generate and the edit nodes have `run_number` fixed by default, like the Suno nodes.

Example workflows, in `examples/mozart/`:

- `01-song.json`: API Key and Account, then Generate and Load Audio for both songs.
- `02-stems.json`: Generate, Stems (twoStem), then Load Stem for the vocals and the instrumental.
- `03-lyrics-to-song.json`: Lyrics writes the words and title, Generate sings them, then Load Audio and the song's cover art.
- `04-library.json`: Library picks your newest song made here, then Song Info and Load Audio. Plus Limits. Spends nothing.
- `05-upload-cover-midi.json`: Upload a file from ComfyUI's `input` folder (`my_song.mp3`), then Cover it as an instrumental and turn it into MIDI. Cover and MIDI start with `dry_run` on, so it spends nothing until you turn that off (27 + 16 credits).
- `06-loop.json`: an 8-bar techno drum loop at 124 BPM in A minor, both takes loaded as wav. `dry_run` is on until you turn it off (33 credits).
- `07-mcp-song.json`: Mozart Sign In (MCP), then MCP Generate with a female voice and the strength sliders, and MCP Load Audio for both songs. `dry_run` is on until you turn it off.

### Mozart through MCP (account sign-in, plan credits)

The **Mozart MCP** nodes (category `Mozart/MCP (plan credits)`) talk to Mozart's MCP server, `https://api.mozartai.com/mcp`, instead of the REST API. You sign in with your Mozart account in the browser, like Suno Sign In, and they spend your Mozart plan credits (Creator plan or higher), not API credits, so no API key is needed. The sign-in is saved to `ComfyUI/user/suno/mozart_mcp.json`, separate from Suno's.

| Node | What it does | Spends credits |
| --- | --- | --- |
| **Mozart Sign In (MCP)** | Signs in to Mozart in your browser (OAuth), shows the account and credit balance, or signs out. Its `signed_in` output goes into the other MCP nodes so it runs first. | No |
| **Mozart MCP Generate** | `create_song` with the inputs only MCP offers: `vocal_gender` (male, female, neutral), `prompt_strength`, `lyrics_strength` and `creative_variation` (-1 = Mozart decides). `dry_run` is on by default and only shows the price. Sends an idempotency key from the inputs and `run_number`, so a re-run with the same inputs charges nothing. | **Yes**, plan credits |
| **Mozart MCP Load Audio** | Gets a download link for a song and loads it as `AUDIO` (mp3 or wav), saved to `output/mozart`. | No |
| **Mozart MCP Tool** | Calls one of the free tools (whoami, get_credit_balance, get_limits, list_songs, get_song, get_job, estimate_cost and more) with JSON arguments, or lists every tool with its inputs. Paid tools are refused here. | No |

Mozart doesn't publish exact input schemas for its MCP tools, so the nodes read them from the server each session and send only the arguments a tool takes; anything left out is named in the node's text. The song ids from MCP Generate also work in the REST nodes if you have an API key.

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

If you can't drag a workflow file onto the canvas, copy the `examples/suno` and `examples/mozart` folders into `ComfyUI/user/default/workflows/songforge-nodes`. They then show up as two folders in the Workflows panel (press W).

## Install (manual, for now)

```bat
cd E:\ComfyUI\ComfyUI-Installs\<your install>\ComfyUI\custom_nodes
git clone https://github.com/KennethEhmsen/ComfyUI_Suno_Extension.git songforge-nodes
cd songforge-nodes
..\..\..\python_embeded\python.exe -m pip install -r requirements.txt
```

If your install isn't the portable build, use whichever Python runs ComfyUI. Then restart ComfyUI. The folder is named `songforge-nodes`, the same name a Registry or Manager install uses, so a later install from the Registry replaces this one instead of loading the nodes twice. Nothing in the code depends on the folder name.

## First run

1. Choose **Extensions → Suno → Suno: Sign in** in ComfyUI's menu. (Or add the **Suno Sign In** node, set `action` to `sign in`, and queue it; the node holds the queue until you approve.)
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

## Troubleshooting

| Problem | What to do |
| --- | --- |
| "Port 8765 is busy" at sign-in | Set the `SUNO_OAUTH_PORT` environment variable to a free port and restart ComfyUI. |
| The browser ends on a `localhost` page that doesn't load | ComfyUI and the browser must be on the same computer. Otherwise copy that address into Suno Sign In's `pasted_callback_url` and run it with `finish with pasted URL`. |
| New code doesn't seem to load after "Restart" | ComfyUI's restart doesn't always restart Python. Close ComfyUI fully and start it again; the startup time in `user/comfyui.log` shows when it really restarted. |
| "This download costs one Suno download credit" | The free mp3 link wasn't there yet, or you asked for `wav`. Turn on `allow_download_credit` to approve one download credit. |
| "Your Suno plan doesn't include this" | The feature (Max Mode, MIDI, Sounds, custom models, uploads, advanced controls) needs a higher suno.com plan. |
| "Model ... isn't on your plan" | Leave `model` empty, or pick one of the labels listed. Run Suno Account to refresh the list. |
| A paid node failed with a network error | Queue it again without changing anything. The same inputs and `run_number` replay the first result for free. |
| A short song stops abruptly | With `duration_seconds` set, Suno cuts the song at that length. Set `duration_strict` to `off`. |
| Running one node runs only that node | The run button on a node (or Run with a node selected) runs just that node. Queue the whole workflow instead. |

## Privacy

The extension talks only to Suno (`api.suno.com`, Suno's sign-in server and the storage links Suno hands out) and, for Mozart nodes, to `api.mozartai.com`. Nothing goes to the extension's authors.

It keeps these files in `ComfyUI/user/suno/` (or `SUNO_EXT_CONFIG_DIR`):

| File | What's in it |
| --- | --- |
| `credentials.json` | Your Suno sign-in tokens and the app registration. Treat it like a password. On Windows it is protected only by your user folder's permissions. |
| `account.json` | The model labels your plan allows. |
| `uploads.json` | A fingerprint of each file you uploaded, with its Suno song id, so the same file isn't uploaded twice. |
| `mozart.json` | Your Mozart API key, if you saved one. |

To remove everything, run Suno Sign In with `sign out`, use Mozart API Key's `remove saved key`, and delete the folder.

## Publishing

See [PUBLISHING.md](PUBLISHING.md) for the Comfy Registry and ComfyUI Manager.

## Development

```bash
python -m pip install -r requirements.txt pytest av numpy
python -m pytest -q
```

## Roadmap

1. Foundation: MCP client, OAuth sign-in and an account node.
2. Simple-mode generation, wait/retrieve, and load audio into ComfyUI `AUDIO`.
3. Custom mode, plus lyrics and style helper nodes based on the Suno lyrics/styles guide.
4. Extend, cover and stems nodes, and Comfy Registry publishing. The Ace Data Cloud backend option comes later.
5. MozartAI backend (REST API with an API key): generate, cover, section edit, stems and MIDI.
6. Suno: credit safety, uploads and your library, free analysis, sounds, speech, mashup, remix, MIDI, voices and custom models, guide helpers. Mozart: spend guard and limit handling, free helper nodes (lyrics, library, cover art, limits), uploads and instrument loops. *(this release)*
7. Later: images and music video (Suno Visuals and Sequences), workspaces and playlists, Ace Data Cloud backend, publishing to the Comfy Registry.
