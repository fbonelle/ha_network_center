/**
 * The pages of the Chrome bench that check themselves.
 *
 * Each of them draws the synthetic panel or a card of `doc-screenshots.html`, plays the journey
 * its `check` names and leaves its answer in the page. They share nothing, and most of their time
 * goes in waiting for a drawing to settle: several are drawn at once, each in a window of its own.
 */

/** How many pages are drawn at once: three keep two processor cores busy, in the memory one long run took. */
export const WINDOWS = 3;

/** Every screen of the panel and every card a phone shows. */
const SCREENS = ["overview","sourcefailure","sourcedetail","infrastructure","weakpoints","impact","networks","networksgather","advice","channels","networkfile","updates","wifi","quality","incidents","journal","week","comparison","life","inventory","administration","configuration",
  "supervision","alerts","thresholds","display","transfer","wifitab","linkquality","ports","portswindow","pathrate","radios","announcements","providers","plan","planwindow","assign","planfindings",
  "wifientities","effect","bulkeffect","linkquestion","accesspoint","pasted","removal","removebranch","uses","known","joined","apart","sorting","paused","todo","todowindow","agents","agenttrouble","agentlistener","agentcontrols","agentfollow","agentadd","agentbroker","agentnetwork",
  // The Lovelace cards shown alone, whose text the panel's screens do not cover (the
  // constellation for its contrast, its stage and targets having their own check below).
  "card","points-office","points-three","points-chain","diagram-card","tree-card","explorer-card","wifi-card","conflicts-card","summary","constellation","map"];

/** The languages with the longest words, on the screens where words have the least room. */
const LONG_WORDS = [["overview",["de","fi","hu","uk"]],["points-three",["de","hu","fi","pl"]],["agentbroker",["de","fi","hu","uk"]],["tree-card",["de","it","fi","pl","uk"]],["announcements",["pl","uk","fi","da","nb"]],
  ["providers",["hu","fi","sv","da","nb"]],["incidents",["uk"]],["thresholds",["da"]],["alerts",["de","fi","pl","uk"]],["supervision",["de","nl"]],["known",["fi","uk"]],["apart",["de","fi","hu","uk"]],["sorting",["de","fi","hu","uk"]],["paused",["de","fi","hu","uk"]],["todo",["de","fi","uk"]],["weakpoints",["de","fi","uk"]],["impact",["fi","pl"]],["networks",["de","fi","pl"]],["networksgather",["de","fi","hu","uk"]],["advice",["de","fi","hu","uk"]],["sourcefailure",["de","fi","uk"]],["sourcedetail",["de","fi","hu","pl","uk"]],["accesspoint",["de","fi","pl","hu","uk"]]];

/**
 * The pages to check, the longest first: a long page started last would be waited for alone.
 *
 * A page is a `shot` drawn in a `language`, in a window of `width` by `height` pixels (780 by
 * default), and the `check` it plays. English reads in the light scheme and the other languages in
 * the dark one, unless the page names its `scheme`; it may ask for reduced `motion`, `text` twice
 * as large or times written in the `hours` of a profile. `limit` is the time it is given, in
 * milliseconds.
 */
