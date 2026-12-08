# Privacy and stored files

## Who SongForge talks to

SongForge only talks to the services you use:

- **Suno**: `api.suno.com` (the MCP server), Suno's sign-in server, and the storage links Suno hands out for audio and images.
- **MozartAI**: `api.mozartai.com` (REST API and MCP server, including sign-in) and the download links Mozart hands out.

Nothing is sent to the authors of SongForge. There is no telemetry and no analytics.

What you send to Suno or Mozart (prompts, lyrics, uploaded audio) is handled under their own terms and privacy policies.

## Files SongForge keeps

All in `ComfyUI/user/suno/`, or the folder set in `SUNO_EXT_CONFIG_DIR`:

| File | What's in it |
| --- | --- |
| `credentials.json` | Your Suno sign-in tokens and SongForge's app registration with Suno. Treat it like a password. |
| `mozart_mcp.json` | Your Mozart MCP sign-in tokens. Treat it like a password. |
| `mozart.json` | Your Mozart API key, if you saved one with Mozart API Key. Treat it like a password. |
| `account.json` | The Suno model labels your plan allows (no secrets). |
| `uploads.json` | A fingerprint of each file you uploaded to Suno, with its song id, so the same file isn't uploaded twice. |

The sign-in and key files are created readable only by your user on Linux and macOS. On Windows they are protected by your user folder's permissions only.

Your songs, stems, MIDI files and subtitles are saved to `ComfyUI/output/suno/` and `ComfyUI/output/mozart/`.

## Workflows don't hold secrets

- Mozart API Key empties its `api_key` box right after saving, so the key isn't saved in a workflow you share.
- The sign-in nodes never put tokens into a workflow or a node output.

Before sharing a workflow, still check text boxes you filled in yourself.

## Removing everything

1. Run **Suno Sign In** with `sign out` and **Mozart Sign In (MCP)** with `sign out`.
2. Run **Mozart API Key** with `remove saved key`.
3. Delete the `ComfyUI/user/suno/` folder.
4. Optionally revoke the app on suno.com and mozartai.com, and delete the API key in Mozart's dashboard.
