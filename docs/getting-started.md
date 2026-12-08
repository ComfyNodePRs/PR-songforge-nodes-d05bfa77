# Getting started

This page takes you from nothing to your first song. It takes about five minutes, plus the time Suno or Mozart needs to make the song.

## What you need

- **ComfyUI**, a recent version. SongForge is tested on Windows (portable and desktop builds) and Linux, with Python 3.10 or newer.
- **An account with at least one music service:**
  - **Suno**: a suno.com account. Any plan can sign in; making songs needs credits, and some nodes need a higher plan (see the table in [Credits and cost safety](credits-and-safety.md#which-plan-a-node-needs)).
  - **MozartAI**: either an API key with API credits (for the REST nodes), or a Mozart account on the Creator plan or higher (for the MCP nodes). See [Mozart setup](mozart-setup.md).
- **A browser on the same computer as ComfyUI** for the sign-in. The sign-in page sends you back to `localhost`, which only works on the computer ComfyUI runs on. There is a fallback for remote setups in [Suno sign-in](suno-sign-in.md#comfyui-on-another-computer).

SongForge needs only one extra Python package, `requests`, which ComfyUI already has in most installs.

## Install

The folder name is always `custom_nodes/songforge-nodes`, whichever way you install. That way a later install from the Registry replaces a git install instead of loading the nodes twice.

### Option 1: ComfyUI Manager or the Comfy Registry

> SongForge is not on the Comfy Registry yet. These steps work once the first release is published.

1. In ComfyUI, open **Manager → Custom Nodes Manager**.
2. Search for **SongForge** (Registry id `songforge-nodes`).
3. Click **Install**, then restart ComfyUI fully (see [Restart ComfyUI properly](#restart-comfyui-properly)).

Or with [comfy-cli](https://github.com/Comfy-Org/comfy-cli):

```bash
comfy node install songforge-nodes
```

### Option 2: git

Open a terminal in ComfyUI's `custom_nodes` folder and run:

```bash
git clone https://github.com/KennethEhmsen/songforge-nodes.git
```

Then install the requirements with the Python that runs ComfyUI.

Windows portable build (run from `ComfyUI_windows_portable\ComfyUI\custom_nodes\songforge-nodes`):

```bat
..\..\..\python_embeded\python.exe -m pip install -r requirements.txt
```

Any other install (venv, conda, desktop app): activate ComfyUI's environment first, then:

```bash
python -m pip install -r requirements.txt
```

To update later, run `git pull` in the `songforge-nodes` folder and restart ComfyUI.

### Restart ComfyUI properly

After installing or updating, close ComfyUI completely and start it again. The **Restart** button in some ComfyUI builds reloads the page without restarting Python, so new node code isn't loaded. You can check: ComfyUI writes its startup time to `ComfyUI/user/comfyui.log` and to the console. If that time didn't change, it didn't really restart.

When it worked, **Add Node** has a **Suno** and a **Mozart** category, and the console shows no import errors for `songforge-nodes`.

## Your first Suno song

1. **Sign in.** In ComfyUI's top menu choose **Extensions → Suno → Suno: Sign in**. Your browser opens Suno's approval page. Approve it, and the tab says "Suno is connected to ComfyUI". You only do this once; the sign-in refreshes itself.
   (No menu? Add the **Suno Sign In** node, leave `action` on `sign in`, and queue it.)
2. **Check your account.** Add **Suno Account** and queue it. It shows your plan and credits. This is free.
3. **Open the first example.** Open `example_workflows/suno-01-simple-song.json` (see [Opening the example workflows](examples.md#opening-the-example-workflows)). It has **Suno Generate (Simple)** and two **Suno Load Audio** nodes.
4. **Try a dry run first** (optional, free). Turn on `dry_run` on the Generate node and queue. It shows the estimated price and your credits, and creates nothing.
5. **Make the song.** Turn `dry_run` off, write a description, and queue the whole workflow. Generate costs about 10 credits and makes 2 songs. Load Audio waits until each song is ready, plays it on the node and saves it to `ComfyUI/output/suno/`.

![Suno Generate (Simple) and two Load Audio nodes](images/suno-01-simple-song.png)

To make two *new* songs, change `run_number` on the Generate node. Queuing again with the same inputs and the same `run_number` gives you the same two songs again for free. This protects you from paying twice by accident; see [Credits and cost safety](credits-and-safety.md).

Tip: for cheap test runs, set `duration_seconds` to something short like 20 and `duration_strict` to `off`.

## Your first Mozart song

1. **Add your API key.** Add **Mozart API Key**, paste your key into `api_key`, and queue it. The key is saved to `ComfyUI/user/suno/mozart.json` and the box empties itself, so the key isn't stored in your workflow.
2. **Open** `example_workflows/mozart-01-song.json`. It has API Key, Account, **Mozart Generate** and two **Mozart Load Audio** nodes.
![Mozart API Key, Account, Generate and two Load Audio nodes](images/mozart-01-song.png)

3. Write a `prompt` (and lyrics if you want; empty lyrics means Mozart writes them) and queue. Mozart Generate costs 25 credits for 2 songs. The songs are saved to `ComfyUI/output/mozart/`.

No API key, but a Mozart Creator plan? Use the MCP nodes instead: open `example_workflows/mozart-07-mcp-song.json` and see [Mozart setup](mozart-setup.md#mcp-account-sign-in-plan-credits).

## Where to go next

- [Example workflows](examples.md): extend, cover, stems, uploads, analysis, MIDI, loops.
- [Writing prompts with the helper nodes](prompt-helpers.md): build Custom-mode lyrics and styles.
- [Node reference: Suno](nodes/suno.md) and [Mozart](nodes/mozart.md).
- [Troubleshooting](troubleshooting.md) if anything goes wrong.
