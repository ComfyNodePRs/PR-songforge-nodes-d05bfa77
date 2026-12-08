# Publishing to the Comfy Registry (and ComfyUI Manager)

Nodes on the [Comfy Registry](https://registry.comfy.org) show up in ComfyUI Manager automatically.
You only do steps 1-3 once.

1. **Create a publisher.** Sign in at https://registry.comfy.org and create a publisher. The publisher id
   appears after `@` on your profile page. You can't change it later.
2. **Put the id in `pyproject.toml`** under `[tool.comfy]`: `PublisherId = "<your id>"`. Done: it is `nuralistech`.
   Check `name` too: it is the node pack's permanent id on the registry. It must not contain "ComfyUI"
   and it can never be changed after the first publish. It is `songforge-nodes`
   (display name "SongForge"). Keep it: the name covers Suno, Mozart and later backends such as Ace Data.
3. **Create an API key** at https://registry.comfy.org/nodes (pick your publisher, then create a key). On GitHub, add
   it as a repository secret named `REGISTRY_ACCESS_TOKEN` (Settings → Secrets and variables → Actions).
4. **Publish.** Raise `version` in `pyproject.toml` (for example 0.2.0 → 0.2.1) and push to `main`.
   Then start the `Publish to Comfy Registry` workflow by hand from the Actions tab. It does not run on its own
   (see the comment at the top of `.github/workflows/publish_action.yml` to turn that on later).

You can also publish from your own computer: `pip install comfy-cli`, then run `comfy node publish` in this folder.
It asks for the API key.

Files listed in `.comfyignore` (tests, tools, CI files) are left out of the package.
