import assert from "node:assert/strict";
import test from "node:test";

import { WINDOWS, checkPages, pageChecks, pageName } from "./page-checks.mjs";

/** A Chrome of paper: each window, alone in its context, keeps the page it shows and answers what `answers` says of its shot. */
function paperChrome(answers = {}) {
  const contexts = new Map(), windows = new Map(), seen = {opened:0,open:0,most:0,pages:[],media:[],sizes:[]};
  const command = async (method,params,session) => {
    await new Promise(done => setTimeout(done,1));
    if (method === "Target.createBrowserContext") {
      const browserContextId = "context" + (seen.opened + contexts.size + 1);
      return contexts.set(browserContextId,null), {browserContextId};
    }
    if (method === "Target.createTarget") {
      assert.equal(session,null,"a window is asked of the browser itself");
      assert.equal(contexts.get(params.browserContextId),null,"a window has a context of its own");
      assert.equal(params.newWindow,true,"a tab behind another one would not be drawn");
      seen.most = Math.max(seen.most,++seen.open);
      const targetId = "target" + ++seen.opened;
      return contexts.set(params.browserContextId,targetId), {targetId};
    }
    if (method === "Target.attachToTarget") return windows.set(params.targetId,{}), {sessionId:params.targetId};
    if (method === "Target.disposeBrowserContext") {
      assert.ok(windows.delete(contexts.get(params.browserContextId)),"a window leaves with its context, once");
      return contexts.delete(params.browserContextId), seen.open--, {};
    }
    const shown = windows.get(session);
    assert.ok(shown,`${method} names no window`);
    if (method === "Page.navigate") {
      const url = new URL(params.url), query = Object.fromEntries(url.searchParams);
      seen.pages.push(query);
      assert.ok(!shown.query,"a window draws one page");
      Object.assign(shown,{query,asked:0});
    }
    if (method === "Emulation.setEmulatedMedia") seen.media.push(params.features.map(feature => feature.value).join());
    if (method === "Emulation.setDeviceMetricsOverride") seen.sizes.push([params.width,params.height]);
    if (method !== "Runtime.evaluate") return {};
    if (params.expression.startsWith("JSON.stringify")) return {result:{value:'{"ready":"loading"}'}};
    assert.ok(params.expression.includes(`dataset.page === "${shown.query.page}"`),"a page is known by its own number");
    const answer = shown.query.shot in answers ? answers[shown.query.shot] : "passed";
    if (++shown.asked < 3 || !answer) return {result:{value:false}};
    if (answer instanceof Error) throw answer;
    return {result:{value:answer}};
  };
  return {command,seen};
}
const run = (pages,answers,windows) => {
  const chrome = paperChrome(answers);
  return checkPages({command:chrome.command,origin:"http://127.0.0.1:1",pages,pause:1,...(windows ? {windows} : {})}).then(failures => ({failures,...chrome.seen}));
};
const page = (shot,more = {}) => ({language:"fr",width:360,shot,check:"layout",...more});

test("every page is drawn once in a window of its own, several at a time, and each window is closed", async () => {
  const pages = Array.from({length:20},(_,index) => page("screen" + index));
  const done = await run(pages);
  assert.deepEqual(done.failures,[]);
  assert.deepEqual(done.pages.map(query => query.shot).sort(),pages.map(item => item.shot).sort());
  assert.deepEqual([done.opened,done.most,done.open],[20,WINDOWS,0]);
  assert.equal((await run(pages.slice(0,2))).most,2,"no window is opened for nothing");
  assert.equal((await run(pages,{},1)).most,1);
});

test("a page asks for what it names, and for nothing else", async () => {
  const done = await run([page("journal",{scheme:"light",hours:"12"}),page("card",{language:"en",height:900,motion:"reduce",text:"large"})],{},1);
  assert.deepEqual(done.pages,[{language:"fr",shot:"journal",check:"layout",hours:"12",page:"0"},{language:"en",shot:"card",check:"layout",text:"large",page:"1"}]);
  assert.deepEqual(done.media,["light,no-preference","light,reduce"]);
  assert.deepEqual(done.sizes,[[360,780],[360,900]]);
  assert.deepEqual((await run([page("journal")])).media,["dark,no-preference"],"another language than English is drawn dark by default");
});

test("each failure is named and hides no other one", async () => {
  const done = await run([page("a"),page("b"),page("c",{hours:"12"}),page("d")],{b:"Layout at 360 px: a word is cut",c:"Times must read in 12 hours"});
  assert.deepEqual(done.failures.sort(),["b, layout (fr, 360 × 780 px): Layout at 360 px: a word is cut",
    "c, layout (fr, 360 × 780 px, 12 h): Times must read in 12 hours"]);
  assert.equal(done.pages.length,4,"the pages after a failure are drawn too");
});

test("a page that never answers says where it stands, and the others go on", async () => {
  const done = await run([page("silent",{limit:40}),page("next")],{silent:""},1);
  assert.deepEqual(done.failures,['silent, layout (fr, 360 × 780 px): no answer in 0.04 s: {"ready":"loading"}']);
  assert.equal(done.pages.length,2);
});

test("a Chrome that goes away ends the run", async () => {
  await assert.rejects(run([page("a"),page("b")],{a:new Error("Chrome exited (SIGKILL)")}),/Chrome exited/);
});

test("the pages of the bench cover each tab, each screen and no page twice", () => {
  const pages = pageChecks(), named = pages.map(pageName);
  assert.equal(new Set(named).size,named.length,"a page is drawn twice");
  const of = check => pages.filter(item => item.check === check);
  // Every tab of the panel, its commands clicked at both widths; the Network tab once, from one of its views.
  for (const width of [390,1050]) {
    assert.deepEqual(of("noexit").filter(item => item.width === width).map(item => item.shot).sort(),
      ["administration","configuration","diagram","incidents","infrastructure","inventory","journal","overview","quality","wifi"]);
  }
  assert.equal(pages[0].check + pages[0].shot,"noexitdiagram","the longest page starts first");
  // Each screen in five layouts: two widths, two themes, 12 hours and larger text.
  const screens = new Map();
  for (const item of of("layout")) screens.set(item.shot,(screens.get(item.shot) ?? 0) + (["fr","en"].includes(item.language) ? 1 : 0));
  assert.ok(screens.size > 50 && [...screens.values()].every(count => count === 5),JSON.stringify([...screens]));
  for (const check of ["charts","catalog","tracking","alerting","answers","impact","advice","channels","networkfile","updates","week","life","sources","attention","place","onelist","phone"]) assert.ok(of(check).length,check);
});
