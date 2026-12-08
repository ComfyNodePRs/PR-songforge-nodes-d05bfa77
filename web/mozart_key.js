// Keeps the Mozart API key out of saved workflows: after "Mozart API Key" has saved a pasted key
// (server side, in user/suno/mozart.json), empty its api_key box.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

function findNode(id) {
  const raw = String(id ?? "");
  const last = raw.includes(":") ? raw.split(":").pop() : raw; // subgraph ids look like "5:3"
  return app.graph?.getNodeById?.(Number(last)) ?? app.graph?.getNodeById?.(raw) ?? null;
}

function clearKey(node) {
  const w = node?.widgets?.find((x) => x.name === "api_key");
  if (!w || !w.value) return;
  w.value = "";
  w.callback?.("");
  node.setDirtyCanvas?.(true, true);
  app.graph?.setDirtyCanvas?.(true, true);
}

app.registerExtension({
  name: "suno.mozart.apiKey",
  setup() {
    api.addEventListener("executed", ({ detail }) => {
      if (!detail?.output?.clear_api_key?.[0]) return;
      const node = findNode(detail.display_node ?? detail.node);
      if (node?.comfyClass === "MozartApiKey" || node?.type === "MozartApiKey") clearKey(node);
    });
  },
  nodeCreated(node) {
    if (node?.comfyClass !== "MozartApiKey") return;
    const w = node.widgets?.find((x) => x.name === "api_key");
    // Hide the key while typing where the frontend exposes the input element.
    if (w?.inputEl && "type" in w.inputEl) w.inputEl.type = "password";
  },
});