export function pageChecks() {
  const pages = [];
  // A click inside a tab never leaves it: every command of each tab is clicked, with the commands
  // of the windows it opens, at desktop and at phone width. The Network tab is opened on one of its
  // views: the others are places of the same tab, opened and clicked from there.
  for (const [width,language] of [[390,"en"],[1050,"fr"]]) {
    for (const shot of ["diagram","administration","journal","infrastructure","overview","wifi","inventory","incidents","configuration","quality"]) {
      pages.push({language,width,shot,check:"noexit",limit:300_000});
    }
  }
  // The quality tab loads its ECharts module and draws with it.
  for (const language of ["en","fr"]) pages.push({language,width:1050,shot:"quality",check:"charts"});
  // The panel loads the reader's language before it draws, and no other language.
  for (const language of ["en","fr","it","pt-BR","uk"]) pages.push({language,width:1050,shot:"overview",check:"catalog"});
  // The record of an equipment opens the tracking window over the Network view.
  for (const language of ["en","fr"]) pages.push({language,width:1050,shot:"explorer",check:"tracking"});
  // The alerts from what is to do about them to the record of an equipment, then the answers
  // about a new device that is probably one already known, and those about the access points a
  // router names, wide and at phone width.
  for (const [language,width,shot,check] of [["en",1050,"administration","alerting"],["fr",390,"administration","alerting"],["en",390,"known","answers"],["fr",1050,"known","answers"],
    ["en",1050,"apart","undo"],["fr",390,"apart","undo"],
    ["en",1050,"accesspoint","answers"],["fr",390,"accesspoint","answers"]]) pages.push({language,width,shot,check});
  // What stops with an equipment: the weak points of the network, then the record of one of them.
  // Then the Wi-Fi advice beside the clients, the channels heard, the file to print, the updates,
  // the week and the comparison of two days beside the day of the Journal, the last days of a client,
  // then one answer for several devices to sort and what is paused on purpose.
  for (const [shot,check,languages] of [["weakpoints","impact",["en","fr","uk"]],["networks","networks",["en","fr"]],["advice","advice",["en","fr"]],["channels","channels",["en","fr","uk"]],["networkfile","networkfile",["en","fr"]],
    ["updates","updates",["en","fr","uk"]],["week","week",["en","fr","uk"]],["comparison","compare",["en","fr","uk"]],["life","life",["en","fr","uk"]],["sorting","sorting",["en","fr","uk"]],["paused","paused",["en","fr","uk"]]]) {
    for (const language of languages) pages.push({language,width:{en:1300,fr:390,uk:360}[language],height:900,shot,check});
  }
  // The reservations read on the router in the address plan, and an access point that lost its cable.
  for (const [shot,check] of [["plan","reserved"],["overview","uplink"]]) for (const language of ["en","fr","uk"])
    pages.push({language,width:{en:1300,fr:390,uk:360}[language],height:900,shot,check});
  // The information sources on the first page: the drawing, its counts on a phone, their detail,
  // a switch and its refusal, and the line of a source that fails.
  for (const [language,width] of [["en",1300],["fr",1300],["fr",390],["uk",360]]) pages.push({language,width,height:900,shot:"sourcefailure",check:"sources"});
  // What a control draws around itself when it is chosen, under the pointer or reached by the
  // keyboard, on a wide window; every screen is checked for it at phone width with its layout.
  for (const shot of ["overview","points-office","infrastructure","inventory","sorting","quality","incidents","wifitab","journal","providers","radios","alerts","explorer-card","tree-card"])
    pages.push({language:"en",width:1300,height:900,shot,check:"frames"});
  // Choosing another view, filter, tab or period moves no button and changes the height of no band.
  for (const [width,height] of [[1300,900],[390,900]])
    for (const shot of ["overview","infrastructure","wifitab","journal","diagram","explorer","inventory","quality","incidents","administration","configuration","life","impact","card","wifi-card","tree-card"])
      pages.push({language:"fr",width,height,shot,check:"steady"});
  // The access points of ten networks of every shape, under their routers.
  for (const [language,width] of [["en",1300],["fr",390],["uk",360],["en",2000],["fr",820]]) pages.push({language,width,height:900,shot:"overview",check:"points"});
  // The backend tells what changed alone: every screen then shows what it would show drawn whole.
  for (const shot of ["topology","overview","diagram","explorer","infrastructure","weakpoints","wifitab","incidents","journal","week","administration","todo","transfer","alerts","display","providers","agents","pathrate","card","wifi-card"])
    pages.push({language:"en",width:1300,height:900,shot,check:"partial",limit:300_000});
  // Who is told: recipients added and taken out one after the other, in the section and in its window.
  for (const [language,width] of [["en",1300],["fr",390]]) pages.push({language,width,height:900,shot:"alerts",check:"recipients"});
  for (const [language,width] of [["en",1300],["fr",390]]) pages.push({language,width,height:900,shot:"alerts",check:"testsend"});
  for (const [language,width] of [["fr",1300],["en",390]]) pages.push({language,width,height:900,shot:"sorting",check:"hiddenticks"});
  // What is not saved: the record with its tracking and its identity, then the ports and the radios.
  for (const shot of ["explorer","sorting","portswindow","radios"]) for (const [language,width] of [["en",1050],["fr",390]]) pages.push({language,width,height:900,shot,check:"drafts"});
  // What a search and a filter leave is what the view counts and offers, one view at a time.
  for (const shot of ["controls","providers","updates","infrastructure","wifitab","journal"]) for (const [language,width] of [["fr",1300],["en",390]]) pages.push({language,width,height:900,shot,check:"search"});
  // The quality report: late answers, and how much of each period was measured.
  for (const [language,width] of [["en",1300],["fr",390]]) pages.push({language,width,height:900,shot:"quality",check:"coverage"});
  // A card limited to a branch: what its incidents count, and another branch without a reload.
  for (const [language,width] of [["en",1050],["fr",390]]) pages.push({language,width,height:900,shot:"incidents-card",check:"branch"});
  // The address of each section and of the devices to sort, Back and Forward through them, over a window too.
  for (const [language,width] of [["en",1300],["fr",390]]) pages.push({language,width,height:900,shot:"sorting",check:"address",limit:120_000});
  // The control in use keeps the focus when the network changes, wherever a page is drawn again at each revision.
  for (const [language,shot] of [["en","administration"],["fr","overview"],["en","infrastructure"],["fr","wifi"],["fr","topology"],["en","diagram"],["en","incidents"]]) pages.push({language,width:1300,height:900,shot,check:"keepfocus",limit:120_000});
  // The red texts no screen of the bench shows by itself, in the light and in the dark theme.
  for (const [language,scheme] of [["en","light"],["fr","dark"]]) pages.push({language,width:1300,height:900,scheme,shot:"diagram",check:"redtext"});
  // Alert rules that cannot be read, read again when their section comes into view.
  pages.push({language:"en",width:1300,height:900,shot:"alerts",check:"rules"});
  // What needs attention stands first on the overview and leaves with the last thing to do, in the
  // panel at each size and in a card.
  for (const [language,shot,width,height] of [["en","overview",1300,820],["fr","overview",1184,520],["fr","overview",390,844],["en","card",1050,900]])
    pages.push({language,width,height,shot,check:"attention"});
  // The backbone keeps its place when a device is chosen and when the network changes: the list itself
  // where it scrolls, the whole column on a window too short for it, never both; its frame
  // holds its lines and the record opens in view. In the inventory, the list alone scrolls under
  // what stands above it.
  for (const [language,shot,height,check] of [["fr","infrastructure",480,"place"],["en","infrastructure",545,"place"],
    ["fr","inventory",600,"onelist"],["fr","plan",900,"frame"],["en","plan",600,"frame"]]) pages.push({language,width:1300,height,shot,check});
  // At phone width every tab, and each window and screen of the declarations, holds in the window:
  // nothing beyond its right edge, no word cut in two, no target under 24 px, no text under 4.5:1
  // against what stands behind it. One width in the light theme and the other in the dark one, so
  // the contrast of text is checked in both; then the narrowest width again with times in 12 hours,
  // as a profile may ask, where they are the longest. The second one is a short phone, on which
  // whatever goes past the bottom edge must be within reach.
  for (const [width,language,scheme,hours,height] of [[360,"fr","light","language"],[390,"en","dark","language",620],[360,"fr","light","12"]]) {
    for (const shot of SCREENS) pages.push({language,width,...(height ? {height} : {}),scheme,hours,shot,check:"layout"});
  }
  // With text twice as large (the sizes that follow the page doubled), the same screens still hold
  // in the window at both phone widths: a group stacks or wraps between words, no word is cut in
  // two and no control leaves the window.
  for (const [width,language,scheme] of [[360,"fr","dark"],[390,"en","light"]]) {
    for (const shot of SCREENS) pages.push({language,width,scheme,shot,check:"layout",text:"large"});
  }
  // The longest words at the narrowest width with text twice as large; German for the statuses of
  // the device list.
  for (const [shot,languages] of LONG_WORDS) {
    for (const language of languages) pages.push({language,width:360,scheme:"light",shot,check:"layout",text:"large"});
  }
  // The constellation card on a phone: devices keep a target of 24 px at least, the names of the
  // hubs 12 px, a partial view is announced, a folded group expands with the same targets, the
  // keyboard reaches a device and the page never scrolls sideways; with reduced motion too.
  for (const [width,language,motion] of [[360,"fr","no-preference"],[390,"en","reduce"]]) {
    pages.push({language,width,scheme:"light",motion,shot:"constellation",check:"phone"});
  }
  return pages;
}

