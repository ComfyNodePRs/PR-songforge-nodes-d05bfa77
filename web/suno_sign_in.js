// "Suno: Sign in" in the Extensions menu: signs in without running a node, so the queue stays free.
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

function toast(severity, summary, detail) {
  try {
    app.extensionManager?.toast?.add?.({ severity, summary, detail, life: 6000 });
  } catch (_) { /* older frontends */ }
  console.log(`[Suno] ${summary}: ${detail ?? ""}`);
}

async function signIn(force) {
  const tab = window.open("", "_blank"); // open now, before the await, so pop-up blockers allow it
  const res = await api.fetchApi("/suno/sign_in", { method: "POST", body: JSON.stringify({ force }) });
  const data = await res.json();
  if (data.signed_in) { tab?.close(); toast("success", "Suno", "Already signed in."); return; }
  if (!data.auth_url) { tab?.close(); toast("error", "Suno sign-in", data.error ?? "Could not start."); return; }
  if (tab) tab.location.href = data.auth_url; else window.open(data.auth_url, "_blank");
  toast("info", "Suno sign-in", "Approve in the new tab, then come back.");
  for (let i = 0; i < 200; i++) {
    await new Promise((r) => setTimeout(r, 3000));
    const st = await (await api.fetchApi("/suno/status")).json();
    if (!st.sign_in_running) {
      if (st.signed_in && !st.last_error) toast("success", "Suno", "Signed in.");
      else toast("error", "Suno sign-in", st.last_error ?? "Did not complete.");
      return;
    }
  }
}

app.registerExtension({
  name: "suno.signIn",
  commands: [
    { id: "suno.signIn", label: "Suno: Sign in", function: () => signIn(false) },
    { id: "suno.signInAgain", label: "Suno: Sign in again", function: () => signIn(true) },
  ],
  menuCommands: [{ path: ["Extensions", "Suno"], commands: ["suno.signIn", "suno.signInAgain"] }],
});
