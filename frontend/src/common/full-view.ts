/**
 * Shows an element on the whole screen, and brings it back in its place.
 *
 * The browser's own full screen comes first. Where a page is not given it (an iPhone, and the
 * Home Assistant app on it) or where it is refused, the element covers the page instead: it goes
 * to the top layer, above every container that would clip it, and stays in its place in the page.
 */
class FullView {
  /** Whether the element takes the whole screen now. */
  shown = false;
  private covering = false;

  constructor(private readonly host: HTMLElement, private readonly changed: () => void) {
    host.addEventListener("fullscreenchange", event => {
      if (event.composedPath()[0] === host) this.settle(host.matches(":fullscreen"));
    });
  }

  async toggle() {
    if (this.shown) { this.leave(); return; }
    if (document.fullscreenEnabled) {
      try {
        await this.host.requestFullscreen();
        return;
      } catch { console.debug("[ha_network_center] Full screen refused by the browser: covering the page"); }
    }
    this.cover(true);
  }

  /** Back to the page; nothing happens when the element is already there. */
  leave() {
    if (this.covering) this.cover(false);
    else if (this.shown && document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
  }

  private cover(on: boolean) {
    this.covering = on;
    this.host.toggleAttribute("data-covering", on);
    if (on) {
      this.host.setAttribute("popover", "manual");
      // A browser without a top layer for it keeps the element fixed over the page (see the styles).
      if (this.host.isConnected) this.host.showPopover?.();
      window.addEventListener("keydown", this.escape);
    } else {
      // A browser that knows no popover (an iPhone before iOS 17) refuses the very question: it showed none.
      let open = false;
      try { open = this.host.isConnected && this.host.matches(":popover-open"); } catch { open = false; }
      if (open) this.host.hidePopover();
      this.host.removeAttribute("popover");
      window.removeEventListener("keydown", this.escape);
    }
    this.settle(on);
  }

  /** Escape leaves the covered page, as it leaves the browser's full screen; an open window keeps it for itself. */
  private readonly escape = (event: KeyboardEvent) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (event.composedPath().some(element => element instanceof HTMLDialogElement && element.open)) return;
    event.preventDefault();
    this.cover(false);
  };

  private settle(shown: boolean) {
    if (shown === this.shown) return;
    this.shown = shown;
    console.debug("[ha_network_center] Full screen: shown=%s, covering=%s", shown, this.covering);
    this.changed();
  }
}
