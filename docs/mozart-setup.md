# Mozart setup

SongForge can reach MozartAI (model Hans 2) in two ways. They are separate, and you can set up one or both.

| | REST nodes (category `Mozart`) | MCP nodes (category `Mozart/MCP (plan credits)`) |
| --- | --- | --- |
| How you connect | An **API key** from Mozart's developer page | **Sign in** with your Mozart account in the browser |
| What pays | **API credits** (an API plan or prepaid API credits) | Your Mozart **plan credits** (Creator plan or higher) |
| Nodes | Generate, Cover, Edit Section, Stems, Instrument Loop, MIDI, Master, Lyrics, Cover Art, Library, Song Info, Upload, Limits, Account, Wait, Load Audio, Load Stem | Sign In, MCP Generate, MCP Load Audio, MCP Tool |
| Extra inputs | Everything Mozart's REST API offers | `vocal_gender`, `prompt_strength`, `lyrics_strength`, `creative_variation` (MCP only) |

Rule of thumb: if you pay Mozart for an app plan (Creator, Pro...) and have no API credits, use the MCP nodes. If you have an API plan or API credits, the REST nodes do much more.

Song ids work across both: a song made with MCP Generate can go into the REST nodes (Load Audio, Stems, Cover...) if you also have a key.

## REST: API key

1. Create a key at <https://mozartai.com/developers/account>.
2. In ComfyUI, add **Mozart API Key**. Paste the key into `api_key` and queue the workflow.
3. The node saves the key to `ComfyUI/user/suno/mozart.json` and empties the box right away, so the key is never saved inside a workflow file you might share. From then on, leave the box empty.
4. Add **Mozart Account** and queue it to check: it shows your plan, credits, today's spend and the price of each operation.

**Connect `has_key`.** Connect Mozart API Key's `has_key` output into the paid Mozart nodes. ComfyUI then always runs the key node first. The example workflows are already wired this way.

**Other ways to give the key:**

- The `MOZART_API_KEY` environment variable. It wins over a saved key.
- To delete the saved key, run Mozart API Key with `action` = `remove saved key`.

**API credits are needed.** A key on an account with only an app plan gets `PUBLIC_API_CREDITS_REQUIRED`. Get an API plan or prepaid credits at mozartai.com/developers/pricing, or use the MCP nodes below.

**Set a daily limit.** In Mozart's dashboard you can give each key its own daily credit limit. That's a good hard cap on top of SongForge's own guards (see [Credits and cost safety](credits-and-safety.md)).

## MCP: account sign-in (plan credits)

The MCP nodes use Mozart's MCP server, `https://api.mozartai.com/mcp`, and sign in with OAuth in your browser, the same way as Suno.

1. Add **Mozart Sign In (MCP)**, leave `action` on `sign in`, and queue it.
2. Your browser opens Mozart's approval page. Approve it. Mozart first shows its own "connected" page and after a few seconds sends the browser to SongForge's `localhost` page.
3. The node shows your account and credit balance. Connect its `signed_in` output to the other MCP nodes.

The sign-in is saved to `ComfyUI/user/suno/mozart_mcp.json`, separate from Suno's. `sign out` removes it. The actions, the `pasted_callback_url` fallback for remote setups and the port setting work exactly like [Suno sign-in](suno-sign-in.md).

On Mozart's approval page the app is called **ComfyUI Music Nodes**. That's SongForge: Mozart refuses app names that contain the word "Mozart", so the name is generic on purpose.

![Mozart Sign In (MCP), MCP Generate and two MCP Load Audio nodes](images/mozart-07-mcp-song.png)

**Try it for free.** `example_workflows/mozart-07-mcp-song.json` signs in, then has MCP Generate with `dry_run` on, which only shows the price. **Mozart MCP Tool** calls Mozart's free tools (`whoami`, `get_credit_balance`, `get_limits`, `list_songs`, `get_song`, `estimate_cost` and more), or lists every tool with its inputs. It refuses paid tools.

Mozart doesn't publish the exact inputs of its MCP tools, so the nodes read them from the server each session and send only the arguments a tool accepts. If an input was left out, the node's text says so.

## Mozart's limits

Mozart has daily limits (for example 500 lyrics, 300 cover art images and 300 uploads a day) and per-minute rate limits. **Mozart Limits** shows all of them, how much you've used and when they reset. It's free.

When a limit is hit:

- Short rate limits, a busy project and "too many jobs at once" are retried automatically with the same idempotency key, so a retry never charges twice.
- Daily limits and a key's own credit limit stop the node at once and show when the limit resets.

See [Troubleshooting](troubleshooting.md#mozart-messages) for every message.
