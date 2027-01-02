// The navigation of one view: the view shown, the view each tab of several views opens again,
// and, in the sidebar panel, the place written in the page address with the browser history it
// makes: the view, the section of that view and the state of the list of devices. The view reads
// where it is; only this object changes it. What a change draws, closes or loads stays the view's.

/** A view of the network or a page of the panel. */
type ShownView = TopologyView | PanelPage;

/** What the address names inside a view: a section of Administration or Configuration, and a state of the list of devices. */
interface PlaceInside {
  section?: string;
  category?: string;
}

/** A place of the panel an address names. */
interface PanelPlace extends PlaceInside {
  view: ShownView;
}

/** The page address and its history, replaceable so that the navigation is tested without a browser. */
interface PageAddress {
  /** The address of the page now. */
  href(): string;
  /** The place of this address among the history steps of the panel; undefined for a step the panel did not make. */
  step(): number | undefined;
  /** Rewrites the address without a new history step. */
  replace(href: string, step: number): void;
  /** Writes the address as a new history step. */
  push(href: string, step: number): void;
  /** Goes that many steps through the history, forward for a positive number. */
  go(steps: number): void;
}

/** The step is kept in the state of the history, beside what Home Assistant keeps there for its own windows. */
const stepKey = "network_center_step";
const browserPageAddress: PageAddress = {
  href: () => location.href,
  step: () => {
    const step = (history.state as Record<string, unknown> | null)?.[stepKey];
    return typeof step === "number" && Number.isSafeInteger(step) ? step : undefined;
  },
  replace: (href, step) => history.replaceState({...history.state, [stepKey]: step}, "", href),
  push: (href, step) => history.pushState({...history.state, [stepKey]: step}, "", href),
  go: steps => history.go(steps),
};

/** The name of the devices to sort in an address, which the notifications of new devices carry. */
const newDevicesCategory = "new_devices";

class ViewNavigation {
  private shown: ShownView;
  private readonly lastInGroup: Record<PanelViewGroup, TopologyView> = {topology: "topology"};
  // The place last written to the address; undefined until the first writing.
  private written?: PanelPlace;
  // The address named a view the panel does not have, until that is said.
  private unknownNamed = false;
  /** The history step in view. */
  step = 0;

  constructor(
    first: ShownView,
    /** The views of the network the panel can open; its pages are always known. */
    private readonly views: readonly string[],
    private readonly address: PageAddress = browserPageAddress,
  ) {
    this.shown = first;
  }

  /** The view shown. */
  get view(): ShownView { return this.shown; }

  /**
   * Shows `view`, and remembers it as the one its tab opens again. Returns whether the view
   * changed; the caller draws, closes or loads what the change asks.
   */
  go(view: ShownView): boolean {
    const group = isPanelPage(view) ? undefined : panelViewGroup(view);
    if (group) this.lastInGroup[group] = view as TopologyView;
    if (view === this.shown) return false;
    this.shown = view;
    return true;
  }

  /** The view a tab opens: the last one shown among the views of that tab, else `view`. */
  tabTarget(view: TopologyView): TopologyView {
    const group = panelViewGroup(view);
    return group ? this.lastInGroup[group] : view;
  }

  /**
   * The view a name of the address stands for, when the panel has it. The list of devices had
   * a view of its own (`inventory`), which the addresses of notifications and bookmarks still
   * name: it is a section of Administration.
   */
  private viewNamed(named: string | null): ShownView | undefined {
    if (named === "inventory") return "administration";
    return isPanelPage(named) || (named !== null && this.views.includes(named)) ? named as ShownView : undefined;
  }

  /**
   * The place the page address names, when the panel has its view. The devices to sort are
   * named by their category alone in the addresses of notifications and of earlier versions.
   */
  fromAddress(): PanelPlace | undefined {
    const named = new URL(this.address.href()).searchParams, view = this.viewNamed(named.get("view"));
    if (!view) return undefined;
    const category = named.get("category") ?? undefined;
    const devices = named.get("view") === "inventory" || (view === "administration" && category === newDevicesCategory);
    return {view, section: devices ? "equipment" : named.get("section") ?? undefined, category};
  }

  /** Whether the address holds that place, as it was last written. */
  private holds(place: PanelPlace) {
    const {written} = this;
    return !!written && written.view === place.view && written.section === place.section && written.category === place.category;
  }

  /**
   * Writes the place shown into the page address. The first writing rewrites the address the
   * panel opened with, so that Back leaves the panel; then a change of view is a history step,
   * and so is a change inside it that a command asked (`step`), so that Back and Forward go
   * through them. Any other change inside a view (a state of a list, what the keyboard moves
   * through) rewrites the address. An equipment the opening address named is read once: it
   * leaves the address at the first change, unless that change shows that very equipment
   * (`keep`). An address naming a view the panel does not have
   * opens the default view, and `takeNotice` says so once. Returns whether a step was made.
   */
  writeAddress(inside: PlaceInside = {}, {step = false, keep = false} = {}): boolean {
    const place: PanelPlace = {view: this.shown, section: inside.section, category: inside.category};
    if (this.holds(place)) return false;
    const url = new URL(this.address.href());
    const named = url.searchParams.get("view"), first = this.written === undefined;
    if (first && named && named !== this.shown && !this.viewNamed(named)) {
      console.warn("[ha_network_center] Unknown panel view in the address: default view opened");
      this.unknownNamed = true;
    }
    url.searchParams.set("view", this.shown);
    for (const key of ["section", "category"] as const) {
      const value = inside[key];
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    if (first) this.step = this.address.step() ?? this.step;
    else if (!keep) url.searchParams.delete("equipment");
    const pushes = !first && (step || this.written?.view !== this.shown);
    if (pushes) this.address.push(url.href, ++this.step);
    else this.address.replace(url.href, this.step);
    this.written = place;
    return pushes;
  }

  /**
   * Back or Forward restored an address, or Home Assistant went to one: the place it names, when
   * it is another one the panel has. Nothing is followed until `follow` says so.
   */
  addressed(): PanelPlace | undefined {
    const place = this.fromAddress();
    return place && !this.holds(place) ? place : undefined;
  }

  /**
   * The address read last is followed: opening what it names adds no step, and writes it as the
   * panel does. Returns whether Home Assistant made a step of its own to go there.
   */
  follow(): boolean {
    const step = this.address.step();
    this.step = step ?? this.step + 1;
    this.written = undefined;
    return step === undefined;
  }

  /** The address Back or Forward restored is not followed: goes back to the one of the place in view. Returns whether it can. */
  stay(): boolean {
    const step = this.address.step();
    if (step === undefined || step === this.step) return false;
    this.address.go(this.step - step);
    return true;
  }

  /** The panel left the page: the next writing is a first one again. */
  forgetAddress() {
    this.written = undefined;
  }

  /** Whether the opening address named a view the panel does not have, said once. */
  takeNotice(): boolean {
    const notice = this.unknownNamed;
    this.unknownNamed = false;
    return notice;
  }
}
