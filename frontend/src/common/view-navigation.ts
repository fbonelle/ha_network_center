// The navigation of one view: the view shown, the view each tab of several views opens again,
// and, in the sidebar panel, the view written in the page address with the browser history it
// makes. The view reads where it is; only this object changes it. What a change draws, closes
// or loads stays the view's.

/** A view of the network or a page of the panel. */
type ShownView = TopologyView | PanelPage;

/** The page address and its history, replaceable so that the navigation is tested without a browser. */
interface PageAddress {
  /** The address of the page now. */
  href(): string;
  /** Rewrites the address without a new history step. */
  replace(href: string): void;
  /** Writes the address as a new history step. */
  push(href: string): void;
}

const browserPageAddress: PageAddress = {
  href: () => location.href,
  replace: href => history.replaceState(history.state, "", href),
  push: href => history.pushState(history.state, "", href),
};

class ViewNavigation {
  private shown: ShownView;
  private readonly lastInGroup: Record<PanelViewGroup, TopologyView> = {topology: "topology"};
  // The view last written to the address; undefined until the first writing.
  private written?: string;
  // The address named a view the panel does not have, until that is said.
  private unknownNamed = false;
  // The address last read named the list of devices by the view it once had, until the panel has opened that section.
  private devicesNamed = false;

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

  /** The view the page address names, when the panel has it. */
  fromAddress(): ShownView | undefined {
    const named = new URL(this.address.href()).searchParams.get("view");
    this.devicesNamed = named === "inventory";
    return this.viewNamed(named);
  }

  /** Whether the address last read named the list of devices, said once: the panel then opens that section. */
  takeDevices(): boolean {
    const named = this.devicesNamed;
    this.devicesNamed = false;
    return named;
  }

  /**
   * Writes the view shown into the page address. The first writing rewrites the address the
   * panel opened with, so that Back leaves the panel; each later change of view is a history
   * step, so that Back and Forward move between views. An equipment the opening address named
   * is read once, as is a category of the inventory: both leave the address at the first
   * change of view. An address naming a view the panel does not have opens the default view,
   * and `takeNotice` says so once.
   */
  writeAddress() {
    if (this.shown === this.written) return;
    const url = new URL(this.address.href());
    const named = url.searchParams.get("view");
    if (this.written === undefined && named && named !== this.shown && !this.viewNamed(named)) {
      console.warn("[ha_network_center] Unknown panel view in the address: default view opened");
      this.unknownNamed = true;
    }
    url.searchParams.set("view", this.shown);
    if (this.written !== undefined) for (const opening of ["equipment", "category"]) url.searchParams.delete(opening);
    if (this.written === undefined) this.address.replace(url.href);
    else this.address.push(url.href);
    this.written = this.shown;
  }

  /**
   * Back or Forward restored an address: the view it names, when it is another one the panel
   * has. That view counts as written, so that opening it adds no history step.
   */
  followAddress(): ShownView | undefined {
    const view = this.fromAddress();
    if (!view || view === this.shown) return undefined;
    this.written = view;
    return view;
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
