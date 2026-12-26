// One scrollbar at a time: once a mouse is there, the zone that scrolls under it, or around the
// focus of the keyboard, shows its bar, and the others keep theirs out of sight. A touch screen,
// whose bars show by themselves while a finger scrolls, keeps its own.

const scrollbarStyles = `
      * {scrollbar-width:thin}
      @media (forced-colors:none) {
        :host([data-mouse]) * {scrollbar-color:transparent transparent}
        :host([data-mouse]) [data-scroll-shown] {scrollbar-color:var(--scrollbar-thumb-color,color-mix(in srgb,var(--primary-text-color,CanvasText) 38%,transparent)) transparent}
      }
`;

/** The zone whose bar shows, whatever the view it belongs to: one on the page. */
let shownScroller: Element | undefined;

/** The innermost of these elements that has more to show than its height. */
function scrollerAmong(path: EventTarget[]) {
  for (const element of path) {
    if (!(element instanceof HTMLElement) || element.scrollHeight <= element.clientHeight + 1 || !element.clientHeight) continue;
    if (/auto|scroll/.test(getComputedStyle(element).overflowY)) return element;
  }
  return undefined;
}

function showScrollbar(scroller?: Element) {
  if (scroller === shownScroller) return;
  shownScroller?.removeAttribute("data-scroll-shown");
  scroller?.setAttribute("data-scroll-shown", "");
  shownScroller = scroller;
}

/** Follows the pointer and the focus over a view, its windows included. */
function bindScrollbars(root: ShadowRoot) {
  const follow = (event: Event) => showScrollbar(scrollerAmong(event.composedPath()));
  root.addEventListener("pointerover", event => {
    if ((event as PointerEvent).pointerType !== "mouse") return;
    root.host.toggleAttribute("data-mouse", true);
    follow(event);
  });
  // With a mouse, the zone under the pointer counts, not the one that took the focus.
  root.addEventListener("focusin", event => { if ((event.composedPath()[0] as Element).matches?.(":focus-visible")) follow(event); });
  root.host.addEventListener("pointerleave", () => showScrollbar());
}
