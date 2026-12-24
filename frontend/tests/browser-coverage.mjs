import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { serveRepository } from "./static-server.mjs";
import { REFERENCE_PLATFORM, compareSignature } from "./visual-reference.mjs";

const args = process.argv.slice(2);
const reportDir = args.find((argument) => !argument.startsWith("--")) ?? "dist/browser";
const updateBaselines = args.includes("--update-visual-baselines");
const baselineFile = new URL("visual-baselines.json", import.meta.url);
const baselines = JSON.parse(await readFile(baselineFile, "utf8"));
const redrawGuard = await readFile(new URL("redraw-guard.js", import.meta.url), "utf8");
const platformBaselines = baselines[process.platform] ?? {};
const profile = await mkdtemp(join(tmpdir(), "ha-network-center-chrome-"));
const browser = spawn(process.env.CHROME_BIN ?? "google-chrome", [
  "--headless", "--no-first-run", "--disable-gpu", "--disable-background-networking",
  "--remote-debugging-pipe",
  // Container CI jobs run as root, where Chrome only starts without its sandbox,
  // and their small /dev/shm makes renderers stall: use temporary files instead.
  ...(process.getuid?.() === 0 ? ["--no-sandbox", "--disable-dev-shm-usage"] : []),
  `--user-data-dir=${profile}`, "about:blank",
], { stdio: ["ignore", "ignore", "pipe", "pipe", "pipe"] });
const exit = once(browser, "exit");
exit.catch(() => {});
let stderr = "";
let closeBrowser;
browser.stderr.on("data", (chunk) => { stderr = (stderr + chunk).slice(-3000); });

async function untilReady(read, description, limit = 10_000) {
  // About ten seconds by default; a caller whose page runs longer passes its own limit.
  for (let attempt = 0; attempt < limit / 50; attempt++) {
    const result = await read();
    if (result) return result;
    await delay(50);
  }
  throw new Error(`Timed out waiting for ${description}`);
}

