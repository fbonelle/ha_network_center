// What goes with a drawing (schematic, constellation, map) and where it stands. In the panel it is
// one line for the three: what asks for an answer, the search, the display settings, then the bar
// of the drawing. On a wide panel that line continues the one of the views and the record of the
// selection opens over the drawing; on a narrow one it stands under it. On the whole screen and in
// a card, the bar stands just above the drawing.

interface LanTopologyView {
  arrangeDrawing: typeof lanTopologyArrangeDrawing;
  drawingPlaces: typeof lanTopologyDrawingPlaces;
  stageCover: typeof lanTopologyStageCover;
  renderDrawingNotice: typeof lanTopologyRenderDrawingNotice;
  labelViewSettings: typeof lanTopologyLabelViewSettings;
  leaveDrawingEmpty: typeof lanTopologyLeaveDrawingEmpty;
}

LanTopologyView.prototype.arrangeDrawing = lanTopologyArrangeDrawing;
LanTopologyView.prototype.drawingPlaces = lanTopologyDrawingPlaces;
LanTopologyView.prototype.stageCover = lanTopologyStageCover;
LanTopologyView.prototype.renderDrawingNotice = lanTopologyRenderDrawingNotice;
LanTopologyView.prototype.labelViewSettings = lanTopologyLabelViewSettings;
LanTopologyView.prototype.leaveDrawingEmpty = lanTopologyLeaveDrawingEmpty;

/** The views that draw the network on a stage. */
const drawingViews: ReadonlySet<string> = new Set(["diagram", "network_map", "network_graph"]);

/** Where what goes with a drawing stands: on the line of the views, on a line of its own under it, or just above the drawing. */
type DrawingPlace = "line" | "row" | "above";

/** Puts the search, the display settings and the bar of a drawing where the panel, its width and the whole screen ask for them. */
function lanTopologyArrangeDrawing(this: LanTopologyView) {
  this.drawingRow.hidden = !drawingViews.has(this.view);
  if (this.drawingRow.hidden) return;
  const embedded = this.hasAttribute("data-embedded");
  const place: DrawingPlace = !embedded || this.fullScreen.shown ? "above"
    : getComputedStyle(this.workspace).getPropertyValue("--wide-inspector").trim() === "1" ? "line" : "row";
  if (place !== this.drawingPlace) {
    this.drawingPlace = place;
    // What has the focus keeps it: a search being typed, the control that takes the whole screen.
    const active = (this.drawingTools.getRootNode() as ShadowRoot).activeElement ?? this.shadowRoot!.activeElement;
    const focused = active instanceof HTMLElement && [this.drawingTools, this.workspace].some(part => part.contains(active)) ? active : undefined;
    const inPanel = place !== "above";
    this.drawingTools.toggleAttribute("data-shown", inPanel);
    this.drawingTools.toggleAttribute("data-narrow", place === "row");
    this.viewSettings.open = false;
    this.viewSettings.classList.toggle("fold-menu", inPanel);
    if (inPanel) {
      // On a narrow panel what asks for an answer stands on the drawing: the line keeps its room (see renderDrawingNotice).
      keepChildren(this.drawingTools, [...(place === "line" ? [this.drawingNotice] : []), this.drawingPath, this.search, this.viewSettings, this.drawingBar.element]);
    } else {
      this.deviceControls.prepend(this.search);
      if (drawingViews.has(this.fixedView ?? "")) this.drawingRow.before(this.viewSettings);
      keepChildren(this.drawingRow, [this.drawingPath, this.drawingBar.element]);
      this.drawingNotice.remove();
      this.recordPath.replaceChildren();
    }
    if (focused?.isConnected) focused.focus({preventScroll: true});
    console.debug("[ha_network_center] Controls of the drawing: place=%s", place);
  }
  // Attaching the selection elsewhere waits behind More, with the other commands of its record.
  if (embedded && this.moveButton.parentElement !== this.detailExtras) this.detailExtras.append(this.moveButton);
  this.graphNamesLabel.textContent = this.messages.graph.names;
  // The filters in use are counted on their button: they are out of sight once it is closed.
  const used = [this.statusFilter.value, this.linkFilter.value].filter(Boolean).length;
  this.labelViewSettings(place === "above" ? "fold" : place === "row" ? "icon" : "menu", used);
  this.viewSettings.hidden = place === "above" && (this.view === "network_graph" || (this.view === "diagram" && !!this.config.compact));
}

