// Layout rules of a phone-width screen, evaluated in the panel fixture by the Chrome bench.
// A screen is checked as the reader sees it: the open window when there is one, the page
// otherwise. Ten rules, each named in its report:
// - nothing stands beyond the right edge of the window, and nothing scrolls sideways, but
//   the strips made to (the tab bar, a tab list, a path, the views, the legend of the map, a
//   file whose lines are kept whole);
// - no word is cut in the middle to fit its line;
// - every control offers a target of at least 24 × 24 px;
// - in a group, the chosen control is told by its colours: written in the weight of the others, it
//   keeps its width and choosing never moves them;
// - a window that says why its action waits (the note of its footer) shows that sentence;
// - text reads at a contrast of 4.5:1 against what stands behind it (3:1 for large text),
//   disabled controls excepted, as WCAG 1.4.3 asks;
// - no zone scrolls inside another one, but the few listed below with their reason;
// - what a control draws around itself when it is chosen, under the pointer or reached by the
//   keyboard (a frame, a tint) keeps clear of what the control holds, and nothing cuts it;
// - whatever stands below the bottom edge of the window, or of a zone, can be scrolled to;
// - an icon has its place before it is drawn: nothing changes height once it is.
const SIDE_SCROLLERS = 'nav, [role="tablist"], .nc-workshop-nav, .nc-dialog-tabs, .breadcrumb, .tools-path, .view-path, .quality-strip, .echarts-host, .view-switch, .graph-legend, .agent-file';

/**
 * What may scroll inside a zone that scrolls: a drawing, moved under its finger without any
 * scrollbar; the devices below a removed one and the changes of an import, whose question or
 * command follows them; a text being typed; a menu open over the page.
 */
const NESTED_SCROLLERS = ".constellation-view, .diagram-viewport, .nc-removal-list, .yaml-changes, textarea, .fold-menu-body";

function deepAll(root, found = []) {
  for (const element of root.querySelectorAll("*")) {
    found.push(element);
    if (element.shadowRoot) deepAll(element.shadowRoot, found);
  }
  return found;
}
const parentOf = element => element.parentElement ?? element.getRootNode()?.host ?? null;
const named = element => (typeof element.className === "string" && element.className.trim() ? "." + element.className.trim().split(/\s+/)[0] : element.tagName.toLowerCase());

function shown(element) {
  const box = element.getBoundingClientRect();
  // What a closed fold holds keeps a box although nothing of it is drawn.
  if (!box.width || !box.height || !element.checkVisibility()) return false;
  for (let at = element; at; at = parentOf(at)) {
    const style = getComputedStyle(at);
    if (style.visibility === "hidden" || style.display === "none" || Number(style.opacity) === 0) return false;
  }
  return true;
}

function inSideScroller(element) {
  for (let at = element; at; at = parentOf(at)) if (at.matches?.(SIDE_SCROLLERS)) return true;
  return false;
}

/** A computed colour as red, green, blue (0–255) and alpha (0–1), or nothing for what cannot be read. */
function rgba(value) {
  const legacy = /^rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)$/.exec(value);
  if (legacy) return [+legacy[1], +legacy[2], +legacy[3], legacy[4] === undefined ? 1 : +legacy[4]];
  // Chrome gives a colour-mix() result as color(srgb r g b / a), each in 0–1.
  const modern = /^color\(srgb ([\d.e-]+) ([\d.e-]+) ([\d.e-]+)(?: \/ ([\d.]+))?\)$/.exec(value);
  if (modern) return [modern[1] * 255, modern[2] * 255, modern[3] * 255, modern[4] === undefined ? 1 : +modern[4]];
  return null;
}

const luminance = ([r, g, b]) => [r, g, b].map(channel => channel / 255)
  .map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
  .reduce((sum, c, index) => sum + c * [0.2126, 0.7152, 0.0722][index], 0);

/** The colour behind an element: the backgrounds of its ancestors, laid one over the other. */
function behind(element) {
  const layers = [];
  for (let at = element; at; at = parentOf(at)) {
    const style = getComputedStyle(at);
    if (style.backgroundImage !== "none") return null;
    const colour = rgba(style.backgroundColor);
    if (!colour) return null;
    if (colour[3] > 0) layers.push(colour);
    if (colour[3] >= 1) break;
  }
  let base = [255, 255, 255];
  for (const [r, g, b, a] of layers.reverse()) base = [r * a + base[0] * (1 - a), g * a + base[1] * (1 - a), b * a + base[2] * (1 - a)];
  return base;
}