try {
  await mkdir(reportDir, { recursive: true });
  let sequence = 0;
  let sessionId;
  let buffer = "";
  const [send, receive] = browser.stdio.slice(3);
  const pending = new Map();
  const rejectPending = (error) => {
    for (const { reject, timeout } of pending.values()) {
      clearTimeout(timeout);
      reject(error);
    }
    pending.clear();
  };
  browser.once("error", rejectPending);
  browser.once("exit", (code, signal) => rejectPending(new Error(`Chrome exited (${code ?? signal})`)));
  send.on("error", rejectPending);
  receive.on("error", rejectPending);
  receive.setEncoding("utf8");
  receive.on("data", (chunk) => {
    buffer += chunk;
    const messages = buffer.split("\0");
    buffer = messages.pop();
    for (const message of messages) {
      const { id, result, error } = JSON.parse(message);
      const request = pending.get(id);
      if (!request) continue;
      pending.delete(id);
      clearTimeout(request.timeout);
      if (error) request.reject(new Error(error.message));
      else request.resolve(result);
    }
  });
  const command = (method, params = {}, targetSession = sessionId) => new Promise((resolve, reject) => {
    const id = ++sequence;
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(new Error(`Chrome did not respond to ${method}`));
    }, 20000);
    pending.set(id, { resolve, reject, timeout });
    send.write(JSON.stringify({ id, method, params, ...(targetSession ? { sessionId: targetSession } : {}) }) + "\0");
  });
  closeBrowser = () => command("Browser.close", {}, null);
  const { targetId } = await command("Target.createTarget", { url: "about:blank" });
  ({ sessionId } = await command("Target.attachToTarget", { targetId, flatten: true }));
  await command("Profiler.enable");
  await command("Profiler.startPreciseCoverage", { detailed: true, callCount: true });

  const reports = [];
  const visuals = {};
  const visualIssues = [];
  // The fixtures this platform has no reference for, when it is not the reference platform.
  const unreferenced = [];
  // Screenshot the page, keep the picture with the report and compare the part `area`
  // frames (a card, or the window) with its reference: its height and a coarse sample of
  // its colours, which holds across Chrome hosts and catches a screen drawn differently.
  async function visualSignature(fixture, area) {
    const screenshot = await command("Page.captureScreenshot", { format: "png" });
    await writeFile(join(reportDir, `${fixture}.png`), Buffer.from(screenshot.data, "base64"));
    const sampled = await command("Runtime.evaluate", {
      expression: `(async () => {
        const image = new Image();
        image.src = "data:image/png;base64,${screenshot.data}";
        await image.decode();
        const canvas = document.createElement("canvas");
        canvas.width = 10;
        canvas.height = 8;
        const context = canvas.getContext("2d", { willReadFrequently: true });
        const card = ${JSON.stringify(area)};
        context.drawImage(image, card.x, card.y, card.width, Math.min(card.height, innerHeight - card.y),
          0, 0, canvas.width, canvas.height);
        const rgba = context.getImageData(0, 0, canvas.width, canvas.height).data;
        return Array.from(rgba.filter((_, index) => index % 4 !== 3));
      })()`,
      returnByValue: true,
      awaitPromise: true,
    });
    const signature = { height: Math.round(area.height), rgb: sampled.result.value };
    assert.equal(signature.rgb?.length, 240, `${fixture} has no visual signature`);
    visuals[fixture] = signature;
    if (updateBaselines) return;
    // Linux is the reference platform: elsewhere a fixture without a reference is named, not failed.
    const verdict = compareSignature(fixture, signature, platformBaselines[fixture], process.platform);
    visualIssues.push(...verdict.issues);
    if (verdict.unreferenced) unreferenced.push(fixture);
  }
  for (const [language, width, scheme] of [["en", 1050, "light"], ["fr", 390, "dark"]]) {
    await command("Emulation.setDeviceMetricsOverride", { width, height: 780, deviceScaleFactor: 1, mobile: false });
    await command("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: scheme }] });
    for (const view of ["interactions", "filters", "diagram", "incidents", "sources"]) {
      const url = new URL("topology-browser.html", import.meta.url);
      url.searchParams.set("language", language);
      if (view !== "interactions") url.searchParams.set("screenshot", view);
      const navigation = await command("Page.navigate", { url: url.href });
      assert.ok(!navigation.errorText, `${navigation.errorText} loading ${url.pathname}\n${stderr.trim()}`);
      const result = await untilReady(async () => {
        const evaluation = await command("Runtime.evaluate", {
          expression: `location.href.startsWith(${JSON.stringify(url.href)}) && document.body &&
            (document.body.dataset.failure || (document.body.dataset.result &&
            { result: document.body.dataset.result, width: innerWidth, content: document.body.scrollWidth,
              card: document.querySelector("network-center-overview-card").getBoundingClientRect().toJSON() }))`,
          returnByValue: true,
        });
        return evaluation.result.value;
      // The interactions fixture runs every scenario in one page, timed reconnections
      // included: about thirty seconds on two cores, so it gets a wider limit.
      }, `${language} ${view} fixture`, view === "interactions" ? 90_000 : 10_000);
      assert.equal(result.result, "passed", `${language} ${view}: ${result}`);
      if (view === "interactions") {
        // Full screen needs a user gesture, which only the debugging protocol can give the
        // page: a card shown full screen stands on the dashboard background, else on the
        // theme's primary background, never on the browser's black backdrop.
        const full = await command("Runtime.evaluate", {
          userGesture: true, awaitPromise: true, returnByValue: true,
          expression: `(async () => {
            const card = document.createElement("network-center-diagram-card");
            card.setConfig({ fullscreen: true });
            document.body.append(card);
            const root = document.documentElement.style;
            root.setProperty("--primary-background-color", "rgb(7, 8, 9)");
            root.setProperty("--lovelace-background", "rgb(4, 5, 6)");
            await card.requestFullscreen();
            const shown = card.matches(":fullscreen");
            const dashboard = getComputedStyle(card).backgroundColor;
            root.removeProperty("--lovelace-background");
            const theme = getComputedStyle(card).backgroundColor;
            await document.exitFullscreen();
            root.removeProperty("--primary-background-color");
            card.remove();
            return [shown, dashboard, theme].join("|");
          })()`,
        });
        assert.equal(full.result.value, "true|rgb(4, 5, 6)|rgb(7, 8, 9)", `${language} full screen background: ${JSON.stringify(full)}`);
      }
      assert.equal(result.width, width);
      assert.ok(result.content <= width, `${language} ${view} exceeds the ${width}px viewport`);

      const coverage = await command("Profiler.takePreciseCoverage");
      const readers = coverage.result.filter((script) => script.url.endsWith("/frontend/ha_network_center.js"));
      assert.equal(readers.length, 1, `${language} ${view} must load the frontend bundle once`);
      reports.push({ language, view, width, functions: readers[0].functions });
      if (view !== "interactions") await visualSignature(`${view}-${language}`, result.card);
    }
  }

  for (const width of [1050,360,390]) {
    const url = new URL("topology-browser.html", import.meta.url);
    url.search = `?language=fr&screenshot=panel-tasks&width=${width}`;
    await command("Emulation.setDeviceMetricsOverride",{width,height:800,deviceScaleFactor:1,mobile:false});
    await command("Page.navigate",{url:url.href});
    const result = await untilReady(async ()=>(await command("Runtime.evaluate",{
      expression:`location.href.startsWith(${JSON.stringify(url.href)}) && (document.body?.dataset.failure || document.body?.dataset.result)`,
      returnByValue:true})).result.value,"administration, configuration and journal");
    assert.equal(result,"passed",`Panel tasks at ${width}px: ${result}`);
    if (width === 1050) {
      // The guard walks every tab of the panel and takes longer than one command may: it
      // runs in the page and leaves its answer there.
      await command("Runtime.evaluate",{expression:`window.redrawGrowth = undefined;\n${redrawGuard}
        .then(grown => { window.redrawGrowth = JSON.stringify(grown); }, error => { window.redrawGrowth = JSON.stringify([String(error)]); }); true`});
      let redrawn;
      for (let attempt = 0; attempt < 480 && redrawn === undefined; attempt++) {
        await delay(250);
        redrawn = (await command("Runtime.evaluate",{expression:"window.redrawGrowth",returnByValue:true})).result.value;
      }
      assert.equal(redrawn,"[]",`Elements pile up when the panel is drawn again: ${redrawn}`);
      console.log("Panel views keep their element count when drawn again");
    }
    for (const view of ["inventory","discovery","changes"]) {
      url.search = `?language=fr&screenshot=${view}&width=${width}`;
      await command("Page.navigate",{url:url.href});
      const visible = await untilReady(async () => (await command("Runtime.evaluate", {
        expression:`location.href.startsWith(${JSON.stringify(url.href)}) && (document.body?.dataset.failure ||
          (document.body?.dataset.result && document.querySelector("ha-network-center-panel")?.clientHeight))`,
        returnByValue:true})).result.value, `${view} screenshot at ${width}px`);
      assert.ok(visible >= 700, `${view} panel height at ${width}px: ${visible}`);
      const shot = await command("Page.captureScreenshot",{format:"png"});
      await writeFile(join(reportDir,`${view}-${width}.png`),Buffer.from(shot.data,"base64"));
    }
    console.log(`Read-only panel journeys passed at ${width}px`);
  }

  for (const [width, language, panel] of [[1050,"en"],[360,"fr"],[390,"fr"],[1050,"en",true],[390,"fr",true],[1050,"en","map"],[390,"fr","map"],[1050,"en","diagram"],[390,"fr","diagram"]]) {
    await command("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:false});
    await command("Emulation.setEmulatedMedia",{features:[
      {name:"prefers-reduced-motion",value:width===360 ? "reduce" : "no-preference"},
      {name:"prefers-color-scheme",value:language==="fr" ? "dark" : "light"}]});
    const url = new URL("explorer-browser.html",import.meta.url);
    url.searchParams.set("language",language);
    if (panel) url.searchParams.set("panel",typeof panel==="string" ? panel : "1");
    await command("Page.navigate",{url:url.href});
    const result = await untilReady(async () => (await command("Runtime.evaluate",{
      expression:`location.href.startsWith(${JSON.stringify(url.href)}) && (document.body?.dataset.failure || document.body?.dataset.result)`,
      returnByValue:true})).result.value,"explorer navigation");
    assert.equal(result,"passed",`Explorer at ${width}px: ${result}`);
    const shot = await command("Page.captureScreenshot",{format:"png"});
    await writeFile(join(reportDir,`${panel==="diagram" ? "diagram-card" : panel==="map" ? "network-map" : panel ? "panel" : "explorer"}-${width}.png`),Buffer.from(shot.data,"base64"));
    if (panel === "map" && width === 390) {
      const view = 'document.querySelector("ha-network-center-panel").shadowRoot.querySelector("network-center-constellation-card").shadowRoot.querySelector(".constellation-view")';
      const read = async expression => (await command("Runtime.evaluate",{expression,returnByValue:true})).result.value;
      const {x,y} = await read(`(() => {const v=${view};v.scrollTop=0;const b=v.getBoundingClientRect();return {x:b.left+b.width/2,y:b.top+b.height/2}})()`);
      await command("Input.dispatchMouseEvent",{type:"mousePressed",x,y,button:"middle",buttons:4,clickCount:1});
      await command("Input.dispatchMouseEvent",{type:"mouseMoved",x,y:y-50,button:"middle",buttons:4});
      await command("Input.dispatchMouseEvent",{type:"mouseReleased",x,y:y-50,button:"middle",buttons:0});
      assert.ok(await read(view + ".scrollTop") >= 40,"middle-button drag should pan the constellation");
    }
    const coverage = await command("Profiler.takePreciseCoverage");
    const script = coverage.result.find(s=>s.url.endsWith("/frontend/ha_network_center.js"));
    reports.push({language,view:"explorer",width,functions:script.functions});
  }

  // Served over HTTP, the Quality tab loads its ECharts module and draws with it.
  const served = await serveRepository();
  try {
    await command("Emulation.setDeviceMetricsOverride",{width:1050,height:780,deviceScaleFactor:1,mobile:false});
    for (const language of ["en","fr"]) {
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language",language);
      url.searchParams.set("shot","quality");
      url.searchParams.set("check","charts");
      await command("Page.navigate",{url:url.href});
      // The charts module is the largest script the page loads: it is given more time, and a page
      // that never answers says where it stands (address, readiness, the module's response).
      const result = await untilReady(async () => (await command("Runtime.evaluate",{
        expression:`location.href.startsWith(${JSON.stringify(url.href)}) && (document.body?.dataset.failure || document.body?.dataset.result)`,
        returnByValue:true})).result.value,"quality charts",30_000).catch(async error => {
        const state = (await command("Runtime.evaluate",{returnByValue:true,expression:`JSON.stringify({href:location.href,
          ready:document.readyState,shot:document.body?.dataset.shot ?? null,
          scripts:performance.getEntriesByType("resource").filter(entry=>/\.js(\?|$)/.test(entry.name))
            .map(entry=>entry.name.split("/").pop()+":"+(entry.responseStatus ?? "?"))})`})).result.value;
        throw new Error(`${error.message}: ${state}`);
      });
      assert.equal(result,"passed",`Quality charts (${language}): ${result}`);
    }
    // The panel loads the reader's language before it draws, and no other language.
    for (const language of ["en","fr","it","pt-BR","uk"]) {
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language",language);
      url.searchParams.set("shot","overview");
      url.searchParams.set("check","catalog");
      await command("Page.navigate",{url:url.href});
      const result = await untilReady(async () => (await command("Runtime.evaluate",{
        expression:`location.href.startsWith(${JSON.stringify(url.href)}) && (document.body?.dataset.failure || document.body?.dataset.result)`,
        returnByValue:true})).result.value,"language loading");
      assert.equal(result,"passed",`Language loaded on demand (${language}): ${result}`);
    }
    // The record of an equipment opens the tracking window over the Network view.
    for (const language of ["en","fr"]) {
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language",language);
      url.searchParams.set("shot","explorer");
      url.searchParams.set("check","tracking");
      await command("Page.navigate",{url:url.href});
      const result = await untilReady(async () => (await command("Runtime.evaluate",{
        expression:`location.href.startsWith(${JSON.stringify(url.href)}) && (document.body?.dataset.failure || document.body?.dataset.result)`,
        returnByValue:true})).result.value,"tracking window");
      assert.equal(result,"passed",`Tracking window from a record (${language}): ${result}`);
    }
    // The alerts from what is to do about them to the record of an equipment, then the answers
    // about a new device that is probably one already known, and those about the access points a
    // router names, wide and at phone width.
    for (const [language,width,shot,check] of [["en",1050,"administration","alerting"],["fr",390,"administration","alerting"],["en",390,"known","answers"],["fr",1050,"known","answers"],
      ["en",1050,"accesspoint","answers"],["fr",390,"accesspoint","answers"]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:false});
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language",language);
      url.searchParams.set("shot",shot);
      url.searchParams.set("check",check);
      await command("Page.navigate",{url:url.href});
      const result = await untilReady(async () => (await command("Runtime.evaluate",{
        expression:`document.body?.dataset.shot === ${JSON.stringify(language + ":" + shot)} && (document.body.dataset.failure || document.body.dataset.result)`,
        returnByValue:true})).result.value,"alerts and known devices",60_000);
      assert.equal(result,"passed",`Alerts and known devices (${shot}, ${language}, ${width} px): ${result}`);
    }
    // A list that scrolls inside its view keeps its place when a device is chosen and when the
    // network changes, on a window short enough for it to scroll.
    for (const [language,shot] of [["fr","infrastructure"],["en","overview"]]) {
      await command("Emulation.setDeviceMetricsOverride",{width:1300,height:520,deviceScaleFactor:1,mobile:false});
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language",language);
      url.searchParams.set("shot",shot);
      url.searchParams.set("check","place");
      await command("Page.navigate",{url:url.href});
      const result = await untilReady(async () => (await command("Runtime.evaluate",{
        expression:`document.body?.dataset.shot === ${JSON.stringify(language + ":" + shot)} && (document.body.dataset.failure || document.body.dataset.result)`,
        returnByValue:true})).result.value,"place of a list",60_000);
      assert.equal(result,"passed",`Place kept in ${shot} (${language}): ${result}`);
    }
    // A click inside a tab never leaves it: every command of each tab is clicked, with the
    // commands of the windows it opens, at desktop and at phone width.
    const tabs = ["overview","infrastructure","explorer","diagram","wifi","quality","incidents","journal","inventory","administration","configuration"];
    for (const [width,language] of [[1050,"fr"],[390,"en"]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:false});
      for (const tab of tabs) {
        const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
        url.searchParams.set("language",language);
        url.searchParams.set("shot",tab);
        url.searchParams.set("check","noexit");
        await command("Page.navigate",{url:url.href});
        const result = await untilReady(async () => (await command("Runtime.evaluate",{
          expression:`document.body?.dataset.shot === ${JSON.stringify(language + ":" + tab)} && (document.body.dataset.failure || document.body.dataset.result)`,
          returnByValue:true})).result.value,"tab exits",120_000);
        assert.equal(result,"passed",`Commands of the ${tab} tab (${language}, ${width} px): ${result}`);
      }
    }
    // At phone width every tab, and each window and screen of the declarations, holds in
    // the window: nothing beyond its right edge, no word cut in two, no target under 24 px,
    // no text under 4.5:1 against what stands behind it.
    const screens = ["overview","infrastructure","wifi","quality","incidents","journal","inventory","administration","configuration",
      "supervision","alerts","thresholds","wifitab","linkquality","ports","portswindow","pathrate","radios","announcements","providers","plan","planwindow","assign","planfindings",
      "wifientities","effect","bulkeffect","linkquestion","accesspoint","pasted","removal","removebranch","uses","known","joined",
      // The Lovelace cards shown alone, whose text the panel's screens do not cover (the
      // constellation for its contrast, its stage and targets having their own check below).
      "card","diagram-card","tree-card","explorer-card","wifi-card","conflicts-card","summary","constellation"];
    // One width in the light theme and the other in the dark one, so the contrast of text is
    // checked in both themes; then the narrowest width again with times in 12 hours, as a
    // profile may ask, where they are the longest.
    for (const [width,language,scheme,hours] of [[360,"fr","light","language"],[390,"en","dark","language"],[360,"fr","light","12"]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:false});
      await command("Emulation.setEmulatedMedia",{features:[{name:"prefers-color-scheme",value:scheme}]});
      for (const screen of screens) {
        const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
        url.searchParams.set("language",language);
        url.searchParams.set("shot",screen);
        url.searchParams.set("check","layout");
        url.searchParams.set("hours",hours);
        await command("Page.navigate",{url:url.href});
        const result = await untilReady(async () => (await command("Runtime.evaluate",{
          expression:`document.body?.dataset.shot === ${JSON.stringify(language + ":" + screen)} && (document.body.dataset.failure || document.body.dataset.result)`,
          returnByValue:true})).result.value,"phone layout",60_000);
        assert.equal(result,"passed",`Layout of ${screen} (${language}, ${width} px, ${scheme}, ${hours} h): ${result}`);
      }
    }
    // With text twice as large (the sizes that follow the page doubled), the same screens still
    // hold in the window at both phone widths: a group stacks or wraps between words, no word
    // is cut in two and no control leaves the window.
    for (const [width,language,scheme] of [[360,"fr","dark"],[390,"en","light"]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:false});
      await command("Emulation.setEmulatedMedia",{features:[{name:"prefers-color-scheme",value:scheme}]});
      for (const screen of screens) {
        const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
        url.searchParams.set("language",language);
        url.searchParams.set("shot",screen);
        url.searchParams.set("check","layout");
        url.searchParams.set("text","large");
        await command("Page.navigate",{url:url.href});
        const result = await untilReady(async () => (await command("Runtime.evaluate",{
          expression:`document.body?.dataset.shot === ${JSON.stringify(language + ":" + screen)} && (document.body.dataset.failure || document.body.dataset.result)`,
          returnByValue:true})).result.value,"enlarged text",60_000);
        assert.equal(result,"passed",`Layout of ${screen} with larger text (${language}, ${width} px, ${scheme}): ${result}`);
      }
    }
    // The languages with the longest words, on the screens where words have the least room, at the
    // narrowest width with text twice as large; German for the statuses of the device list.
    await command("Emulation.setDeviceMetricsOverride",{width:360,height:780,deviceScaleFactor:1,mobile:false});
    for (const [screen,languages] of [["tree-card",["de","it","fi","pl","uk"]],["announcements",["pl","uk","fi","da","nb"]],
      ["providers",["hu","fi","sv","da","nb"]],["incidents",["uk"]],["thresholds",["da"]],["alerts",["de","fi","pl","uk"]],["supervision",["de","nl"]],["known",["fi","uk"]],["accesspoint",["de","fi","pl","hu","uk"]]]) {
      for (const language of languages) {
        const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
        url.searchParams.set("language",language);
        url.searchParams.set("shot",screen);
        url.searchParams.set("check","layout");
        url.searchParams.set("text","large");
        await command("Page.navigate",{url:url.href});
        const result = await untilReady(async () => (await command("Runtime.evaluate",{
          expression:`document.body?.dataset.shot === ${JSON.stringify(language + ":" + screen)} && (document.body.dataset.failure || document.body.dataset.result)`,
          returnByValue:true})).result.value,"long words",60_000);
        assert.equal(result,"passed",`Layout of ${screen} in ${language} with larger text: ${result}`);
      }
    }
    // The constellation card on a phone: devices keep a target of 24 px at least, the names of
    // the hubs 12 px, a partial view is announced, a folded group expands with the same targets,
    // the keyboard reaches a device and the page never scrolls sideways; with reduced motion too.
    for (const [width,language,motion] of [[360,"fr","no-preference"],[390,"en","reduce"]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:false});
      await command("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:motion}]});
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language",language);
      url.searchParams.set("shot","constellation");
      url.searchParams.set("check","phone");
      await command("Page.navigate",{url:url.href});
      const result = await untilReady(async () => (await command("Runtime.evaluate",{
        expression:`document.body?.dataset.shot === ${JSON.stringify(language + ":constellation")} && (document.body.dataset.failure || document.body.dataset.result)`,
        returnByValue:true})).result.value,"constellation on a phone",60_000);
      assert.equal(result,"passed",`Constellation (${language}, ${width} px): ${result}`);
    }
    // Visual references of the declarations: the address plan and the declaration windows,
    // the network sources with their Wi-Fi listeners, the link quality, the thresholds and
    // the announcement of what a setting will do, wide and light, then at phone width and dark.
    for (const [language,width,scheme] of [["en",1050,"light"],["fr",390,"dark"]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:false});
      await command("Emulation.setEmulatedMedia",{features:[{name:"prefers-color-scheme",value:scheme}]});
      for (const screen of ["plan","planwindow","assign","ports","portswindow","radios","announcements","providers","linkquality","thresholds","effect","bulkeffect","removal","removebranch","alerts","uses","known","joined","accesspoint"]) {
        const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
        url.searchParams.set("language",language);
        url.searchParams.set("shot",screen);
        await command("Page.navigate",{url:url.href});
        const result = await untilReady(async () => (await command("Runtime.evaluate",{
          expression:`document.body?.dataset.shot === ${JSON.stringify(language + ":" + screen)} && (document.body.dataset.failure || document.body.dataset.result)`,
          returnByValue:true})).result.value,"declaration screen",60_000);
        assert.equal(result,"passed",`Screen ${screen} (${language}, ${width} px): ${result}`);
        await visualSignature(`${screen}-${language}`,{x:0,y:0,width,height:780});
      }
    }
    await command("Emulation.setEmulatedMedia",{features:[]});
  } finally {
    await served.close();
  }
  console.log("Quality charts drawn with their module; no command leaves its tab; phone layouts hold; the constellation stays operable on a phone; declaration screens match their references");

  const functions = new Map();
  for (const report of reports) {
    for (const entry of report.functions) {
      const { startOffset, endOffset, count } = entry.ranges[0];
      const key = `${startOffset}:${endOffset}`;
      functions.set(key, (functions.get(key) ?? false) || count > 0);
    }
  }
  const covered = [...functions.values()].filter(Boolean).length;
  await writeFile(join(reportDir, "visual-measurements.json"), JSON.stringify({ [process.platform]: visuals }) + "\n");
  if (updateBaselines) await writeFile(baselineFile,
    JSON.stringify({ ...baselines, [process.platform]: visuals }) + "\n");
  await writeFile(join(reportDir, "frontend-coverage.json"),
    JSON.stringify({ covered, functions: functions.size, reports }, null, 2) + "\n");
  assert.ok(covered / functions.size >= 0.65, "Frontend function coverage fell below 65%");
  // The measured signatures are printed so a reviewed change can update the baselines from the CI log.
  if (visualIssues.length) console.log("Visual measurements:", JSON.stringify({ [process.platform]: visuals }));
  assert.equal(visualIssues.length, 0, visualIssues.join("\n"));
  if (unreferenced.length) {
    console.log(`Visual references: ${Object.keys(visuals).length - unreferenced.length} compared, ${unreferenced.length} without a ` +
      `${process.platform} reference (${REFERENCE_PLATFORM} is the reference platform): ${unreferenced.join(", ")}`);
  }
  console.log(`Chrome scenarios passed. Frontend coverage: ${covered}/${functions.size} functions executed.`);
} catch (error) {
  if (stderr && /Chrome (exited|did not respond)/.test(error.message)) {
    console.error(stderr.replaceAll(profile, "<temporary Chrome profile>").trim());
  }
  throw error;
} finally {
  if (closeBrowser && browser.exitCode === null) {
    await Promise.race([closeBrowser().catch(() => {}), delay(1000)]);
  }
  if (browser.exitCode === null) browser.kill();
  await Promise.race([exit, delay(5000)]).catch(() => {});
  await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
    .catch(() => console.warn("Could not remove the temporary Chrome profile"));
}