/** A page in the words of a report: what it draws, what it checks and how. */
export function pageName({language,width,height = 780,scheme,motion,shot,check,text,hours}) {
  return `${shot}, ${check} (${[language,`${width} × ${height} px`,scheme,motion,text && `${text} text`,hours && hours !== "language" && `${hours} h`].filter(Boolean).join(", ")})`;
}

/**
 * Draw the pages, `windows` at a time, and return what failed, each named: one failure never
 * hides another. `command` sends a Chrome command to a session, or to the browser itself when the
 * session is null; an error of Chrome itself ends the run.
 */
export async function checkPages({command,origin,pages,windows = WINDOWS,pause = 50}) {
  const waiting = pages.map((page,index) => ({...page,index}));
  const failures = [];
  /** Draw one page in a window of its own and give its answer, "passed" when all is well. */
  const draw = async ({language,width,height = 780,scheme = language === "en" ? "light" : "dark",motion = "no-preference",shot,check,text,hours,limit = 60_000,index}) => {
    // A tab behind another one is not drawn, and one that goes from page to page keeps what the
    // earlier ones left. Closing its window alone leaves processes of the page behind, and hundreds
    // of pages filled the memory of a runner: a browsing context of its own ends with all of them.
    const {browserContextId} = await command("Target.createBrowserContext",{},null);
    const {targetId} = await command("Target.createTarget",{url:"about:blank",newWindow:true,browserContextId},null);
    const {sessionId} = await command("Target.attachToTarget",{targetId,flatten:true},null);
    const evaluate = async expression => (await command("Runtime.evaluate",{expression,returnByValue:true},sessionId)).result.value;
    // The page is told that it has the focus, as the one a reader looks at.
    await command("Emulation.setFocusEmulationEnabled",{enabled:true},sessionId);
    await command("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false},sessionId);
    await command("Emulation.setEmulatedMedia",{features:[{name:"prefers-color-scheme",value:scheme},{name:"prefers-reduced-motion",value:motion}]},sessionId);
    const url = new URL("/frontend/tests/doc-screenshots.html",origin);
    for (const [name,value] of Object.entries({language,shot,check,text,hours,page:index})) if (value !== undefined) url.searchParams.set(name,value);
    await command("Page.navigate",{url:url.href},sessionId);
    // The panel rewrites its address: the page is known by the number it was given.
    const until = performance.now() + limit;
    let answer;
    while (!answer && performance.now() < until) {
      answer = await evaluate(`document.body?.dataset.page === "${index}" && (document.body.dataset.failure || document.body.dataset.result)`);
      if (!answer) await new Promise(done => setTimeout(done,pause));
    }
    // A page that never answers says where it stands: its address, its readiness and its scripts.
    answer ||= "no answer in " + limit / 1000 + " s: " + await evaluate(`JSON.stringify({href:location.href,ready:document.readyState,shot:document.body?.dataset.shot ?? null,
      scripts:performance.getEntriesByType("resource").filter(entry => /\\.js(\\?|$)/.test(entry.name)).map(entry => entry.name.split("/").pop() + ":" + (entry.responseStatus ?? "?"))})`);
    await command("Target.disposeBrowserContext",{browserContextId},null);
    return answer;
  };
  const drawAll = async () => {
    for (let page; (page = waiting.shift());) {
      const answer = await draw(page);
      if (answer !== "passed") failures.push(pageName(page) + ": " + answer);
    }
  };
  await Promise.all(Array.from({length:Math.min(windows,pages.length)},drawAll));
  return failures;
}
