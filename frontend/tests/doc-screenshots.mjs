// Renders the synthetic panel of doc-screenshots.html in English and French and writes
// the user guide screenshots: node tests/doc-screenshots.mjs [output directory].
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { serveRepository } from "./static-server.mjs";

const output = process.argv[2] ?? new URL("../../docs/screenshots/", import.meta.url).pathname;
// Panel view, screenshot name, image format and, when not the default, viewport width, file
// suffix and viewport height.
const only = process.env.SHOTS?.split(",");
const allShots = [["overview", "panel-overview", "png", 1280, "", 1512], ["sourcedetail", "information-sources", "png", 1280, "", 900], ["infrastructure", "panel-infrastructure", "png"], ["weakpoints", "weak-points", "png", 1280, "", 700], ["impact", "impact", "png", 1280, "", 1000], ["networksedit", "wifi-networks", "png", 1280, "", 760], ["advice", "wifi-advice", "png", 1280, "", 900], ["channels", "wifi-channels", "png", 1280, "", 900], ["paper", "network-file", "png", 820, "", 1000], ["updates", "equipment-updates", "png", 1280, "", 900], ["quality", "network-quality", "png", 1280, "", 1180],
  ["inventory", "inventory", "png"], ["inventorylist", "inventory-list", "png", 1180, "", 700], ["configuration", "configuration", "jpeg"], ["administration", "administration", "jpeg"],
  ["diagram", "panel", "jpeg", 1280], ["explorer", "panel-explorer", "png"], ["journal", "changes", "png"], ["week", "week", "png", 1280, "", 1000], ["life", "equipment-life", "png", 1280, "", 1200],
  ["controls", "network-controls", "png"], ["placement", "waiting-placement", "png"], ["pasted", "client-placement", "png", 948, "", 1180],
  ["comparison", "inventory-report", "png"], ["wifientities", "wifi-sources", "jpeg"], ["discovery", "discovery-settings", "png"], ["providers", "providers", "png"],
  ["radios", "wifi-radios", "png", 1180, "", 1180], ["announcements", "wifi-announcements", "png", 1280, "", 1100], ["ports", "switch-ports", "png", 1280, "", 1000], ["portswindow", "switch-ports-window", "png"], ["pathrate", "path-rate", "png", 1280, "", 1100],
  ["thresholds", "thresholds", "png", 1280, "", 1180], ["alerts", "alerts", "png", 1280, "", 1100], ["effect", "setting-effect", "png", 1280, "", 900], ["bulkeffect", "tracking-selection-effect", "png", 1280, "", 900], ["plan", "address-plan", "png", 1280, "", 1180], ["planwindow", "address-ranges-window", "png"], ["assign", "address-assignment-window", "png"], ["removal", "removal-window", "png", 1280, "", 1000], ["removebranch", "removal-branch-window", "png", 1280, "", 1000], ["uses", "removal-uses", "png", 1280, "", 900], ["known", "known-device", "png", 1280, "", 900], ["joined", "new-device", "png", 1280, "", 900], ["apart", "dissociate", "png", 1280, "", 900], ["sorting", "device-sorting", "png", 1280, "", 800], ["paused", "paused-devices", "png", 1280, "", 700], ["todo", "to-do", "png", 1280, "", 900], ["todowindow", "to-do-window", "png", 1280, "", 900], ["agents", "agents", "png", 1280, "", 1050], ["agentcontrols", "agent-settings", "png", 1280, "", 900], ["agentnetwork", "agent-network", "png", 1280, "", 900], ["agentbroker", "agent-install", "png", 1280, "", 960], ["linkquality", "link-quality", "png", 1280, "", 1000],
  // Lovelace card gallery, cropped to the cards; the dark one is a phone-width diagram.
  ["card", "card", "jpeg", undefined, "", 1120], ["home-card", "home", "jpeg", undefined, "", 1060], ["card-dark", "card", "jpeg", 390, "-dark"], ["diagram-card", "diagram-card", "jpeg"],
  ["compact", "compact", "jpeg"], ["summary", "summary", "jpeg"], ["dashboard", "dashboard", "jpeg"],
  ["constellation", "network-map", "png", 1280, "", 1000], ["explorer-card", "explorer", "png"], ["tree-card", "list", "jpeg"], ["tree-detail", "tree-detail", "jpeg", 1100],
  ["wifi-card", "wifi", "jpeg"], ["conflicts-card", "conflicts", "jpeg"]];
// Card screenshots come from the synthetic card fixture, cropped to the card.
// Fixture view and screenshot name; a third value names the part of the card to crop to, as PNG.
const cardShots = [["filters", "filters"], ["incidents", "incidents"], ["sources", "sources"],
  ["diagnosis", "equipment-diagnostic", "[aria-labelledby='lan-node-details']"]];
