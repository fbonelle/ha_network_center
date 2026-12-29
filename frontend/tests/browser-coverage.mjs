import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { checkPages, pageChecks } from "./page-checks.mjs";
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
  let targetId;
  /** Open the tab the commands go to, and close the former one: the memory of its pages goes with it. */
  const openTab = async () => {
    const former = targetId;
    ({ targetId } = await command("Target.createTarget", { url: "about:blank" }, null));
    ({ sessionId } = await command("Target.attachToTarget", { targetId, flatten: true }, null));
    if (former) await command("Target.closeTarget", { targetId: former }, null);
  };
  await openTab();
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
  for (const [language, size, scheme] of [["en", 1050, "light"], ["fr", 390, "dark"]]) {
    await command("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: scheme }] });
    for (const view of ["interactions", "filters", "diagram", "incidents", "sources"]) {
      // At 1050 px the record of a device is as wide as its labels and its tabs: one font holds
      // them on one line and another wraps them. Its reference is drawn with room for every font.
      const width = view === "sources" && size > 1000 ? 1150 : size;
      await command("Emulation.setDeviceMetricsOverride", { width, height: 780, deviceScaleFactor: 1, mobile: false });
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
      // included: about forty-five seconds on two cores, so it gets a wider limit.
      }, `${language} ${view} fixture`, view === "interactions" ? 150_000 : 10_000);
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
  // Chrome counts the functions for the readings above only. While it counts, it keeps what it
  // learnt of every page it opened: over the rest of the run that filled the memory of a runner.
  await command("Profiler.stopPreciseCoverage");
  await command("Profiler.disable");

  // Served over HTTP, as Home Assistant serves them: a page may import a module.
  const served = await serveRepository();
  try {
    // The tab of the journeys above held hundreds of megabytes: the pages that follow need them.
    await openTab();
    const failures = await checkPages({command,origin:served.origin,pages:pageChecks()});
    assert.equal(failures.length,0,`Pages that failed: ${failures.length}\n${failures.join("\n")}`);
    // Two fingers on a touch screen zoom a drawing under them, in and out, without zooming or
    // scrolling the page, and one finger still scrolls the drawing: the constellation and the schematic.
    for (const [screen,viewport,plane,width] of [["constellation",".constellation-view",".constellation-plane",390],["diagram",".diagram-viewport",".diagram-surface",820]]) {
      // A page of its own: a page that has been touched passes no touch to the one that replaces it.
      const {targetId: touched} = await command("Target.createTarget",{url:"about:blank"},null);
      const {sessionId: touchSession} = await command("Target.attachToTarget",{targetId:touched,flatten:true},null);
      const page = (method,params) => command(method,params,touchSession);
      await page("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
      await page("Emulation.setTouchEmulationEnabled",{enabled:true,maxTouchPoints:5});
      await page("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:true});
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language","en");
      url.searchParams.set("shot",screen);
      await page("Page.navigate",{url:url.href});
      await untilReady(async () => (await page("Runtime.evaluate",{
        expression:`document.body?.dataset.shot === ${JSON.stringify("en:" + screen)} && (document.body.dataset.failure || document.body.dataset.result)`,
        returnByValue:true})).result.value,"drawing on a touch screen",60_000);
      // What the screen shows: the place and the size of the drawing in its frame, and the page's own zoom and scroll.
      const measure = async () => (await page("Runtime.evaluate",{expression:`(() => {
        const find = (root, selector) => {
          for (const element of root.querySelectorAll("*")) {
            if (element.matches(selector) && element.getClientRects().length) return element;
            const inner = element.shadowRoot && find(element.shadowRoot, selector);
            if (inner) return inner;
          }
        };
        const view = find(document, ${JSON.stringify(viewport)}), plane = view.querySelector(${JSON.stringify(plane)});
        const box = plane.getBoundingClientRect(), frame = view.getBoundingClientRect();
        return {left:box.left,top:box.top,width:box.width,height:box.height,page:[visualViewport.scale,scrollX,scrollY],
          frame:[frame.left,frame.top,view.clientWidth,Math.min(view.clientHeight,innerHeight-frame.top)],scroll:[view.scrollLeft,view.scrollTop],
          room:[view.scrollWidth-view.clientWidth,view.scrollHeight-view.clientHeight]};
      })()`,returnByValue:true})).result.value;
      const touch = async (type,...points) => page("Input.dispatchTouchEvent",{type,touchPoints:points.map(([x,y],id) => ({x,y,id}))});
      /** Two fingers around a point of the frame, from one distance to another, in ten steps. */
      const pinch = async (x,y,from,to) => {
        await touch("touchStart",[x - from / 2,y],[x + from / 2,y]);
        for (let step = 1; step <= 10; step++) {
          const spread = from + (to - from) * step / 10;
          await touch("touchMove",[x - spread / 2,y],[x + spread / 2,y]);
        }
        await touch("touchEnd");
        await delay(100);
      };
      const start = await measure(), [left,top,frameWidth,frameHeight] = start.frame;
      const x = left + frameWidth / 2, y = top + frameHeight / 2;
      await pinch(x,y,80,160);
      const larger = await measure();
      assert.ok(larger.width > start.width * 1.4,`Spreading two fingers did not enlarge the ${screen}: ${start.width} then ${larger.width}`);
      const held = (axis,size) => Math.abs((axis - start[size === "width" ? "left" : "top"]) / start[size] * larger[size] + larger[size === "width" ? "left" : "top"] - axis);
      // Where the drawing is larger than its frame it can scroll, and what the fingers hold stays under them.
      if (larger.room[0] > 0 && larger.scroll[0] > 0 && larger.scroll[0] < larger.room[0] - 1)
        assert.ok(held(x,"width") < 3,`The ${screen} slid sideways under the fingers: ${held(x,"width")} px`);
      if (larger.room[1] > 0 && larger.scroll[1] > 0 && larger.scroll[1] < larger.room[1] - 1)
        assert.ok(held(y,"height") < 3,`The ${screen} slid down under the fingers: ${held(y,"height")} px`);
      await pinch(x,y,160,80);
      const smaller = await measure();
      assert.ok(smaller.width < larger.width * .75,`Bringing two fingers together did not shrink the ${screen}: ${larger.width} then ${smaller.width}`);
      assert.deepEqual(smaller.page,start.page,`Two fingers on the ${screen} zoomed or scrolled the page`);
      await pinch(x,y,80,160);
      const before = await measure();
      await touch("touchStart",[x,y]);
      for (let step = 1; step <= 10; step++) await touch("touchMove",[x - step * 6,y - step * 6]);
      await touch("touchEnd");
      await delay(200);
      const moved = await measure();
      assert.ok(Math.abs(moved.width - before.width) < 1,`One finger changed the zoom of the ${screen}`);
      assert.ok(moved.scroll[0] !== before.scroll[0] || moved.scroll[1] !== before.scroll[1],`One finger no longer scrolls the ${screen}`);
      if (screen === "constellation") {
        // A finger that holds a hub, then slides, moves it with its ring: the others stay, its uplink
        // follows, no record opens, and the layout comes back on demand.
        const run = async (expression) => {
          const answer = await page("Runtime.evaluate",{expression:`(async () => { const card = document.querySelector("network-center-constellation-card").shadowRoot, view = card.querySelector(".constellation-view");
            const middle = node => { const box = node.getBoundingClientRect(); return [box.left + box.width / 2,box.top + box.height / 2]; }; ${expression} })()`,returnByValue:true,awaitPromise:true});
          assert.ok(!answer.exceptionDetails,"Moving a hub: " + JSON.stringify(answer.exceptionDetails));
          return answer.result.value;
        };
        // Places are read from the drawing itself, so that scrolling and zooming do not count.
        const places = () => run(`await new Promise(done => setTimeout(done,300));
          const at = {}; for (const node of card.querySelectorAll(".constellation-node[data-map-key]")) at[node.dataset.mapKey] = [parseFloat(node.style.left),parseFloat(node.style.top)];
          return {at,scale:parseFloat(card.querySelector(".constellation-plane").style.getPropertyValue("--constellation-scale")),scroll:[view.scrollLeft,view.scrollTop],
            opened:!card.querySelector(".inspector").hidden || !!card.querySelector("dialog[open]"),tidy:!!card.querySelector('[data-map-key="tidy"]'),
            wires:[...card.querySelectorAll(".constellation-wire[data-link-node]")].map(wire => [wire.dataset.linkNode,wire.getAttribute("d")])};`);
        const hub = await run(`card.querySelector('[data-map-key="fit"]').click(); await new Promise(done => setTimeout(done,300));
          const node = [...card.querySelectorAll("button.constellation-hub[data-kind=access_point]")][0]; node.scrollIntoView({block:"center",inline:"center"});
          return {id:node.dataset.mapKey,at:middle(node)};`);
        const tidy = await places();
        // A finger that slides at once still scrolls.
        await touch("touchStart",hub.at);
        for (let step = 1; step <= 6; step++) await touch("touchMove",[hub.at[0],hub.at[1] - step * 8]);
        await touch("touchEnd");
        const slid = await places();
        assert.deepEqual([slid.at,slid.opened],[tidy.at,false],"A finger that slides at once moved a hub");
        const from = await run(`const node = card.querySelector('[data-map-key="${hub.id}"]'); node.scrollIntoView({block:"center",inline:"center"}); return middle(node);`);
        const by = from[0] > 195 ? [-60,40] : [60,40];
        await touch("touchStart",from);
        await delay(600);
        for (let step = 1; step <= 6; step++) await touch("touchMove",[from[0] + by[0] * step / 6,from[1] + by[1] * step / 6]);
        const held = await run(`return {at:middle(card.querySelector('[data-map-key="${hub.id}"]')),carried:card.querySelectorAll(".constellation-node[data-carried]").length};`);
        assert.ok(Math.hypot(held.at[0] - from[0] - by[0],held.at[1] - from[1] - by[1]) < 3 && held.carried > 3,`The hub and its ring do not follow the finger: ${JSON.stringify(held)}`);
        await touch("touchEnd");
        const put = await places(), shift = id => [put.at[id][0] - tidy.at[id][0],put.at[id][1] - tidy.at[id][1]];
        const others = Object.keys(tidy.at).filter(id => id in put.at), base = shift("wan"), went = others.filter(id => Math.hypot(shift(id)[0] - base[0],shift(id)[1] - base[1]) > 5);
        const travel = shift(hub.id).map((value,axis) => (value - base[axis]) * tidy.scale);
        assert.ok(Math.abs(travel[0] - by[0]) < 3 && Math.abs(travel[1] - by[1]) < 3,`The hub did not stay where the finger left it: ${travel}`);
        assert.ok(went.length === held.carried && went.includes(hub.id) && !put.opened && put.tidy,`Moving a hub moved ${went.length} devices, for ${held.carried} in its ring`);
        await run(`const node = card.querySelector('[data-map-key="${hub.id}"]'); node.focus();
          node.dispatchEvent(new KeyboardEvent("keydown",{key:"ArrowDown",shiftKey:true,bubbles:true,cancelable:true}));`);
        const typed = await places();
        assert.ok(Math.abs(typed.at[hub.id][1] - put.at[hub.id][1] - 24) < 1,"Shift and an arrow do not move the hub");
        await run(`card.querySelector('[data-map-key="tidy"]').click();`);
        const again = await places();
        assert.deepEqual([again.at,again.tidy,again.wires],[tidy.at,false,tidy.wires],"The layout did not come back");
      }
      await command("Target.closeTarget",{targetId:touched},null);
      console.log(`Touch on the ${screen}: ${Math.round(start.width)} px, ${Math.round(larger.width)} px spread, ${Math.round(smaller.width)} px brought together`);
    }
    // The network map answers the gestures of Home Assistant's own maps, with real touches.
    {
      const {targetId: touched} = await command("Target.createTarget",{url:"about:blank"},null);
      const {sessionId: touchSession} = await command("Target.attachToTarget",{targetId:touched,flatten:true},null);
      const page = (method,params) => command(method,params,touchSession);
      await page("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
      await page("Emulation.setTouchEmulationEnabled",{enabled:true,maxTouchPoints:5});
      await page("Emulation.setDeviceMetricsOverride",{width:390,height:780,deviceScaleFactor:1,mobile:true});
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language","en");
      url.searchParams.set("shot","map");
      await page("Page.navigate",{url:url.href});
      const run = async (expression) => {
        const answer = await page("Runtime.evaluate",{expression:`(async () => { ${expression} })()`,returnByValue:true,awaitPromise:true,userGesture:true});
        assert.ok(!answer.exceptionDetails,"Network map: " + JSON.stringify(answer.exceptionDetails));
        return answer.result.value;
      };
      assert.equal(await untilReady(() => run(`return document.body?.dataset.shot === "en:map" && (document.body.dataset.failure || document.body.dataset.result)`),"network map",60_000),"passed");
      await run(`window.card = document.querySelector("network-center-map-card").shadowRoot;
        window.settle = (time = 400) => new Promise(done => setTimeout(done,time));
        // Where each equipment stands on the screen, the names shown, and what the page became.
        window.read = () => {
          const stage = card.querySelector(".graph-stage"), frame = stage.getBoundingClientRect(), at = {}, names = [];
          for (const node of card.querySelectorAll(".graph-node")) {
            const box = node.querySelector(".graph-dot").getBoundingClientRect(), label = node.querySelector(".graph-label");
            at[node.dataset.mapKey] = {x:box.left + box.width / 2,y:box.top + box.height / 2,kind:node.dataset.kind,hub:node.hasAttribute("data-hub"),link:node.dataset.link,health:node.dataset.health};
            if (label.getClientRects().length) { const text = label.getBoundingClientRect(); names.push({id:node.dataset.mapKey,left:text.left,right:text.right,top:text.top,bottom:text.bottom}); }
          }
          return {at,names,frame:{left:frame.left,right:frame.right,top:frame.top,bottom:frame.bottom},page:[visualViewport.scale,scrollX,scrollY],
            opened:!card.querySelector(".inspector").hidden || !!card.querySelector("dialog[open]"),selected:card.querySelector(".graph-node[aria-current]")?.dataset.mapKey ?? null,
            links:[...card.querySelectorAll(".graph-wire")].map(line => [line.dataset.linkNode,+line.getAttribute("x2") + frame.left,+line.getAttribute("y2") + frame.top])};
        };`);
      const read = () => run("await settle(); return read();");
      const touch = async (type,...points) => page("Input.dispatchTouchEvent",{type,touchPoints:points.map(([x,y],id) => ({x,y,id}))});
      const slide = async (from,to) => {
        await touch("touchStart",from);
        for (let step = 1; step <= 8; step++) await touch("touchMove",[from[0] + (to[0] - from[0]) * step / 8,from[1] + (to[1] - from[1]) * step / 8]);
        await touch("touchEnd");
      };
      const pinch = async (x,y,from,to) => {
        await touch("touchStart",[x - from / 2,y],[x + from / 2,y]);
        for (let step = 1; step <= 10; step++) { const spread = from + (to - from) * step / 10; await touch("touchMove",[x - spread / 2,y],[x + spread / 2,y]); }
        await touch("touchEnd");
      };
      const inside = ({at,frame}) => Object.values(at).every(({x,y}) => x >= frame.left && x <= frame.right && y >= frame.top && y <= frame.bottom);
      const apart = (names) => names.every((one,index) => names.slice(index + 1).every(other => one.right <= other.left + 1 || other.right <= one.left + 1 || one.bottom <= other.top + 1 || other.bottom <= one.top + 1));
      const start = await read();
      assert.ok(Object.keys(start.at).length > 20 && inside(start),"The whole network does not open on the stage");
      assert.ok(start.names.length > 4 && apart(start.names),"Two names cover each other on the map");
      const cut = ({names,frame}) => names.filter(({left,right,top,bottom}) => left < frame.left - 1 || right > frame.right + 1 || top < frame.top - 1 || bottom > frame.bottom + 1).map(({id}) => id);
      assert.deepEqual(cut(start),[],"The edge of the stage cuts a name");
      const hubs = Object.keys(start.at).filter(id => start.at[id].hub), [one,other] = [hubs[0],hubs.at(-1)];
      const far = ({at}) => Math.hypot(at[one].x - at[other].x,at[one].y - at[other].y);
      // A point of the stage without any equipment around it.
      const free = ({at,frame}) => { for (let y = frame.top + 40; y < frame.bottom - 40; y += 12) for (let x = frame.left + 40; x < frame.right - 90; x += 12)
        if (Object.values(at).every(node => Math.hypot(node.x - x,node.y - y) > 45)) return [x,y]; };
      const x = (start.frame.left + start.frame.right) / 2, y = (start.frame.top + start.frame.bottom) / 2;
      await pinch(x,y,80,160);
      const larger = await read();
      assert.ok(Math.abs(far(larger) / far(start) - 2) < .1,`Two fingers spread to twice their distance enlarged the map ${far(larger) / far(start)} times`);
      assert.ok(Math.abs((start.at[one].x - x) * far(larger) / far(start) - (larger.at[one].x - x)) < 4,"The map slid under the fingers");
      assert.deepEqual(larger.page,start.page,"Two fingers on the map zoomed or scrolled the page");
      assert.ok(apart(larger.names),"Two names cover each other once the map is enlarged");
      await pinch(x,y,160,80);
      const from = await read(), empty = free(from);
      await slide(empty,[empty[0] + 30,empty[1] + 24]);
      const slid = await read();
      for (const id of hubs) assert.ok(Math.hypot(slid.at[id].x - from.at[id].x - 30,slid.at[id].y - from.at[id].y - 24) < 2,`One finger did not move the map with it: ${id}`);
      // One finger on an equipment moves it, its link with it, opens nothing, and it stays there.
      const device = Object.keys(slid.at).find(id => !slid.at[id].hub && slid.at[id].link === "wifi"), stood = slid.at[device];
      const put = [stood.x + (stood.x > x ? -90 : 90),stood.y + 40];
      await slide([stood.x,stood.y],put);
      const placed = await read(), end = placed.links.find(([id]) => id === device);
      assert.ok(Math.hypot(placed.at[device].x - put[0],placed.at[device].y - put[1]) < 3,"An equipment did not stay where the finger put it");
      assert.ok(Math.hypot(end[1] - put[0],end[2] - put[1]) < 3,"The link did not follow its equipment");
      assert.ok(!placed.opened && !placed.selected,"Moving an equipment opened its record");
      // The legend hides a group with its links, and shows it again.
      const count = (state,link) => Object.values(state.at).filter(node => !node.hub && node.link === link && node.health === "online").length;
      await run(`card.querySelector('.graph-legend [data-group="link:wifi"]').click();`);
      const without = await read();
      assert.ok(count(placed,"wifi") > 5 && count(without,"wifi") === 0 && hubs.every(id => without.at[id]),"The legend did not hide the Wi-Fi devices alone");
      await run(`card.querySelector('.graph-legend [data-group="link:wifi"]').click();`);
      assert.equal(count(await read(),"wifi"),count(placed,"wifi"),"The legend did not bring the Wi-Fi devices back");
      // Two quick taps beside the equipment zoom; Fit brings the whole back.
      const before = await read(), beside = free(before);
      for (let tap = 0; tap < 2; tap++) { await touch("touchStart",beside); await touch("touchEnd"); await delay(60); }
      const tapped = await read();
      assert.ok(far(tapped) > far(before) * 1.5,"Two taps did not zoom the map");
      await run(`card.querySelector('[data-map-key="fit"]').click();`);
      const whole = await read();
      assert.ok(inside(whole),"Fit does not show the whole network");
      // A search lights what it finds, names it, and leaves the others at their place.
      await run(`const search = card.querySelector('input[type="search"]'); search.value = "printer"; search.dispatchEvent(new Event("input"));`);
      const found = await read();
      assert.ok(found.names.length === 1 && Object.keys(found.at).length === Object.keys(whole.at).length,"A search did not light one device among the others");
      await run(`const search = card.querySelector('input[type="search"]'); search.value = ""; search.dispatchEvent(new Event("input"));`);
      // A tap opens the record of the equipment.
      const ready = await read(), wanted = ready.at[one];
      await touch("touchStart",[wanted.x,wanted.y]);
      await touch("touchEnd");
      const open = await read();
      assert.ok(open.opened && open.selected === one,"A tap on an equipment did not open its record");
      // The keyboard, with real keys, reaches the next equipment, lights its links, and zooms.
      const was = await run(`card.querySelector(".inspector-close").click(); await settle();
        card.querySelector('.graph-node[data-map-key="${one}"]').focus(); return read();`);
      const press = async (key) => { for (const type of ["keyDown","keyUp"]) await page("Input.dispatchKeyEvent",{type,key,...(key === "+" && type === "keyDown" ? {text:key} : {})}); };
      const focus = () => run(`const at = card.activeElement?.dataset.mapKey, wires = [...card.querySelectorAll(".graph-wire")];
        return {at,lit:wires.filter(line => line.hasAttribute("data-lit")).map(line => line.dataset.linkNode),own:wires.some(line => line.dataset.linkNode === at),links:wires.length};`);
      let reached;
      for (const key of ["ArrowRight","ArrowLeft","ArrowDown","ArrowUp"]) {
        await press(key);
        reached = await focus();
        if (reached.at !== one) break;
      }
      assert.ok(reached.at && reached.at !== one,"The arrows do not reach the next equipment of the map");
      assert.ok(reached.lit.length && reached.lit.length < reached.links && reached.lit.includes(reached.at) === reached.own,`The keyboard does not light the links it reaches: ${JSON.stringify(reached)}`);
      await press("+");
      const closer = await run(`await settle(); return read();`), length = (map) => Math.hypot(map.at[one].x - map.at[other].x,map.at[one].y - map.at[other].y);
      assert.ok(length(closer) / length(was) > 1.3,"Plus does not zoom the map");
      await run(`card.activeElement.blur();`);
      assert.deepEqual((await focus()).lit,[],"The links stay lit once the keyboard has left the map");
      await command("Target.closeTarget",{targetId:touched},null);
      console.log(`Touch on the network map: ${Object.keys(start.at).length} equipment, ${start.names.length} names at first, ${larger.names.length} once enlarged`);
    }
    // On a wide panel a drawing has the whole width: its controls stand on the line of the views,
    // the record opens over it, and the drawing slides just enough for the equipment to stay in
    // sight. Nothing is drawn again at rest, whatever the size of the window. On a window too short
    // for what stands above and under the drawing, its stage keeps its least height and the view
    // scrolls as a whole: the height of the text decides from which window on.
    for (const [width,height] of [[1366,768],[1024,700],[1920,1000],[800,640],[800,600]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
      await command("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language","fr");
      url.searchParams.set("shot","diagram");
      await command("Page.navigate",{url:url.href});
      const run = async (expression) => {
        const answer = await command("Runtime.evaluate",{expression:`(async () => { ${expression} })()`,returnByValue:true,awaitPromise:true,userGesture:true});
        assert.ok(!answer.exceptionDetails,"Wide drawing: " + JSON.stringify(answer.exceptionDetails));
        return answer.result.value;
      };
      await untilReady(() => run(`return document.body?.dataset.shot === "fr:diagram" && (document.body.dataset.failure || document.body.dataset.result)`),"panel for the wide drawings",60_000);
      await run(`window.deep = (root,selector) => { for (const element of root.querySelectorAll("*")) {
          if (element.matches(selector) && element.getClientRects().length) return element;
          const inner = element.shadowRoot && deep(element.shadowRoot,selector);
          if (inner) return inner;
        } };
        window.settle = (time = 450) => new Promise(done => setTimeout(done,time));
        window.stageOf = () => deep(document,".graph-stage,.constellation-view,.diagram-viewport");
        window.rounded = box => [box.left,box.top,box.width,box.height].map(Math.round);`);
      const press = async ([x,y]) => {
        for (const type of ["mouseMoved","mousePressed","mouseReleased"]) await command("Input.dispatchMouseEvent",{type,x,y,button:type === "mouseMoved" ? "none" : "left",clickCount:1});
      };
      for (const view of ["diagram","network_map","network_graph"]) {
        const where = `${view} (${width} × ${height} px)`;
        const open = await run(`deep(document,'.view-switch [data-view-mode="${view}"]').click(); await settle(700);
          const stage = stageOf(), root = stage.getRootNode(), bar = deep(document,".subview-bar"), search = bar.querySelector('input[type="search"]');
          let drawn = 0;
          const watch = new MutationObserver(list => { drawn += list.filter(change => change.addedNodes.length).length; });
          watch.observe(root,{childList:true,subtree:true}); watch.observe(bar,{childList:true,subtree:true});
          await settle(500); watch.disconnect();
          const at = search?.getBoundingClientRect(), box = stage.getBoundingClientRect(), work = root.querySelector(".workspace");
          return {drawn,search:!!at && at.width > 90 && at.bottom <= box.top,wide:Math.round(work.clientWidth - box.width),stage:rounded(box),least:box.height <= Math.min(256,innerHeight * .44) + 1,
            bars:stage.matches(".graph-stage") || getComputedStyle(stage).scrollbarWidth === "none",whole:work.scrollHeight - work.clientHeight,
            filters:!!bar.querySelector(".view-settings summary"),sideways:document.documentElement.scrollWidth > innerWidth,beyond:[...bar.querySelectorAll("button,input,summary")].filter(control => control.getBoundingClientRect().right > innerWidth).length};`);
        assert.equal(open.drawn,0,`${where} is drawn again at rest: ${open.drawn}`);
        assert.ok(open.search && open.wide <= 4 && open.bars && (open.whole <= 1 || open.least) && !open.sideways && !open.beyond,`${where} does not have the whole width under its controls: ${JSON.stringify(open)}`);
        assert.ok(open.filters,`${where}: the display settings stand on the line of the views`);
        // The equipment farthest to the right would stand under the record: it comes beside it.
        const target = await run(`const stage = stageOf(), frame = stage.getBoundingClientRect();
          const nodes = [...stage.querySelectorAll(".graph-node,.constellation-hub[data-map-key],.constellation-leaf[data-map-key]:not(.constellation-fold),.diagram-node[data-diagram-node]:not(.diagram-group)")]
            .map(node => ({id:node.dataset.mapKey ?? node.dataset.diagramNode,box:(node.querySelector(".graph-dot,.constellation-icon,.diagram-kind") ?? node).getBoundingClientRect()}))
            .filter(({id,box}) => id !== "wan" && box.left > frame.left + 8 && box.right < frame.right - 8 && box.top > frame.top + 8 && box.bottom < frame.bottom - 8
              && stage.contains(stage.getRootNode().elementFromPoint((box.left + box.right) / 2,(box.top + box.bottom) / 2)));
          const last = nodes.sort((one,other) => other.box.right - one.box.right)[0];
          return {id:last.id,at:[(last.box.left + last.box.right) / 2,(last.box.top + last.box.bottom) / 2]};`);
        await press(target.at);
        const chosen = await run(`await settle(700); const stage = stageOf(), root = stage.getRootNode(), record = root.querySelector(".inspector"), over = record.getBoundingClientRect();
          const node = stage.querySelector('[data-map-key="${target.id}"],[data-diagram-node="${target.id}"]'), dot = (node.querySelector(".graph-dot,.constellation-icon,.diagram-kind") ?? node).getBoundingClientRect();
          const body = record.querySelector(".inspector-body"), scrolling = [record,...record.querySelectorAll("*")].filter(part => part.scrollHeight > part.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(part).overflowY));
          return {open:!record.hidden && record.parentElement === root.querySelector(".workspace"),stage:rounded(stage.getBoundingClientRect()),clear:Math.round(over.left - dot.right),left:Math.round(dot.left - stage.getBoundingClientRect().left),
            inside:over.bottom <= stage.closest(".workspace").getBoundingClientRect().bottom + 1,scrolling:scrolling.map(part => part.className),body:body.clientHeight,
            steps:root.querySelectorAll(".record-path .selection-step").length,attach:!!deep(document,".subview-tools > button"),more:root.host.recordCommands().map(({label}) => label),
            top:!!root.host.snapshot.nodes.find(node => node.node_id === root.host.selection)?.is_root};`);
        assert.ok(chosen.open && chosen.inside,`${where}: the record does not open over the drawing: ${JSON.stringify(chosen)}`);
        assert.deepEqual(chosen.stage,open.stage,`${where}: opening a record moved or resized the drawing's stage`);
        assert.ok(chosen.clear >= 0 && chosen.left >= 0,`${where}: the equipment pressed stands under its record: ${JSON.stringify(chosen)}`);
        assert.ok(chosen.scrolling.length <= 1 && chosen.body > 60,`${where}: more than one zone of the record scrolls: ${chosen.scrolling.join(", ")}`);
        assert.ok(!chosen.attach && chosen.more.some(label => /^(Attach to|Rattacher à)…$/.test(label)) !== chosen.top,`${where}: attaching the selection waits behind More, not on the line of the views: ${chosen.more.join(", ")}`);
        assert.equal(chosen.steps > 0,view !== "network_graph",`${where}: the path to the selection stands in its record`);
        // The pointer over the record shows its scrollbar alone.
        const bar = await run(`const body = stageOf().getRootNode().querySelector(".inspector-body").getBoundingClientRect(); return [body.left + 40,body.top + 30];`);
        await command("Input.dispatchMouseEvent",{type:"mouseMoved",x:bar[0],y:bar[1]});
        const shown = await run(`const found = [], walk = root => { for (const element of root.querySelectorAll("*")) { if (element.hasAttribute("data-scroll-shown")) found.push(element.className); if (element.shadowRoot) walk(element.shadowRoot); } }; walk(document); return found;`);
        assert.ok(shown.length <= 1 && shown.every(name => /^inspector(-body)?$/.test(name.split(" ")[0])),`${where}: scrollbars shown at once: ${shown.join(", ")}`);
        const closed = await run(`stageOf().getRootNode().querySelector(".inspector-close").click(); await settle(); const stage = stageOf(), node = stage.querySelector('[data-map-key="${target.id}"],[data-diagram-node="${target.id}"]');
          const dot = (node.querySelector(".graph-dot,.constellation-icon,.diagram-kind") ?? node).getBoundingClientRect(); return {record:stage.getRootNode().querySelector(".inspector").hidden,room:!!stage.querySelector(".stage-room"),x:Math.round((dot.left + dot.right) / 2)};`);
        assert.ok(closed.record && !closed.room,`${where}: the record left room behind it`);
        if (view === "network_graph") assert.ok(Math.abs(closed.x - target.at[0]) <= 2,`${where}: the map did not slide back once its record closed`);
        {
          // The display settings open as a menu: Escape closes them and gives the focus back, a press elsewhere closes them too.
          const menu = await run(`const fold = deep(document,".subview-bar .view-settings"), title = fold.querySelector("summary"); title.focus(); title.click(); await settle(150);
            const body = fold.querySelector(".fold-menu-body").getBoundingClientRect(), inside = body.width > 60 && body.left >= 0 && body.right <= innerWidth;
            const first = fold.querySelector("button,input"); first.focus(); first.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true,composed:true,cancelable:true})); await settle(100);
            const escaped = !fold.open && fold.getRootNode().activeElement === title; title.click(); await settle(100); const again = fold.open; return {inside,escaped,again};`);
          assert.deepEqual(menu,{inside:true,escaped:true,again:true},`${where}: the display settings do not open as a menu`);
          await press([open.stage[0] + open.stage[2] - 6,open.stage[1] + open.stage[3] - 6]);
          assert.ok(await run(`await settle(100); return !deep(document,".subview-bar .view-settings").open;`),`${where}: a press elsewhere left the display settings open`);
        }
        // What is typed keeps its focus through the drawings it makes, and is counted nowhere else.
        const typed = await run(`const search = deep(document,'.subview-bar input[type="search"]'); search.focus(); search.value = "zzz"; search.dispatchEvent(new Event("input",{bubbles:true})); await settle(200);
          const kept = search.getRootNode().activeElement === search; search.value = ""; search.dispatchEvent(new Event("input",{bubbles:true})); await settle(200); return kept && search.getRootNode().activeElement === search && !!stageOf();`);
        assert.ok(typed,`${where}: the search lost its focus`);
      }
    }
    // The three drawings share one bar: each control keeps its place, its size and its name from one to
    // the next, on a wide panel as on a phone, where the drawings start at the same height. What asks for
    // an answer has one place too. The map moves like the two others, until the animations are turned off.
    for (const [width,height] of [[1366,768],[390,780],[360,740]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
      await command("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"no-preference"}]});
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language","fr");
      url.searchParams.set("shot","diagram");
      await command("Page.navigate",{url:url.href});
      const run = async (expression) => {
        const answer = await command("Runtime.evaluate",{expression:`(async () => { ${expression} })()`,returnByValue:true,awaitPromise:true,userGesture:true});
        assert.ok(!answer.exceptionDetails,"Bar of the drawings: " + JSON.stringify(answer.exceptionDetails));
        return answer.result.value;
      };
      await untilReady(() => run(`return document.body?.dataset.shot === "fr:diagram" && (document.body.dataset.failure || document.body.dataset.result)`),"panel for the bar of the drawings",60_000);
      await run(`window.deep = (root,selector) => { for (const element of root.querySelectorAll("*")) {
          if (element.matches(selector) && element.getClientRects().length) return element;
          const inner = element.shadowRoot && deep(element.shadowRoot,selector);
          if (inner) return inner;
        } };
        window.place = element => { const box = element?.getBoundingClientRect(); return box && [box.left,box.top,box.width,box.height].map(Math.round); };`);
      const seen = {};
      for (const view of ["diagram","network_map","network_graph"]) seen[view] = await run(`deep(document,'.view-switch [data-view-mode="${view}"]').click(); await new Promise(done => setTimeout(done,900));
        // The menu of the display settings holds in the window, whatever the width of the letters.
        const title = deep(document,".subview-bar .view-settings > summary"); title.click(); await new Promise(done => setTimeout(done,150));
        const menu = title.nextElementSibling.getBoundingClientRect(), held = title.parentElement.open && menu.width > 60 && menu.left >= 0 && menu.right <= innerWidth;
        title.click();
        const bar = deep(document,".subview-bar"), stage = deep(document,".graph-stage,.constellation-view,.diagram-viewport"), notice = deep(document,".drawing-notice");
        const controls = [...bar.querySelectorAll(".drawing-bar button")].filter(button => button.getClientRects().length);
        return {search:place(bar.querySelector('input[type="search"]')),settings:place(bar.querySelector(".view-settings")),bars:document.querySelectorAll(".drawing-bar").length,
          zoom:Object.fromEntries(controls.filter(button => button.closest(".drawing-zoom")).map(button => [button.dataset.mapKey ?? "full",[place(button),button.getAttribute("aria-label").split(" · ")[0]]])),
          own:controls.filter(button => button.closest(".drawing-own")).map(place),top:place(stage)[1],notice:[place(notice)[0],place(notice)[3],notice.textContent,!!notice.closest(".subview-bar")],
          // The views are a strip that scrolls where they have no room: the one in view stands in sight there.
          beyond:[...bar.querySelectorAll("button,input,summary")].filter(control => control.checkVisibility() && (!control.closest(".view-switch") || control.ariaPressed === "true"))
            .filter(control => control.getBoundingClientRect().right > innerWidth || control.getBoundingClientRect().left < 0).map(control => control.textContent || control.className),
          held,named:controls.every(button => button.title && button.getAttribute("aria-label"))};`);
      const where = `Bar of the drawings (${width} px)`, {diagram,network_map,network_graph} = seen;
      for (const [name,other] of [["constellation",network_map],["map",network_graph]]) {
        assert.deepEqual([other.search,other.settings,other.zoom,other.own.at(-1)],[diagram.search,diagram.settings,diagram.zoom,diagram.own.at(-1)],`${where}: a control changes place on the ${name}`);
        assert.ok(Math.abs(other.top - diagram.top) <= 1,`${where}: the ${name} does not start at the height of the schematic: ${other.top} against ${diagram.top}`);
        assert.deepEqual(other.notice.slice(1),diagram.notice.slice(1),`${where}: what asks for an answer differs on the ${name}`);
        assert.ok(Math.abs(other.notice[0] - diagram.notice[0]) <= 2,`${where}: what asks for an answer changes place on the ${name}`);
      }
      // Fingers zoom by themselves: the two steps are offered on a wide panel where a pointer can hover.
      const steps = width > 700 && await run(`return matchMedia("(hover:hover)").matches`);
      assert.deepEqual(Object.keys(diagram.zoom),steps ? ["zoom-out","fit","zoom-in","full"] : ["fit","full"],`${where}: the controls offered`);
      assert.equal(diagram.notice[3],width > 700,`${where}: the notice stands ${width > 700 ? "on the line of the views" : "at the foot of the drawing"}`);
      assert.ok(Object.values(seen).every(view => !view.beyond.length && view.held && view.named && view.own.length === 1),`${where}: ${JSON.stringify(seen)}`);
      const moving = await run(`const card = deep(document,".graph-stage").getRootNode().host, root = card.shadowRoot;
        const live = () => root.getAnimations().map(animation => animation.effect.target).filter(target => target.closest?.(".graph-stage")).map(target => target.getAttribute("class"));
        const wires = [...root.querySelectorAll(".graph-wire")], glows = [...root.querySelectorAll(".wire-glow")];
        const cable = wires.filter(wire => wire.dataset.link === "wired"), alive = cable.filter(wire => wire.dataset.wireHealth === "online" || wire.dataset.wireHealth === "pending");
        const tone = speed => { const wire = cable.find(item => item.dataset.speed === speed); return wire && getComputedStyle(wire).stroke; };
        const found = {glows:glows.length === alive.length && glows.every(glow => glow.getAttribute("x1") === glow.previousElementSibling.getAttribute("x1") && glow.dataset.speed === glow.previousElementSibling.dataset.speed),
          names:[...new Set(live())].sort(),tones:[tone("2g5"),tone("10g"),tone("unknown")],key:[...root.querySelectorAll(".speed-key li")].map(item => item.textContent),
          down:getComputedStyle(cable.find(wire => wire.dataset.wireHealth === "offline")).stroke};
        card.setAttribute("data-no-animation",""); found.still = live().length; card.removeAttribute("data-no-animation");
        card.setAttribute("data-no-traffic",""); found.traffic = live().filter(name => name === "graph-wire").length; card.removeAttribute("data-no-traffic");
        card.setAttribute("data-no-status",""); found.status = live().filter(name => name !== "graph-wire").length; card.removeAttribute("data-no-status");
        return found;`);
      assert.ok(moving.glows && moving.names.join() === "graph-dot,graph-wire,wire-glow",`${where}: the map does not move with its links: ${JSON.stringify(moving)}`);
      assert.deepEqual([moving.still,moving.traffic,moving.status],[0,0,0],`${where}: an animation of the map ignores its setting`);
      assert.ok(new Set([...moving.tones,moving.down]).size === 4 && moving.key.join() === "2,5 Gbit/s,10 Gbit/s",`${where}: the colour of a cable does not tell its speed: ${JSON.stringify(moving)}`);
    }
    console.log("Bar of the drawings: one place per control on the schematic, the constellation and the map");
    // The drawings of the panel take the whole screen, by the browser's own full screen or,
    // where a page is not given it (an iPhone), by covering the page: the drawing gains room, the
    // button keeps the focus and says the way back, and Escape brings the page back as it was.
    for (const [width,height,native] of [[390,780,false],[780,390,false],[1200,760,true]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
      const url = new URL("/frontend/tests/doc-screenshots.html",served.origin);
      url.searchParams.set("language","fr");
      url.searchParams.set("shot","diagram");
      await command("Page.navigate",{url:url.href});
      const run = async (expression) => {
        const answer = await command("Runtime.evaluate",{expression:`(async () => { ${expression} })()`,returnByValue:true,awaitPromise:true,userGesture:true});
        assert.ok(!answer.exceptionDetails,"Full screen: " + JSON.stringify(answer.exceptionDetails));
        return answer.result.value;
      };
      await untilReady(() => run(`return document.body?.dataset.shot === "fr:diagram" && (document.body.dataset.failure || document.body.dataset.result)`),"panel for the full screen",60_000);
      await run(`${native ? "" : 'Object.defineProperty(document,"fullscreenEnabled",{value:false});'}
        window.deep = (root,selector) => { for (const element of root.querySelectorAll("*")) {
          if (element.matches(selector) && element.getClientRects().length) return element;
          const inner = element.shadowRoot && deep(element.shadowRoot,selector);
          if (inner) return inner;
        } };
        window.settle = () => new Promise(done => setTimeout(done,500));
        window.drawn = () => {
          const button = deep(document,".full-view"), host = button.getRootNode().host, box = host.getBoundingClientRect();
          const drawing = deep(host.shadowRoot,".constellation-view,.diagram-viewport,.graph-stage").getBoundingClientRect();
          return {label:button.getAttribute("aria-label"),focused:host.shadowRoot.activeElement === button,size:[Math.round(box.width),Math.round(box.height)],
            area:Math.round(drawing.width * drawing.height),target:Math.min(button.offsetWidth,button.offsetHeight),native:host.matches(":fullscreen"),
            covering:host.hasAttribute("data-covering"),popover:host.hasAttribute("popover"),sideways:document.documentElement.scrollWidth > innerWidth};
        };`);
      for (const view of ["diagram","network_map","network_graph"]) {
        const page = await run(`deep(document,'.view-switch [data-view-mode="${view}"]').click(); await settle(); return drawn();`);
        assert.equal(page.label,"Plein écran",view);
        assert.ok(page.target >= 24,`The full screen control of ${view} measures ${page.target} px`);
        const full = await run(`deep(document,".full-view").click(); await settle(); return drawn();`);
        assert.deepEqual([full.label,full.focused,full.size,full.native,full.covering,full.sideways],["Quitter le plein écran",true,[width,height],native,!native,false],
          `${view} on the whole screen (${width} px)`);
        // On a wide panel a drawing already has the whole width: the window's edges are left to gain.
        assert.ok(full.area > page.area * (width < 740 ? 1.2 : 1.1),`${view} gained no room on the whole screen (${width} px): ${page.area} then ${full.area}`);
        // A phone turned while the drawing takes its screen, then back: the drawing follows at once,
        // upright or lying down, fitted again, with its start in view and nothing beyond the window.
        if (width === 390 && view === "network_graph") {
          // The map turns with the phone and still shows every equipment.
          for (const [wide,high] of [[780,390],[390,780]]) {
            await command("Emulation.setDeviceMetricsOverride",{width:wide,height:high,deviceScaleFactor:1,mobile:false});
            const now = await run(`await settle(); const at = drawn(), stage = deep(document,".graph-stage"), frame = stage.getBoundingClientRect();
              const dots = [...stage.querySelectorAll(".graph-dot")].map(dot => dot.getBoundingClientRect());
              const across = Math.max(...dots.map(box => box.right)) - Math.min(...dots.map(box => box.left)), down = Math.max(...dots.map(box => box.bottom)) - Math.min(...dots.map(box => box.top));
              return {...at,lying:across > down,whole:dots.every(box => box.left >= frame.left && box.right <= frame.right && box.top >= frame.top && box.bottom <= frame.bottom)};`);
            assert.deepEqual([now.size,now.covering,now.sideways,now.lying,now.whole],[[wide,high],true,false,wide > high,true],`The map on a phone turned to ${wide} px`);
          }
        } else if (width === 390) {
          const turned = async (wide,high) => {
            await command("Emulation.setDeviceMetricsOverride",{width:wide,height:high,deviceScaleFactor:1,mobile:false});
            return run(`await settle(); const at = drawn(), host = deep(document,".full-view").getRootNode().host;
              const frame = deep(host.shadowRoot,".constellation-view,.diagram-viewport").getBoundingClientRect();
              const sheet = deep(host.shadowRoot,".constellation-plane,.diagram-surface").getBoundingClientRect();
              const starts = [...host.shadowRoot.querySelectorAll(".constellation-hub,.diagram-node")].map(node => node.getBoundingClientRect());
              return {...at,lying:sheet.width > sheet.height,fitted:deep(host.shadowRoot,"[data-map-key=fit]").getAttribute("aria-pressed"),
                inView:starts.some(box => box.left >= frame.left - 1 && box.right <= frame.right + 1 && box.top >= frame.top - 1 && box.bottom <= frame.bottom + 1)};`);
          };
          for (const [wide,high,lying] of [[780,390,true],[390,780,false]]) {
            const now = await turned(wide,high);
            assert.deepEqual([now.size,now.covering,now.sideways,now.fitted,now.inView,now.label],[[wide,high],true,false,"true",true,"Quitter le plein écran"],
              `${view} on a phone turned to ${wide} px`);
            if (view === "network_map") assert.equal(now.lying,lying,`The constellation did not follow the phone turned to ${wide} px`);
          }
          if (view === "network_map") {
            // Zoomed on an access point, a phone turned round still shows what stood in the middle, at the same zoom.
            const held = await run(`const root = deep(document,".full-view").getRootNode();
              root.querySelector('[data-map-key="zoom-in"]').click(); await settle();
              const frame = root.querySelector(".constellation-view"), hubs = [...root.querySelectorAll(".constellation-hub[data-map-key]")], hub = hubs.at(-1);
              frame.dispatchEvent(new Event("touchstart"));
              const scale = parseFloat(root.querySelector(".constellation-plane").style.getPropertyValue("--constellation-scale"));
              frame.scrollTo(parseFloat(hub.style.left) * scale - frame.clientWidth / 2,parseFloat(hub.style.top) * scale - frame.clientHeight / 2);
              await settle();
              const box = frame.getBoundingClientRect(), away = node => { const at = node.querySelector(".constellation-icon").getBoundingClientRect();
                return Math.hypot((at.left + at.right - box.left - box.right) / 2,(at.top + at.bottom - box.top - box.bottom) / 2); };
              const middle = [...root.querySelectorAll(".constellation-node[data-map-key]")].filter(node => node.querySelector(".constellation-icon")).sort((a,b) => away(a) - away(b))[0];
              return {key:middle.dataset.mapKey,scale};`);
            await turned(780,390);
            const seen = await run(`const root = deep(document,".full-view").getRootNode(), hub = root.querySelector('.constellation-node[data-map-key="${held.key}"]').getBoundingClientRect(),
              frame = root.querySelector(".constellation-view").getBoundingClientRect();
              return {scale:parseFloat(root.querySelector(".constellation-plane").style.getPropertyValue("--constellation-scale")),
                shown:hub.left >= frame.left && hub.right <= frame.right && hub.top >= frame.top && hub.bottom <= frame.bottom};`);
            assert.deepEqual(seen,{scale:held.scale,shown:true},"The constellation lost its place when the phone turned");
            // The drawing takes the shape of a stage that changes again (a bar of the browser that
            // comes or goes): its hubs move apart or closer, and what the reader looks at stays put.
            const place = `const root = deep(document,".full-view").getRootNode(), at = root.querySelector('.constellation-node[data-map-key="${held.key}"] .constellation-icon').getBoundingClientRect(),
              frame = root.querySelector(".constellation-view").getBoundingClientRect();
              return [(at.left + at.right - frame.left - frame.right) / 2,(at.top + at.bottom - frame.top - frame.bottom) / 2].map(Math.round);`;
            const before = await run(place);
            for (const high of [330,390]) {
              await turned(780,high);
              const after = await run(place);
              assert.ok(Math.hypot(after[0] - before[0],after[1] - before[1]) <= 24,`The constellation lost its place when its stage became ${high} px high: ${before} then ${after}`);
            }
            await turned(390,780);
            await run(`deep(document,".full-view").getRootNode().querySelector('[data-map-key="fit"]').click(); await settle();`);
          }
          const again = await run("return drawn();");
          assert.equal(again.area,full.area,`${view} lost its room once the phone turned back`);
        }
        const back = await run((native ? `await document.exitFullscreen();` : `window.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true,cancelable:true}));`) + ` await settle(); return drawn();`);
        assert.deepEqual([back.label,back.focused,back.size,back.area,back.popover,back.covering],["Plein écran",true,page.size,page.area,false,false],
          `${view} back in the page (${width} px)`);
      }
    }
    // Visual references: the information sources of the first page with one that fails, and of the declarations: the address plan and the declaration windows,
    // the network sources with their Wi-Fi listeners, the link quality, the thresholds and
    // the announcement of what a setting will do, wide and light, then at phone width and dark.
    for (const [language,width,scheme] of [["en",1050,"light"],["fr",390,"dark"]]) {
      await command("Emulation.setDeviceMetricsOverride",{width,height:780,deviceScaleFactor:1,mobile:false});
      await command("Emulation.setEmulatedMedia",{features:[{name:"prefers-color-scheme",value:scheme}]});
      for (const screen of ["sourcefailure","sourcedetail","weakpoints","impact","advice","channels","updates","week","life","plan","planwindow","assign","ports","portswindow","radios","announcements","providers","linkquality","thresholds","effect","bulkeffect","removal","removebranch","alerts","uses","known","joined","accesspoint"]) {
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
  console.log("Quality charts drawn with their module; no command leaves its tab; phone layouts hold; the constellation stays operable on a phone; two fingers zoom the drawings; the drawings take the whole screen and leave it; declaration screens match their references");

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
