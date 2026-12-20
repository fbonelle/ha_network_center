// Layout rules of a phone-width screen, evaluated in the panel fixture by the Chrome bench.
// A screen is checked as the reader sees it: the open window when there is one, the page
// otherwise. Four rules, each named in its report:
// - nothing stands beyond the right edge of the window, and nothing scrolls sideways, but
//   the strips made to (the tab bar, a tab list, a path);
// - no word is cut in the middle to fit its line;
// - every control offers a target of at least 24 × 24 px;
// - a window that says why its action waits (the note of its footer) shows that sentence.
const SIDE_SCROLLERS = 'nav, [role="tablist"], .nc-dialog-tabs, .breadcrumb, .tools-path, .view-path, .quality-strip, .echarts-host';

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
  if (!box.width || !box.height) return false;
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

/** The problems of the screen in view, each as a short sentence; empty when the layout holds. */
export function layoutProblems() {
  const all = deepAll(document);
  const dialog = all.filter(element => element.tagName === "DIALOG" && element.open).at(-1);
  const scope = (dialog ? deepAll(dialog) : all).filter(shown);
  const problems = new Set();
  for (const element of scope) {
    const box = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    if (box.right > innerWidth + 1 && !inSideScroller(element)) problems.add("beyond the right edge: " + named(element) + " (" + Math.round(box.right) + " px)");
    if (["auto", "scroll"].includes(style.overflowX) && element.scrollWidth > element.clientWidth + 1 && !inSideScroller(element)) {
      problems.add("scrolls sideways: " + named(element) + " (" + element.scrollWidth + " in " + element.clientWidth + " px)");
    }
    if (element.matches('button, a[href], select, input:not([type="checkbox"]):not([type="radio"]), [role="button"]') && !element.disabled
        && (box.width < 24 || box.height < 24)) {
      problems.add("target under 24 px: " + named(element) + " (" + Math.round(box.width) + " × " + Math.round(box.height) + ")");
    }
    // A word of letters and digits that stands on two lines was cut to fit.
    for (const node of element.childNodes) {
      if (node.nodeType !== Node.TEXT_NODE || !node.data.trim()) continue;
      for (const word of node.data.matchAll(/[\p{L}\p{N}][\p{L}\p{N}.:’']{3,}/gu)) {
        const range = document.createRange();
        range.setStart(node, word.index);
        range.setEnd(node, word.index + word[0].length);
        const lines = new Set([...range.getClientRects()].filter(rect => rect.width > 0).map(rect => Math.round(rect.top)));
        if (lines.size > 1) problems.add("word cut in two: “" + word[0] + "” in " + named(element));
      }
    }
  }
  // The note of a window's footer says why a button stays greyed: it must be read, at any width.
  if (dialog) {
    for (const note of deepAll(dialog).filter(element => element.classList?.contains("nc-dialog-note"))) {
      if (!note.hidden && note.textContent.trim() && !shown(note)) problems.add("footer note hidden: " + note.textContent.trim().slice(0, 40));
    }
  }
  if (document.scrollingElement.scrollWidth > innerWidth + 1) problems.add("the page scrolls sideways (" + document.scrollingElement.scrollWidth + " px)");
  return [...problems];
}