// SHOTS=view,view renders only those views.
const shots = only ? allShots.filter(([view]) => only.includes(view)) : allShots;
const profile = await mkdtemp(join(tmpdir(), "ha-network-center-docs-"));
// Served over HTTP so that the panel can load its chart module.
const served = await serveRepository();
const browser = spawn(process.env.CHROME_BIN ?? "google-chrome", [
  "--headless", "--no-first-run", "--disable-gpu", "--disable-background-networking", "--remote-debugging-pipe",
  ...(process.getuid?.() === 0 ? ["--no-sandbox", "--disable-dev-shm-usage"] : []),
  `--user-data-dir=${profile}`, "about:blank",
], { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] });
const [send, receive] = browser.stdio.slice(3);
const pending = new Map();
let sequence = 0, buffer = "", sessionId;
receive.setEncoding("utf8");
receive.on("data", chunk => {
  buffer += chunk;
  const messages = buffer.split("\0");
  buffer = messages.pop();
  for (const message of messages) {
    const { id, result, error } = JSON.parse(message);
    const request = pending.get(id);
    if (!request) continue;
    pending.delete(id);
    if (error) request.reject(new Error(error.message)); else request.resolve(result);
  }
});
const command = (method, params = {}, session = sessionId) => new Promise((resolve, reject) => {
  const id = ++sequence;
  pending.set(id, { resolve, reject });
  send.write(JSON.stringify({ id, method, params, ...(session ? { sessionId: session } : {}) }) + "\0");
});
try {
  const { targetId } = await command("Target.createTarget", { url: "about:blank" });
  ({ sessionId } = await command("Target.attachToTarget", { targetId, flatten: true }));
  await command("Emulation.setDeviceMetricsOverride", { width: 948, height: 834, deviceScaleFactor: 1, mobile: false });
  await command("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" },
    { name: "prefers-reduced-motion", value: "reduce" }] });
  for (const language of ["en", "fr"]) {
    for (const [view, name, format, width = 948, suffix = "", height = 834] of shots) {
      await command("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
      await command("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: suffix === "-dark" ? "dark" : "light" },
        { name: "prefers-reduced-motion", value: "reduce" }] });
      const url = new URL("/frontend/tests/doc-screenshots.html", served.origin);
      url.searchParams.set("language", language);
      url.searchParams.set("shot", view);
      await command("Page.navigate", { url: url.href });
      let state;
      for (let attempt = 0; attempt < 200 && !state; attempt++) {
        await delay(50);
        state = (await command("Runtime.evaluate", { returnByValue: true,
          expression: `document.body?.dataset.shot === ${JSON.stringify(language + ":" + view)} && (document.body.dataset.failure || document.body.dataset.result)` })).result.value;
      }
      if (state !== "passed") throw new Error(`${language} ${view}: ${state || "timed out"}`);
      // Card shots are cropped to the cards the page reports.
      const clip = (await command("Runtime.evaluate", { returnByValue: true, expression: "document.body.dataset.clip || ''" })).result.value;
      const shot = await command("Page.captureScreenshot", { format, ...(format === "jpeg" ? { quality: 86 } : {}),
        ...(clip ? { clip: { ...JSON.parse(clip), scale: 1 } } : {}) });
      const file = join(output, `${name}-${language}${suffix}.${format === "jpeg" ? "jpg" : "png"}`);
      await writeFile(file, Buffer.from(shot.data, "base64"));
      console.log(`Wrote ${file}`);
    }
    for (const [fixture, name, part] of cardShots.filter(([view]) => !only || only.includes(view))) {
      await command("Emulation.setDeviceMetricsOverride", { width: 948, height: part ? 1400 : 834, deviceScaleFactor: 1, mobile: false });
      const url = new URL("/frontend/tests/topology-browser.html", served.origin);
      url.searchParams.set("language", language);
      url.searchParams.set("screenshot", fixture);
      url.searchParams.set("light", "");
      await command("Page.navigate", { url: url.href });
      let card;
      for (let attempt = 0; attempt < 200 && !card; attempt++) {
        await delay(50);
        card = (await command("Runtime.evaluate", { returnByValue: true,
          expression: `location.href === ${JSON.stringify(url.href)} && (document.body?.dataset.failure ||
            (document.body?.dataset.result === "passed" && document.querySelector("network-center-overview-card").getBoundingClientRect().toJSON()))` })).result.value;
      }
      if (!card || typeof card === "string") throw new Error(`${language} ${fixture} card: ${card || "timed out"}`);
      if (part) {
        // One part of the card, such as the record of the selected equipment.
        const box = (await command("Runtime.evaluate", { returnByValue: true,
          expression: `document.querySelector("network-center-overview-card").shadowRoot.querySelector(${JSON.stringify(part)}).getBoundingClientRect().toJSON()` })).result.value;
        const partShot = await command("Page.captureScreenshot", { format: "png",
          clip: { x: box.x, y: box.y, width: box.width, height: box.height, scale: 1 } });
        const partFile = join(output, `${name}-${language}.png`);
        await writeFile(partFile, Buffer.from(partShot.data, "base64"));
        console.log(`Wrote ${partFile}`);
        continue;
      }
      const shot = await command("Page.captureScreenshot", { format: "jpeg", quality: 86,
        clip: { x: card.x, y: card.y, width: card.width, height: Math.min(card.height, 834 - card.y), scale: 1 } });
      const file = join(output, `${name}-${language}.jpg`);
      await writeFile(file, Buffer.from(shot.data, "base64"));
      console.log(`Wrote ${file}`);
    }
  }
} finally {
  await served.close();
  await command("Browser.close", {}, null).catch(() => {});
  await once(browser, "exit").catch(() => {});
  await rm(profile, { recursive: true, force: true });
}