/** How much an element shows through the opacity of its own and of its ancestors (1 when none fades it). */
function shownOpacity(element) {
  let opacity = 1;
  for (let at = element; at; at = parentOf(at)) opacity *= Number(getComputedStyle(at).opacity);
  return opacity;
}

/** The contrast of an element's own text, when its colours can be read; an opacity fades the text too. */
function textContrast(element, style) {
  const ink = rgba(style.color), paper = behind(element);
  if (!ink || !paper || ink[3] === 0) return null;
  const [r, g, b] = ink, a = ink[3] * shownOpacity(element);
  const seen = [r * a + paper[0] * (1 - a), g * a + paper[1] * (1 - a), b * a + paper[2] * (1 - a)];
  const [high, low] = [luminance(seen), luminance(paper)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
}

/** Text that the reader has to read (its own words, in a control that is not disabled) under its contrast. */
function textProblem(element, style, problems) {
  if (![...element.childNodes].some(node => node.nodeType === Node.TEXT_NODE && node.data.trim()) || element.closest?.("svg")
      || element.closest?.(":disabled, [aria-disabled=\"true\"]")) return;
  const contrast = textContrast(element, style);
  const size = parseFloat(style.fontSize), bold = Number(style.fontWeight) >= 700;
  const needed = size >= 24 || (bold && size >= 18.66) ? 3 : 4.5;
  if (contrast !== null && contrast < needed - 0.05) {
    problems.add("low text contrast: " + named(element) + " (" + contrast.toFixed(2) + ":1, “" + element.textContent.trim().slice(0, 24) + "”)");
  }
}

/** The zones that scroll inside another one, each named with the one around it. */
export function nestedScrollers(scope = deepAll(document).filter(shown)) {
  const scrolls = element => element.scrollHeight > element.clientHeight + 1 && element.clientHeight > 0
    && /auto|scroll/.test(getComputedStyle(element).overflowY);
  return scope.filter(element => scrolls(element) && !element.matches(NESTED_SCROLLERS)).flatMap(element => {
    for (let at = parentOf(element); at && at !== document.body && at.tagName !== "DIALOG"; at = parentOf(at)) {
      if (scrolls(at)) return [named(element) + " inside " + named(at)];
    }
    return [];
  });
}

/** The chosen controls of a group written in another weight than the ones beside them. */
function heavierChoices(scope) {
  return ["aria-pressed", "aria-selected", "aria-checked"].flatMap(state => scope.filter(element => element.getAttribute(state) === "true").flatMap(chosen => {
    const other = [...(chosen.parentElement?.children ?? [])].find(beside => beside.getAttribute(state) === "false" && beside.tagName === chosen.tagName
      && beside.className === chosen.className && shown(beside));
    const weights = other && [chosen, other].map(element => getComputedStyle(element).fontWeight);
    return weights && weights[0] !== weights[1] ? [named(chosen) + " “" + chosen.textContent.trim().slice(0, 24) + "” (" + weights.join(" beside ") + ")"] : [];
  }));
}

/** The room a frame leaves around a word, and the room a tint leaves, in pixels. */
const FRAME_ROOM = 2, TINT_ROOM = 4;
/** The equipment of a drawing: its name stands by its icon, and the frame goes around the one or the other by design. */
const DRAWN = ".diagram-node, .constellation-node, .graph-node";
/** Drawn for the pointer and for the keyboard: a page cannot put its controls in these states, so a mark stands for them. */
const TRIED = [[/:hover(?![\w-])/g, '[data-tried="hover"]'], [/:focus-visible(?![\w-])/g, '[data-tried="focus"]']];

/** Make the rules of the pointer and of the keyboard follow a mark, with the same weight; the answer gives them back. */
function markStates(roots) {
  const changed = [], read = rules => {
    for (const rule of rules) {
      if (rule.selectorText) {
        const marked = TRIED.reduce((text, [state, mark]) => text.replace(state, mark), rule.selectorText);
        if (marked !== rule.selectorText) {
          changed.push([rule, rule.selectorText]);
          rule.selectorText = marked;
        }
      }
      if (rule.cssRules?.length) read(rule.cssRules);
    }
  };
  for (const sheet of new Set(roots.flatMap(root => [...root.styleSheets, ...root.adoptedStyleSheets]))) read(sheet.cssRules);
  return () => changed.forEach(([rule, text]) => { rule.selectorText = text; });
}

/** Where the words, the dots and the boxes of a control start and end, from side to side; nothing for a control that only holds a picture. */
function heldBetween(control) {
  let left = Infinity, right = -Infinity, says = false;
  const box = control.getBoundingClientRect(), take = (from, to) => {
    if (to <= from || to <= box.left || from >= box.right) return;
    left = Math.min(left, from);
    right = Math.max(right, to);
  };
  const walk = element => {
    const style = getComputedStyle(element), dot = getComputedStyle(element, "::before"), start = element.getBoundingClientRect().left;
    if (!["none", "normal"].includes(dot.content) && dot.position === "static" && parseFloat(dot.width) > 0) {
      const from = start + parseFloat(style.borderLeftWidth) + parseFloat(style.paddingLeft);
      take(from, from + parseFloat(dot.width));
    }
    for (const node of element.childNodes) {
      if (node.nodeType === Node.TEXT_NODE && node.data.trim() && parseFloat(style.fontSize)) {
        const range = document.createRange();
        range.selectNodeContents(node);
        // What a line cuts for want of room is not drawn: the line ends with its own box.
        const line = style.overflowX === "visible" ? {left: -Infinity, right: Infinity} : element.getBoundingClientRect();
        for (const rect of range.getClientRects()) take(Math.max(rect.left, line.left), Math.min(rect.right, line.right));
        says = true;
      } else if (node.nodeType === Node.ELEMENT_NODE && node.checkVisibility() && !node.matches("svg, img, ha-icon")) {
        const inner = node.getBoundingClientRect();
        if (node.matches("input, select") || rgba(getComputedStyle(node).backgroundColor)?.[3]) {
          take(inner.left, inner.right);
          says = true;
        } else walk(node);
      }
    }
  };
  walk(control);
  return says && left < Infinity ? [left - box.left, box.right - right] : null;
}

/** What cuts the frame of a control that stands whole itself; a side that can still be scrolled cuts nothing for good. */
function cutFrame(control, reach) {
  const box = control.getBoundingClientRect();
  for (let at = parentOf(control); at && at !== document.documentElement; at = parentOf(at)) {
    const style = getComputedStyle(at);
    if (!/auto|scroll|hidden|clip/.test(style.overflowX + style.overflowY)) continue;
    const outer = at.getBoundingClientRect(), left = outer.left + at.clientLeft, top = outer.top + at.clientTop;
    const moves = /auto|scroll/.test(style.overflowX + style.overflowY);
    // The room on each side, and how much further that side can be scrolled.
    const sides = [[box.left - left, at.scrollLeft], [left + at.clientWidth - box.right, at.scrollWidth - at.clientWidth - at.scrollLeft],
      [box.top - top, at.scrollTop], [top + at.clientHeight - box.bottom, at.scrollHeight - at.clientHeight - at.scrollTop]];
    return sides.every(([room]) => room > -0.5) && sides.some(([room, further]) => room < reach - 1 && !(moves && further > 1)) ? named(at) : "";
  }
  return "";
}

/**
 * What the controls draw around themselves, when chosen, under the pointer or reached by the
 * keyboard, that touches what they hold or is cut; and the lines a bar that stays leaves beside it.
 */
export function frameProblems(scope = deepAll(document).filter(shown)) {
  const problems = new Set(), restore = markStates([document, ...new Set(scope.map(element => element.getRootNode()).filter(root => root instanceof ShadowRoot))]);
  for (const control of scope.filter(element => element.matches("button, a[href], summary, select, input, textarea, tr, [role=button]") && !element.disabled)) {
    const before = {tried: control.getAttribute("data-tried"), current: control.getAttribute("aria-current"), transition: control.style.transition};
    control.style.transition = "none";
    const rest = getComputedStyle(control).backgroundColor, held = control.matches(DRAWN) ? null : heldBetween(control);
    for (const state of ["hover", "focus", "chosen"]) {
      if (state === "chosen") control.setAttribute("aria-current", "true");
      else control.dataset.tried = state;
      const style = getComputedStyle(control), offset = parseFloat(style.outlineOffset), width = style.outlineStyle === "none" ? 0 : parseFloat(style.outlineWidth);
      const said = named(control) + " (" + state + ", “" + control.textContent.trim().slice(0, 24) + "”)";
      if (held && width && Math.min(...held) + offset < FRAME_ROOM) problems.add("frame on what it holds: " + said);
      if (held && style.backgroundColor !== rest && rgba(style.backgroundColor)?.[3] && Math.min(...held) < TINT_ROOM) problems.add("tint cut close to what it holds: " + said);
      const cut = width && offset + width > 0 && cutFrame(control, offset + width);
      if (cut) problems.add("frame cut by " + cut + ": " + said);
      if (before.tried === null) control.removeAttribute("data-tried");
      if (before.current === null) control.removeAttribute("aria-current");
      else control.setAttribute("aria-current", before.current);
    }
    control.style.transition = before.transition;
  }
  restore();
  for (const bar of scope.filter(element => getComputedStyle(element).position === "sticky")) {
    const style = getComputedStyle(bar);
    let at = parentOf(bar);
    while (at && !/auto|scroll/.test(getComputedStyle(at).overflowY)) at = parentOf(at);
    if (!at) continue;
    const around = getComputedStyle(at);
    // The browser keeps a bar inside the padding of what scrolls: the lines would pass beside it. A
    // bar given a distance of its own floats over them on purpose.
    if (parseFloat(style.top) === 0 && parseFloat(around.paddingTop) > 1) problems.add("lines show above a bar that stays: " + named(bar) + " in " + named(at));
    if (parseFloat(style.bottom) === 0 && parseFloat(around.paddingBottom) > 1) problems.add("lines show under a bar that stays: " + named(bar) + " in " + named(at));
  }
  return [...problems];
}

/** A drawing is moved by its own gestures and says itself what goes on past its edges; the names of the sources that have no room are counted beside their line. */
const TOLD_OTHERWISE = ".constellation-view, .diagram-viewport, .graph-stage, .stage-edge, .source-names";

/** The words below the bottom edge of what shows them that nothing brings into view: no zone around them scrolls. */
export function outOfReach(scope = deepAll(document).filter(shown)) {
  const found = new Set();
  for (const element of scope) {
    if (![...element.childNodes].some(node => node.nodeType === Node.TEXT_NODE && node.data.trim())) continue;
    const top = element.getBoundingClientRect().top;
    for (let zone = element; ; zone = parentOf(zone)) {
      // A window stands over the page: what is around it in the document cuts nothing of it.
      const over = !!zone && (zone.matches(":modal, :popover-open") || getComputedStyle(zone).position === "fixed");
      const overflow = zone ? getComputedStyle(zone).overflowY : "visible", scrolls = /auto|scroll/.test(overflow);
      if (!zone || (over && !scrolls)) {
        const edge = overflow === "visible" ? innerHeight : Math.min(innerHeight, zone.getBoundingClientRect().bottom);
        if (top >= edge && (over || document.scrollingElement.scrollHeight <= innerHeight + 1)) found.add("out of reach: “" + element.textContent.trim().slice(0, 40) + "” stands below the window");
        break;
      }
      if (zone.matches(TOLD_OTHERWISE)) break;
      if (overflow === "visible") continue;
      if (over || (scrolls && zone.scrollHeight > zone.clientHeight + 1)) break;
      if (top >= zone.getBoundingClientRect().bottom) {
        found.add("out of reach: “" + element.textContent.trim().slice(0, 40) + "” stands below " + named(zone));
        break;
      }
    }
  }
  return [...found];
}

/** Bring to its end what plays once, a view that comes in for instance: a busy machine may still be at its first image. */
function finishEntrances(all) {
  for (const root of [document, ...all.map(element => element.shadowRoot).filter(Boolean)]) {
    for (const animation of root.getAnimations()) if (Number.isFinite(animation.effect?.getComputedTiming().endTime)) animation.finish();
  }
}

/**
 * The problems of the screen in view, each as a short sentence; empty when the layout holds.
 * `contrastOnly` keeps the contrast of text alone, for a drawing made to scroll in its stage
 * and whose targets are checked by its own rules (the constellation).
 */
/**
 * What changes height while the icons are not drawn. Home Assistant draws an icon a moment after
 * it is asked: a place it does not hold yet moves the page under its reader once it is there.
 */
export function iconShifts(scope = deepAll(document).filter(shown)) {
  const icons = scope.filter(element => element.localName === "ha-icon" && element.shadowRoot);
  const others = scope.filter(element => element.localName !== "ha-icon" && element.getRootNode().host?.localName !== "ha-icon" && !(element instanceof SVGElement));
  const heights = others.map(element => element.getBoundingClientRect().height), drawings = icons.map(icon => [...icon.shadowRoot.childNodes]);
  for (const icon of icons) icon.shadowRoot.replaceChildren();
  const moved = others.filter((element, index) => Math.abs(element.getBoundingClientRect().height - heights[index]) > 0.6);
  icons.forEach((icon, index) => icon.shadowRoot.replaceChildren(...drawings[index]));
  return [...new Set(moved.map(element => "changes height once its icon is drawn: " + named(element)))];
}

export function layoutProblems({contrastOnly = false} = {}) {
  const all = deepAll(document);
  finishEntrances(all);
  const dialog = all.filter(element => element.tagName === "DIALOG" && element.open).at(-1);
  const scope = (dialog ? deepAll(dialog) : all).filter(shown);
  const problems = new Set();
  for (const element of scope) {
    const box = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    if (contrastOnly) {
      textProblem(element, style, problems);
      continue;
    }
    if (box.right > innerWidth + 1 && !inSideScroller(element)) problems.add("beyond the right edge: " + named(element) + " (" + Math.round(box.right) + " px)");
    if (["auto", "scroll"].includes(style.overflowX) && element.scrollWidth > element.clientWidth + 1 && !inSideScroller(element)) {
      problems.add("scrolls sideways: " + named(element) + " (" + element.scrollWidth + " in " + element.clientWidth + " px)");
    }
    if (element.matches('button, a[href], select, input:not([type="checkbox"]):not([type="radio"]), [role="button"]') && !element.disabled
        && (box.width < 24 || box.height < 24)) {
      problems.add("target under 24 px: " + named(element) + " (" + Math.round(box.width) + " × " + Math.round(box.height) + ")");
    }
    textProblem(element, style, problems);
    // A word of letters and digits that stands on two lines was cut to fit.
    for (const node of element.childNodes) {
      if (node.nodeType !== Node.TEXT_NODE || !node.data.trim()) continue;
      for (const word of node.data.matchAll(/[\p{L}\p{N}][\p{L}\p{N}.:’']{3,}/gu)) {
        const range = document.createRange();
        range.setStart(node, word.index);
        range.setEnd(node, word.index + word[0].length);
        const lines = new Set([...range.getClientRects()].filter(rect => rect.width > 0).map(rect => Math.round(rect.top)));
        // After a soft hyphen the browser counts the hyphen it draws, on the line above, with the word.
        if (lines.size > (node.data[word.index - 1] === "\u00ad" ? 2 : 1)) problems.add("word cut in two: “" + word[0] + "” in " + named(element));
      }
    }
  }
  if (!contrastOnly) for (const choice of heavierChoices(scope)) problems.add("chosen in another weight: " + choice);
  if (!contrastOnly) for (const nested of nestedScrollers(scope)) problems.add("scrolls inside a scrolling zone: " + nested);
  if (!contrastOnly) for (const frame of frameProblems(scope)) problems.add(frame);
  if (!contrastOnly) for (const lost of [...outOfReach(scope), ...iconShifts(scope)]) problems.add(lost);
  // The note of a window's footer says why a button stays greyed: it must be read, at any width.
  if (dialog) {
    for (const note of deepAll(dialog).filter(element => element.classList?.contains("nc-dialog-note"))) {
      if (!note.hidden && note.textContent.trim() && !shown(note)) problems.add("footer note hidden: " + note.textContent.trim().slice(0, 40));
    }
  }
  if (document.scrollingElement.scrollWidth > innerWidth + 1) problems.add("the page scrolls sideways (" + document.scrollingElement.scrollWidth + " px)");
  return [...problems];
}
