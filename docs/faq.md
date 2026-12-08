# FAQ

**Is this an official Suno or MozartAI product?**
No. SongForge is an independent node pack. It uses Suno's official MCP server and MozartAI's public developer API with your own account.

**Do I need a Suno API key?**
No. Suno has no public API key; SongForge signs in with your suno.com account through Suno's own approval page (OAuth). See [Suno sign-in](suno-sign-in.md).

**Do I need both Suno and Mozart?**
No. Use either one, or both. The nodes for a service you don't use simply stay unused.

**Does it cost anything?**
SongForge is free and open source (MIT). Making music uses your credits on Suno or Mozart. Many nodes are free: sign-in, account, library, song info, analysis, lyric timing, uploads, the prompt helpers and loading audio. See [Credits and cost safety](credits-and-safety.md).

**Why did I get the same songs again?**
Because `run_number` and the inputs didn't change. That replays your earlier result for free, so a re-run or a crash never charges twice. Change `run_number` for new songs.

**Why does Generate make two songs?**
Suno and Mozart both make two takes per request, for the price of one request. Load Audio's `song` input picks 1 or 2.

**Can I see the price before paying?**
Yes. Turn on `dry_run`. Mozart shows the exact price; Suno doesn't quote prices, so SongForge shows suno.com's usual price.

**Where are my songs saved?**
In `ComfyUI/output/suno/` and `ComfyUI/output/mozart/`, named after the song title and run. They also stay in your library on suno.com or mozartai.com.

**Can I use songs I already made on suno.com?**
Yes. **Suno Library** lists, searches and picks your songs, for free. Connect it to Load Audio, Extend, Cover, Stems or the analysis nodes. Mozart has **Mozart Library** for the same.

**Can I use my own audio?**
Yes. **Suno Upload Audio** and **Mozart Upload** take ComfyUI audio or a file from `ComfyUI/input/`. Then cover it, extend it (Suno), edit a section (Mozart) or turn it into MIDI.

**Does it work if ComfyUI runs on another computer or in the cloud?**
Everything works, but the browser sign-in needs one extra step, because it returns to `localhost`. See [ComfyUI on another computer](suno-sign-in.md#comfyui-on-another-computer). The Mozart REST nodes need no sign-in, only the key.

**Which ComfyUI versions are supported?**
Recent ComfyUI versions with the new frontend. SongForge uses ComfyUI's standard `AUDIO` and `IMAGE` types and needs Python 3.10 or newer.

**Can I use the songs commercially?**
That depends on your Suno or Mozart plan and their terms, not on SongForge. Check the service's terms for your plan.

**What about Ace Data Cloud?**
An Ace Data Cloud backend is planned for a later release. It's not in this version.

**What about images and video?**
Suno's visuals and music video tools aren't wrapped yet. Song cover images are: Suno Song Info outputs the cover as an `IMAGE`, and Mozart Cover Art makes or loads a cover.

**I found a bug or want a feature.**
Open an issue at <https://github.com/KennethEhmsen/songforge-nodes/issues>. See [Troubleshooting](troubleshooting.md#still-stuck) for what to include.
