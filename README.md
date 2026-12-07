# ComfyUI Suno Extension

ComfyUI nodes that connect to **Suno's official MCP server** (`https://api.suno.com/mcp`) with your own Suno account. You sign in through Suno's OAuth page once. You don't need an API key, and the tokens refresh automatically.

> Status: **step 3 of 4**. Sign-in, account check, Simple and Custom song generation into ComfyUI audio, and lyrics/style helper nodes.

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

## Development

```bash
python -m pip install -r requirements.txt pytest
python -m pytest -q
```

## Roadmap

1. Foundation: MCP client, OAuth sign-in and an account node.
2. Simple-mode generation, wait/retrieve, and load audio into ComfyUI `AUDIO`.
3. Custom mode, plus lyrics and style helper nodes based on the Suno lyrics/styles guide. *(this release)*
4. An Ace Data Cloud backend option, extend/cover/stems nodes, and Comfy Registry and Manager publishing.