/** Where a drawing puts its controls and the path to its selection. */
function lanTopologyDrawingPlaces(this: LanTopologyView): DrawingPlaces {
  const inPanel = this.drawingPlace !== "above";
  // In the panel the path to the selection stands in its record; without a selection it only matters as the way back from a branch.
  const path = inPanel && this.selection ? this.recordPath : this.drawingPath;
  for (const other of [this.recordPath, this.drawingPath]) if (other !== path) other.replaceChildren();
  return {bar: this.drawingBar, path, panel: this.hasAttribute("data-embedded"), wayBackOnly: inPanel && !this.selection,
    full: this.fullView.hidden ? undefined : this.fullView, covered: this.stageCover()};
}

/** Nothing to draw: nothing to zoom, to lay out nor to follow back. */
function lanTopologyLeaveDrawingEmpty(this: LanTopologyView) {
  this.list.textContent = this.messages.no_devices_to_display;
  const {bar, path, full} = this.drawingPlaces();
  bar.clear(full);
  path.replaceChildren();
}

/** The width of the stage, at its right, that the record of the selection stands over. */
function lanTopologyStageCover(this: LanTopologyView) {
  const record = this.detailRegion;
  if (!this.hasAttribute("data-embedded") || !drawingViews.has(this.view) || record.hidden || record.parentElement !== this.workspace) return 0;
  return Math.max(0, Math.round(this.workspace.getBoundingClientRect().right - record.getBoundingClientRect().left));
}

/**
 * What a drawing of the panel asks for: the clients to place, counted on one button whose tooltip
 * says the whole sentence. It ends the line of the views, or stands at the foot of the drawing on a
 * narrow panel, at the same place in the three drawings; the whole screen leaves it out.
 */
function lanTopologyRenderDrawingNotice(this: LanTopologyView, nodes: TopologyNode[]) {
  const waiting = this.hasAttribute("data-embedded") && this.drawingPlace !== "above" ? nodes.filter(isWaitingPlacement) : [];
  const button = this.drawingNotice, o = this.messages.constellation, focused = (button.getRootNode() as ShadowRoot | Document).activeElement === button;
  button.hidden = !waiting.length;
  if (!waiting.length) return;
  const summary = unplacedSummary(this.messages.home, this.locale.language, countUnplaced(nodes));
  button.textContent = this.plural(pluralForms(o, "to_attach"), waiting.length);
  button.title = summary;
  button.setAttribute("aria-label", button.textContent + " · " + summary);
  button.onclick = () => this.openWaitingPlacement(waiting.map(node => node.node_id));
  if (this.drawingPlace !== "row") return;
  const stage = this.view === "diagram" ? this.diagramStage : this.list.querySelector<HTMLElement>(".constellation-frame,.graph-stage");
  if (!stage || button.parentElement === stage) return;
  if (this.view === "diagram") this.diagramLegend.before(button);
  else stage.append(button);
  if (focused) button.focus({preventScroll: true});
}

/**
 * Names the display settings of a view: a fold above a card, or a menu of the line of tools, whose
 * button counts the filters in use and, where room is short, shows its icon alone.
 */
function lanTopologyLabelViewSettings(this: LanTopologyView, kind: "fold" | "menu" | "icon", used: number) {
  const label = this.viewSettingsLabel;
  this.viewSettings.toggleAttribute("data-used", kind !== "fold" && used > 0);
  if (kind === "fold") {
    label.textContent = this.messages.card_controls.view_settings;
    label.title = "";
    label.removeAttribute("aria-label");
    return;
  }
  const text = this.messages.display_settings + (used ? " · " + used.toLocaleString(this.locale.language) : "");
  const icon = document.createElement("ha-icon"), words = document.createElement("span");
  icon.setAttribute("icon", "mdi:tune-variant");
  icon.setAttribute("aria-hidden", "true");
  words.textContent = kind === "menu" ? text : used ? used.toLocaleString(this.locale.language) : "";
  label.replaceChildren(icon, ...(words.textContent ? [words] : []));
  label.title = this.messages.card_controls.view_settings;
  label.setAttribute("aria-label", text);
}
