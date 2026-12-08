# Credits and cost safety

Both Suno and Mozart charge credits the moment a job starts, even if something goes wrong in ComfyUI afterwards. SongForge is built so that you don't pay twice by accident and can see a price before you pay. This page explains the guards and how to use them.

**The short version:**

1. Use `dry_run` to see the price before you spend.
2. Leave `run_number` fixed. Queue again with the same inputs and you get the same result for free (within 24 hours).
3. Change `run_number` when you *want* something new.
4. On Mozart, set `max_credits` as a ceiling.

## run_number and idempotency

Every node that spends credits has a `run_number` input, set to **fixed** by default. (Suno MIDI is the exception: it needs none, because Suno doesn't charge again for a song it has already transcribed.)

SongForge turns the node's inputs plus `run_number` into an *idempotency key* and sends it with the request. The service remembers that key. When the same key comes again, it returns the first result and charges nothing.

What this means for you:

- **Queue the same workflow again → same songs, free.** This also covers a run that failed or that you interrupted after the job had already started.
- **Change `run_number` (or any input) → a new job, new charge.** Either type a new number, or set the control under it to `increment` so it goes up after every run.
- **The free replay lasts 24 hours.** Suno and Mozart both promise it for 24 hours. When you come back to an old workflow on another day, change `run_number` first. If Mozart refuses an old key, the node says so (`PUBLIC_API_IDEMPOTENCY_KEY_REUSED`).

Be careful with `increment` or `randomize`: then every queue is a new paid run.

## Automatic retries

Network problems are retried with the **same** idempotency key, so a retry can never charge twice:

- Suno: a timeout, a lost connection, a server error (5xx) or a rate limit (429) is retried up to 3 times. If Suno says a song isn't ready yet (for example stems right after generating), the call is retried for up to 60 seconds.
- Mozart: rate limits, a busy project, "too many jobs at once" and temporary errors (5xx) are retried. Daily limits stop at once, with the time they reset.

If it still fails, the node says so. Queue again without changing anything.

## dry_run

`dry_run` checks the inputs and shows the price and your credit balance, without creating anything. All nodes after a dry-run node are skipped, so nothing downstream runs either.

- **Suno**: on Generate (Simple and Custom), Extend, Cover, Stems, Mashup, Remix, Sounds, Speech and MIDI. Suno doesn't quote prices in advance, so the dry run uses suno.com's usual prices (table below) and warns when your balance is too low.
- **Mozart**: on every paid node. Mozart prices the exact request for free, so the number is exact.
- **On by default** in Mozart Master and Mozart MCP Generate, and in several example workflows, so opening an example never spends anything until you turn it off.

## max_credits (Mozart)

Every paid Mozart node has `max_credits`. When it's above 0, the node first asks Mozart for the exact price (free) and stops without spending if the price is above `max_credits` or above your balance.

Defaults: Edit Section and Stems (priced by song length) use 100, Instrument Loop uses 66, the other nodes 0 (no check). Set it on Generate and Cover too if you want a ceiling everywhere.

For a hard daily cap, also give your API key a credit limit in Mozart's dashboard.

## Mozart Master: three guards

Mastering replaces a song's audio on Mozart for good and costs 725 credits, so Mozart Master has extra guards:

1. `dry_run` is **on** by default and only shows the price.
2. You must type the price (`725`) into `confirm`.
3. Before mastering, it saves the unmastered song as wav to `ComfyUI/output/mozart/`.

## Other Suno guards

- **Model check.** Suno Account (and any dry run) remembers the model labels your plan allows. A `model` that isn't on the list stops the node before anything is sent. Leave `model` empty for your plan's default.
- **Download credits.** Suno Load Audio uses Suno's free stream file when there is one. A `wav`, or an mp3 before the free link is ready, can cost one download credit. The node stops and asks: turn on `allow_download_credit` to approve.
- **Plain refusals.** Not enough credits, a feature not on your plan, the daily limit or an unknown song give a plain message, not a stack trace.
- **`max_mode`** (Custom, Extend, Cover, Mashup) costs a multiple of the normal price. It's off by default.
- **Short test songs.** `duration_seconds` with `duration_strict` on `auto` or `on` cuts the song hard at that length. Use `off` to let it end naturally.

## Prices

### Suno (estimates, suno.com's usual prices)

| Action | Credits (about) |
| --- | --- |
| Generate (Simple or Custom), Extend, Cover, Mashup, Remix (2 songs per run) | 10 |
| Sounds (2 sounds) | 2 |
| MIDI | 10 (free for Suno Stems stems and repeats) |
| Stems `two` (2 takes) | 10 |
| Stems `twelve` (2 takes) | 50 |
| Speech | not known in advance |
| Max Mode | a multiple of the normal price |
| Wait, Load Audio, Full Song, Library, Analyze, Lyric Timing, Listen, Upload, Voice, Custom Model, Song Info | 0 |
| Load Audio as `wav` or without the free mp3 link | may use 1 download credit; asks first |

### Mozart (REST, exact prices come from Mozart)

| Node | Credits |
| --- | --- |
| Generate | 25 per run (2 songs) |
| Cover | 27 per run |
| Edit Section | 33 per minute of song |
| Stems | about 23 per minute of song |
| Instrument Loop | 33 per started minute of loop (8 bars at 120 BPM = 16 s = 33) |
| MIDI | 16 per run |
| Master | 725 per song |
| Lyrics, Cover Art, Upload, Library, Song Info, Limits, Account, Wait, Load Audio, Load Stem | 0 (with daily limits) |

Mozart refunds failed jobs. MCP Generate uses plan credits; its dry run shows the price.

Prices can change. Mozart Account shows Mozart's current price list; for Suno, check suno.com.

## Which plan a node needs

Signing in and the free nodes work on any plan. Some paid features need a higher plan:

| Feature | Needs |
| --- | --- |
| Suno Sounds | Suno Pro or higher |
| Suno MIDI | Suno Premier |
| Suno Speech, uploads, custom models, Max Mode | the feature on your suno.com plan |
| `exclude`, `vocal_gender`, `weirdness`, `style_influence` (Custom) | Suno's advanced controls on your plan |
| Mozart REST nodes | a Mozart API plan or prepaid API credits |
| Mozart MCP nodes | a Mozart Creator plan or higher |

When a plan doesn't include a feature, the node says "Your Suno plan doesn't include this" and nothing is charged.
