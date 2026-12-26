// The bar of a drawing. The schematic, the constellation and the map share it, so that a control
// keeps its place, its icon and its name whatever is drawn.

/** One control of a drawing: its icon shows it, its label names it in the tooltip and aloud. */
interface DrawingControl {
  /** Names the control in the page (`data-map-key`), the same in the three drawings. */
  key: string;
  icon: string;
  label: string;
  run: () => void;
  pressed?: boolean;
  disabled?: boolean;
}

/** What the zoom of a drawing does: it differs from one drawing to the next, never where it stands. */
interface DrawingZoom {
  out: () => void;
  fit: () => void;
  in: () => void;
  /** The drawing is fitted to its stage. */
  fitted?: boolean;
  /** What fitting leaves out, added to the name of its control. */
  note?: string;
  atLeast?: boolean;
  atMost?: boolean;
}

/** Gives a place these children in this order, moving only those that are not there yet: what has the focus keeps it. */
function keepChildren(place: HTMLElement, wanted: readonly HTMLElement[]) {
  wanted.forEach((element, index) => {
    if (place.children[index] !== element) place.insertBefore(element, place.children[index] ?? null);
  });
  while (place.children.length > wanted.length) place.lastElementChild!.remove();
}

/** What is particular to the drawing first, its layout; then the zoom, the whole drawing in its stage and the whole screen. */
class DrawingBar {
  readonly element = document.createElement("div");
  private readonly own = document.createElement("div");
  private readonly sight = document.createElement("div");

  constructor() {
    this.element.className = "drawing-bar";
    this.own.className = "drawing-own";
    this.sight.className = "drawing-zoom";
    this.sight.setAttribute("role", "group");
    this.element.append(this.own, this.sight);
  }

  show(messages: TopologyMessages, own: readonly DrawingControl[], zoom: DrawingZoom, full?: HTMLButtonElement) {
    const o = messages.constellation;
    this.sight.setAttribute("aria-label", o.zoom);
    this.fill(this.own, own);
    this.fill(this.sight, [
      {key: "zoom-out", icon: "mdi:minus", label: o.zoom_out, run: zoom.out, disabled: zoom.atLeast},
      {key: "fit", icon: "mdi:fit-to-page-outline", label: [o.fit, zoom.note].filter(Boolean).join(" · "), run: zoom.fit, pressed: zoom.fitted},
      {key: "zoom-in", icon: "mdi:plus", label: o.zoom_in, run: zoom.in, disabled: zoom.atMost},
    ], full);
  }

  /** Nothing is drawn: nothing to zoom nor to lay out; the whole screen is left the same way it was entered. */
  clear(full?: HTMLButtonElement) {
    this.fill(this.own, []);
    this.fill(this.sight, [], full);
  }

  /** One control of the bar, by its key. */
  control(key: string) {
    return this.element.querySelector<HTMLButtonElement>(`button[data-map-key="${key}"]`);
  }

  private fill(place: HTMLElement, controls: readonly DrawingControl[], last?: HTMLElement) {
    const buttons = controls.map(({key, icon, label, run, pressed, disabled}) => {
      const button = place.querySelector<HTMLButtonElement>(`button[data-map-key="${key}"]`) ?? this.build(key);
      const image = button.firstElementChild!;
      if (image.getAttribute("icon") !== icon) image.setAttribute("icon", icon);
      button.title = label;
      button.setAttribute("aria-label", label);
      if (pressed === undefined) button.removeAttribute("aria-pressed");
      else button.setAttribute("aria-pressed", String(pressed));
      button.disabled = !!disabled;
      button.onclick = run;
      return button;
    });
    keepChildren(place, last ? [...buttons, last] : buttons);
    place.hidden = !place.childElementCount;
  }

  private build(key: string) {
    const button = document.createElement("button"), image = document.createElement("ha-icon");
    button.type = "button";
    button.dataset.mapKey = key;
    image.setAttribute("aria-hidden", "true");
    button.append(image);
    return button;
  }
}
