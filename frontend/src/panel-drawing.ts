// The drawings in the panel on a wide screen: the drawing has the whole width, what goes with it
// stands on the line of the views, and the record of the selection opens over it.

interface LanTopologyView {
  arrangeDrawing: typeof lanTopologyArrangeDrawing;
  drawingPlaces: typeof lanTopologyDrawingPlaces;
  stageCover: typeof lanTopologyStageCover;
  placeDiagramTrail: typeof lanTopologyPlaceDiagramTrail;
}

LanTopologyView.prototype.arrangeDrawing = lanTopologyArrangeDrawing;
LanTopologyView.prototype.drawingPlaces = lanTopologyDrawingPlaces;
LanTopologyView.prototype.stageCover = lanTopologyStageCover;
LanTopologyView.prototype.placeDiagramTrail = lanTopologyPlaceDiagramTrail;

/** The views that draw the network on a stage. */
const drawingViews: ReadonlySet<string> = new Set(["diagram", "network_map", "network_graph"]);

/**
 * Puts the search, the filters and the controls of a drawing on the line of the views, or back
 * above the drawing: on a narrow panel, where they would not fit, and on the whole screen, where
 * that line does not show.
 */
function lanTopologyArrangeDrawing(this: LanTopologyView) {
  if (!this.hasAttribute("data-embedded") || !drawingViews.has(this.view)) return;
  const outside = !this.fullScreen.shown && getComputedStyle(this.workspace).getPropertyValue("--wide-inspector").trim() === "1";
  if (outside !== this.drawingOutside) {
    this.drawingOutside = outside;
    // What has the focus keeps it: a search being typed, the control that takes the whole screen.
    const active = (this.drawingTools.getRootNode() as ShadowRoot).activeElement ?? this.shadowRoot!.activeElement;
    const focused = active instanceof HTMLElement && [this.drawingTools, this.workspace].some(place => place.contains(active)) ? active : undefined;
    this.drawingTools.toggleAttribute("data-shown", outside);
    this.viewSettings.open = false;
    this.viewSettings.classList.toggle("fold-menu", outside);
    if (outside) {
      this.drawingTools.replaceChildren(this.drawingNotice, this.search,
        ...(this.view === "network_graph" ? [] : [this.viewSettings]), this.drawingControls);
      if (this.view === "diagram") this.drawingControls.replaceChildren(this.diagramBar);
    } else {
      this.deviceControls.prepend(this.search);
      if (this.view !== "network_graph") this.diagramStage.before(this.viewSettings);
      if (this.view === "diagram") {
        this.diagramStage.prepend(this.diagramBar);
        this.diagramBar.prepend(this.diagramTrail);
      }
      for (const place of [this.drawingTools, this.drawingNotice, this.drawingControls, this.recordPath]) place.replaceChildren();
    }
    if (focused?.isConnected) focused.focus({preventScroll: true});
    else if (focused?.dataset.mapKey) this.networkMap.keepFocus(focused.dataset.mapKey);
    console.debug("[ha_network_center] Drawing controls on the line of the views: %s", outside);
  }
  // Attaching the selection elsewhere waits behind More, with the other commands of its record.
  if (this.moveButton.parentElement !== this.detailExtras) this.detailExtras.append(this.moveButton);
  // The filters in use are counted on their button: they are out of sight once it is closed.
  const used = [this.statusFilter.value, this.linkFilter.value].filter(Boolean).length;
  this.viewSettingsLabel.textContent = outside
    ? this.messages.panel_tasks.filters + (used ? " · " + used.toLocaleString(this.locale.language) : "")
    : this.messages.card_controls.view_settings;
  this.viewSettingsLabel.title = outside ? this.messages.card_controls.view_settings : "";
  this.viewSettings.toggleAttribute("data-used", outside && used > 0);
}

/** Where a drawing puts its controls and the path to its selection; nothing when they stay above it. */
function lanTopologyDrawingPlaces(this: LanTopologyView): DrawingPlaces | undefined {
  if (!this.drawingOutside) return undefined;
  return {tools: this.drawingControls, notice: this.drawingNotice, path: this.selection ? this.recordPath : undefined};
}

/** The width of the stage, at its right, that the record of the selection stands over. */
function lanTopologyStageCover(this: LanTopologyView) {
  const record = this.detailRegion;
  if (!this.hasAttribute("data-embedded") || !drawingViews.has(this.view) || record.hidden || record.parentElement !== this.workspace) return 0;
  return Math.max(0, Math.round(this.workspace.getBoundingClientRect().right - record.getBoundingClientRect().left));
}

/** The path to the selection of the schematic: in its record, or on the line of the views when it only leads back from a branch. */
function lanTopologyPlaceDiagramTrail(this: LanTopologyView) {
  if (!this.drawingOutside) return;
  const place = this.selection ? this.recordPath : this.drawingNotice;
  if (this.diagramTrail.parentElement !== place) place.append(this.diagramTrail);
  this.diagramBar.hidden = this.diagramViewport.hidden;
}
