// Layout rules of a phone-width screen, evaluated in the panel fixture by the Chrome bench.
// A screen is checked as the reader sees it: the open window when there is one, the page
// otherwise. Seven rules, each named in its report:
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
// - no zone scrolls inside another one, but the few listed below with their reason.
const SIDE_SCROLLERS = 'nav, [role="tablist"], .nc-dialog-tabs, .breadcrumb, .tools-path, .view-path, .quality-strip, .echarts-host, .view-switch, .graph-legend, .agent-file';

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
  // The note of a window's footer says why a button stays greyed: it must be read, at any width.
  if (dialog) {
    for (const note of deepAll(dialog).filter(element => element.classList?.contains("nc-dialog-note"))) {
      if (!note.hidden && note.textContent.trim() && !shown(note)) problems.add("footer note hidden: " + note.textContent.trim().slice(0, 40));
    }
  }
  if (document.scrollingElement.scrollWidth > innerWidth + 1) problems.add("the page scrolls sideways (" + document.scrollingElement.scrollWidth + " px)");
  return [...problems];
}
