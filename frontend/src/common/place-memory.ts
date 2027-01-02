// What Back and Forward give back beyond the address: where each zone of the page was scrolled and
// the control the reader was using, for each step of the history the panel made. Nothing of it is
// stored: a page loaded again starts at its top.

/** Every element in view of a page and of the views it embeds. */
function shownElements(page: ShadowRoot, found: Element[] = []): Element[] {
  for (const element of page.querySelectorAll("*")) {
    if (element.shadowRoot && element.getClientRects().length) shownElements(element.shadowRoot, found);
    found.push(element);
  }
  return found;
}

class PlaceMemory {
  private readonly places = new Map<number, {scrolled: Map<Element, [number, number]>; control?: ControlMark}>();

  /** Keeps how the page stands at a step that is being left. */
  keep(step: number, page: ShadowRoot) {
    const scrolled = new Map<Element, [number, number]>();
    for (const element of shownElements(page)) if (element.scrollTop || element.scrollLeft) scrolled.set(element, [element.scrollTop, element.scrollLeft]);
    this.places.set(step, {scrolled, control: markFocus()});
  }

  /** A new step takes the place of those that followed the one it was made from. */
  begin(step: number) {
    for (const known of [...this.places.keys()]) if (known >= step) this.places.delete(known);
  }

  /** Gives the page back as it stood at a step, once it is drawn. */
  restore(step: number, page: ShadowRoot) {
    const place = this.places.get(step);
    if (!place) return;
    const control = place.control && markedControl(place.control, false);
    // The section opened from a list of tabs is no longer the chosen one: the chosen tab takes the focus.
    (control?.getAttribute("role") === "tab" ? control.closest('[role="tablist"]')?.querySelector<HTMLElement>('[aria-selected="true"]') : control)
      ?.focus({preventScroll: true});
    // After what the drawing itself brings into view.
    requestAnimationFrame(() => {
      for (const element of shownElements(page)) {
        const [top, left] = place.scrolled.get(element) ?? [0, 0];
        if (element.scrollTop !== top) element.scrollTop = top;
        if (element.scrollLeft !== left) element.scrollLeft = left;
      }
    });
  }

  forget() { this.places.clear(); }
}
