# Suno sign-in

The Suno nodes talk to **Suno's official MCP server** (`https://api.suno.com/mcp`) with your own suno.com account. There is no API key. You approve ComfyUI once on Suno's own page, and SongForge keeps the sign-in fresh by itself.

## Sign in

**From the menu (recommended).** Choose **Extensions → Suno → Suno: Sign in**. A new tab opens Suno's approval page. Approve it; the tab then says "Suno is connected to ComfyUI" and ComfyUI shows a "Signed in" message. The queue is never blocked, so you can keep working.

If a working sign-in is already saved, the menu says "Already signed in" and opens nothing. **Suno: Sign in again** always starts a new login, for example to switch accounts.

**With the node.** Add **Suno Sign In** and queue it with `action` set to:

| `action` | What it does |
| --- | --- |
| `sign in` | Opens the approval page only when no working sign-in is saved. Waits up to `timeout_seconds` (default 180) for you to approve. |
| `sign in again` | Always starts a new login. |
| `status` | Shows whether you're signed in and until when the current token is valid. |
| `finish with pasted URL` | Finishes a login by hand; see [ComfyUI on another computer](#comfyui-on-another-computer). |
| `sign out` | Deletes the saved tokens. |

The approval link is also printed in the ComfyUI console, in case the browser doesn't open (set `open_browser` off to only print it).

While the node waits for you, the ComfyUI queue waits too. That's why the menu is usually nicer.

Connect the node's `signed_in` output to **Suno Account** (or any other node) when you want the sign-in to run first in a workflow.

## After signing in

Queue **Suno Account**. It shows your plan, credits and the models your plan allows, and remembers the model list so the paid nodes can catch a wrong `model` before anything is spent.

You stay signed in. Access tokens expire after a while, and SongForge refreshes them automatically with the saved refresh token. You only need to sign in again if you signed out, revoked the app on suno.com, or deleted the credentials file.

## How it works

For the curious, and for checking it's safe:

1. SongForge registers itself with Suno's sign-in server as a public OAuth app (dynamic client registration). No secret is built in.
2. It opens Suno's authorization page with PKCE (S256), so an intercepted code is useless to anyone else.
3. A tiny listener on `http://localhost:8765/callback` (on both `127.0.0.1` and `::1`) receives the result, then closes.
4. The code is exchanged for tokens, which are saved to `ComfyUI/user/suno/credentials.json`.

Treat `credentials.json` like a password. Don't share it or commit it to git. See [Privacy and stored files](privacy.md).

## Settings

Set these as environment variables before starting ComfyUI. You normally need none of them.

| Variable | Default | What it's for |
| --- | --- | --- |
| `SUNO_OAUTH_PORT` | `8765` | Port for the sign-in callback, if 8765 is already in use. The Mozart MCP sign-in uses the same setting. |
| `SUNO_OAUTH_HOST` | `localhost` | Callback host: `localhost` or `127.0.0.1`. |
| `SUNO_EXT_CONFIG_DIR` | `ComfyUI/user/suno` | Folder for the saved sign-ins, the Mozart key and the upload list. |

On Windows, for one session: `set SUNO_OAUTH_PORT=8766` in the same terminal before starting ComfyUI. For the portable build you can add that line to the top of `run_nvidia_gpu.bat` (or whichever `.bat` you start ComfyUI with).

## ComfyUI on another computer

The sign-in redirects your browser to `localhost`, which means "this computer". If ComfyUI runs on a different machine (a server, a cloud GPU, a VM), the last step lands on a page that doesn't load. You can still finish:

1. Run **Suno Sign In** with `action` = `sign in` and approve in your browser as usual.
2. Your browser ends on an address like `http://localhost:8765/callback?code=...&state=...` that doesn't load. Copy that whole address from the address bar.
3. Paste it into the node's `pasted_callback_url`, set `action` to `finish with pasted URL`, and queue.

The code in that address works only once and only for a few minutes, so do it right away.

## Problems

| What you see | What to do |
| --- | --- |
| "Port 8765 is busy" | Another program uses the port. Set `SUNO_OAUTH_PORT` to a free port (for example 8766) and restart ComfyUI. |
| Suno shows "Redirecting to complete account linking" and nothing happens | Suno has approved; your browser is on its way to `localhost`. Wait a few seconds. If the localhost page doesn't load, see [ComfyUI on another computer](#comfyui-on-another-computer). |
| The approval page doesn't open | A pop-up blocker stopped it. Allow pop-ups for ComfyUI, or copy the link from the console. |
| You can't log in to Suno in the browser that opens | Some accounts (for example Google accounts with Advanced Protection) refuse logins in a browser they don't know. Use the browser you normally use for suno.com: copy the link from the console into it. |
| "Not signed in" after it worked before | The saved sign-in was removed or revoked. Sign in again. |
| Sign-in timed out | You have `timeout_seconds` (default 180) to approve. Run it again, or use the menu, which waits up to 10 minutes. |

More in [Troubleshooting](troubleshooting.md).
