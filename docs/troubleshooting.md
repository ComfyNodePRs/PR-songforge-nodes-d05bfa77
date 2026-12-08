# Troubleshooting

Start here when something doesn't work. Most messages from SongForge say what to do next; this page explains the common ones and the problems that don't show a message.

**Where to look:** the node itself shows its text after a run. The ComfyUI console (the black window, or `ComfyUI/user/comfyui.log`) has more, with lines starting `[Suno]` or `[Mozart]`.

## Install and loading

| Problem | What to do |
| --- | --- |
| No **Suno** or **Mozart** category under Add Node | The pack didn't load. Check the console for an error mentioning `songforge-nodes`. Make sure the folder is `ComfyUI/custom_nodes/songforge-nodes` (with `__init__.py` directly inside), then restart ComfyUI fully. |
| `ModuleNotFoundError: requests` | Install the requirements with the Python that runs ComfyUI; see [Getting started](getting-started.md#option-2-git). |
| New code or a new node doesn't show up after **Restart** | Some ComfyUI builds' Restart button doesn't restart Python. Close ComfyUI completely and start it again. ComfyUI logs its startup time in `user/comfyui.log`; if it didn't change, it didn't restart. |
| The nodes load twice, or "conflicting nodes" | You have two copies, for example an old `ComfyUI_Suno_Extension` folder next to `songforge-nodes`. Remove the old one. |
| A workflow shows red "missing" nodes | The workflow came from a newer SongForge. Update (`git pull` or the Manager), then restart fully. |

## Windows

| Problem | What to do |
| --- | --- |
| Which Python do I use? | Portable build: `python_embeded\python.exe` in the portable folder. Desktop app or venv: activate ComfyUI's environment first. Installing into your system Python does nothing for ComfyUI. |
| Renaming or moving the `songforge-nodes` folder fails with "in use" | Close Explorer windows and terminals that are inside the folder, and ComfyUI itself, then try again. |
| Drag and drop of a workflow file doesn't work | Open the examples from **Templates** in the left sidebar → songforge-nodes, or copy the files from `example_workflows` to `ComfyUI/user/default/workflows/songforge-nodes/` and open them from the Workflows panel (press `W`). |
| `git status` shows every file changed | Line endings only (CRLF). Nothing is really changed; `git config core.autocrlf true` hides it. |
| Setting an environment variable | In the terminal you start ComfyUI from: `set SUNO_OAUTH_PORT=8766`, then start ComfyUI. For the portable build you can put that line at the top of your `run_*.bat` file. |
| The firewall asks about Python at sign-in | That's the short-lived sign-in listener on `localhost`. It only needs local access; you can allow it for private networks or deny outside access. |

## Sign-in

| Problem | What to do |
| --- | --- |
| "Port 8765 is busy, so the sign-in callback can't listen" | Set `SUNO_OAUTH_PORT` to a free port and restart ComfyUI. |
| The browser ends on a `localhost` page that doesn't load | ComfyUI and your browser are on different computers. Copy that address into the sign-in node's `pasted_callback_url` and run it with `finish with pasted URL`. See [Suno sign-in](suno-sign-in.md#comfyui-on-another-computer). |
| Suno shows "Redirecting to complete account linking" | Suno has approved; the browser is going to the `localhost` page. Give it a few seconds. |
| The approval tab doesn't open | Allow pop-ups for ComfyUI, or copy the link from the console. |
| You can't log in to Suno in the tab that opens | Some accounts (for example with Google Advanced Protection) refuse logins in an unfamiliar browser. Copy the link from the console into the browser you normally use for suno.com. |
| Mozart's sign-in page says the app name is invalid | Mozart refuses app names that contain "Mozart". SongForge registers as "ComfyUI Music Nodes" for this reason; if you changed the code, keep "Mozart" out of the name. |
| Mozart shows "connected" and then nothing | Mozart shows its own page first and redirects to the `localhost` page after a few seconds. Wait. |
| "Not signed in" although it worked before | The sign-in was removed or revoked on the website. Sign in again. |

## Running workflows

| Problem | What to do |
| --- | --- |
| Only one node runs | The run button on a node (or Run with a node selected) runs just that node and what it needs. Queue the whole workflow instead. |
| Nothing after Generate runs | `dry_run` is on. A dry run skips the nodes after it on purpose. Turn it off to create the songs. |
| I got the same songs again | That's the credit protection: same inputs and same `run_number` replay the first result for free. Change `run_number` for new songs. |
| A paid node failed with a network error | Queue again without changing anything. The same `run_number` replays the first job without a second charge. |
| "Songs not ready after N s" | Suno is slow right now. Run the node again to keep waiting; nothing is charged twice. |
| A short song stops abruptly | With `duration_seconds` set, Suno cuts the song at that length. Set `duration_strict` to `off`. |
| "This download costs one Suno download credit" | The free mp3 link wasn't ready, or you asked for `wav`. Wait and run again, or turn on `allow_download_credit` to approve one credit. |
| `File not found` on an upload node | `file_path` is relative to `ComfyUI/input/`. Put the file there or give a full path. |
| A Suno stem split comes back `partial` | Some stems failed. Suno Pick Stem skips them; pick the other take. |
| Mozart Stems has no `vocals` for an instrumental | Mozart leaves out silent stems. Mozart Load Stem with `if_missing` = `skip` handles that. |

## Suno messages

| Message | What it means and what to do |
| --- | --- |
| "Not enough Suno credits for this" | Check Suno Account, or get more credits on suno.com. Nothing was charged. |
| "Your Suno plan doesn't include this" | The feature (Max Mode, MIDI, Sounds, Speech, uploads, custom models, advanced controls) needs a higher plan. See [Which plan a node needs](credits-and-safety.md#which-plan-a-node-needs). |
| "Suno's daily limit for this is used up" | It resets at midnight UTC. Suno Listen, for example, allows 200 questions a day. |
| "Model ... isn't on your plan. Allowed: ..." | Leave `model` empty, or pick one of the listed labels. Run Suno Account to refresh the list. |
| "Use either model or custom_model_id, not both" | Leave `model` empty when you connect a custom model. |
| "Exclude only works together with a style" | Add a style, or clear exclude. |
| "Max Mode needs lyrics or a style" | Max Mode doesn't work with a description alone; use Generate (Custom). |
| "A MIDI score needs model v6-wild" | Leave `model` empty, or set it to v6-wild, when `midi_upload_id` is connected. |
| "Suno can't find that song, or it failed to generate" | The song id is wrong or the song failed on Suno. Pick another song. |
| "Suno has no word timings for this song" | Usually an uploaded song. Lyric Timing only works on songs Suno made. |

## Mozart messages

| Message or code | What it means | What to do |
| --- | --- | --- |
| `PUBLIC_API_CREDITS_REQUIRED` | The REST API needs an API plan or prepaid API credits. | Get an API plan or credits at mozartai.com/developers/pricing, or use the MCP nodes with your plan credits. |
| `INSUFFICIENT_CREDITS` | Not enough credits. Nothing was started. | Check Mozart Account; top up. |
| `PUBLIC_API_KEY_INVALID`, `_EXPIRED`, `_REVOKED` | The key doesn't work. | Create a new key and save it with Mozart API Key. |
| `limit_reached`, `PUBLIC_API_DAILY_LIMIT_REACHED` | A daily limit is used up. | The node shows when it resets. Mozart Limits lists them all. |
| `PUBLIC_API_KEY_CREDIT_LIMIT_REACHED` | The key's own daily credit limit is reached. | Raise it in Mozart's dashboard, or wait for the reset. |
| `PUBLIC_API_IDEMPOTENCY_KEY_REUSED` | This `run_number` was used before with other inputs, or over 24 hours ago. | Change `run_number`. |
| `PUBLIC_API_PROJECT_SONG_LIMIT_REACHED` | The project is full (100 songs). | Clear `project_id` to use a new project. |
| `content_refused` (422), `GENERATION_INPUT_NAMES_REAL_ARTIST` | The prompt or lyrics name a real artist or song, or match an existing song. | Describe the sound instead. |
| `GENERATION_INPUT_NOT_SUPPORTED_BY_MODEL` | The model doesn't take that input (hans-2 picks its own length). | SongForge already leaves `duration_seconds` out for hans-2; remove other unsupported inputs. |
| `... would cost N credits, more than max_credits` | The spend guard stopped the node. Nothing was spent. | Raise `max_credits` if the price is fine. |
| `needs a song from your Mozart library, not an uploaded file` | Stems, Load Audio, Song Info and Cover Art only work on library songs. | Cover, Edit Section and MIDI take uploads. |
| `A cover of an uploaded file needs lyrics, or instrumental turned on` | Mozart can't reuse the words of an uploaded file. | Add lyrics, or turn on `instrumental`. |
| flac or m4a falls back to wav | Mozart serves flac and m4a only for mastered songs. | Use mp3 or wav, or master the song first. |

## Still stuck?

Open an issue at <https://github.com/KennethEhmsen/songforge-nodes/issues> with:

- what you did and what you expected,
- the node's text and the `[Suno]` / `[Mozart]` lines from the console,
- your ComfyUI version and operating system.

Never paste `credentials.json`, `mozart.json`, `mozart_mcp.json`, an API key or a full sign-in URL into an issue.
