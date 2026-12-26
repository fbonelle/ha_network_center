// The impact of a failure in the panel and in the cards: when it is read, and what a press does.
// The backend works it out (`failure_impact`); it is asked again only when an attachment, a
// radio or the place of Home Assistant changed since.

interface LanTopologyView {
  readImpact: typeof lanTopologyReadImpact;
  impactBlock: typeof lanTopologyImpactBlock;
  inspectImpact: typeof lanTopologyInspectImpact;
}

LanTopologyView.prototype.readImpact = lanTopologyReadImpact;
LanTopologyView.prototype.impactBlock = lanTopologyImpactBlock;
LanTopologyView.prototype.inspectImpact = lanTopologyInspectImpact;

/** The answer held for one equipment, or for the network, and the request for a fresh one when it is out of date. */
function lanTopologyReadImpact<Answer extends NodeImpact | WeakPoints>(this: LanTopologyView, nodeId?: string): ImpactReading<Answer> {
  const place = nodeId ? "record" : "network";
  const held = this.impact[place];
  const hass = this.current;
  if (!hass || !this.snapshot) return held as ImpactReading<Answer>;
  // A new subscription asks again too: the last request may have been lost with the former one.
  const key = [nodeId ?? "", this.feed.epoch, impactSignature(this.snapshot)].join("|");
  if (held.key === key) return held as ImpactReading<Answer>;
  // The former answer stays in view until the new one, unless it speaks of another equipment.
  const reading: ImpactReading<Answer> = {key, answer: nodeId && (held.answer as NodeImpact | undefined)?.node_id !== nodeId
    ? undefined : held.answer as Answer | undefined};
  Object.assign(this.impact, {[place]: reading});
  hass.callWS<Answer>({type: "ha_network_center/failure_impact", ...(nodeId ? {node_id: nodeId} : {})}).then(answer => {
    if (this.impact[place] !== reading as ImpactReading<NodeImpact | WeakPoints>) return;
    reading.answer = answer;
    this.render();
  }).catch((error: unknown) => {
    console.debug("[ha_network_center] Failure impact unavailable: scope=%s, code=%s", place, requestErrorCode(error));
    if (this.impact[place] !== reading as ImpactReading<NodeImpact | WeakPoints>) return;
    reading.failed = true;
    reading.answer = undefined;
    this.render();
  });
  return reading;
}

/** What stops with the equipment whose record is open. */
function lanTopologyImpactBlock(this: LanTopologyView, node: TopologyNode, reading: ImpactReading<NodeImpact>): HTMLElement {
  return drawNodeImpact(reading, node, this.snapshot?.nodes ?? [], this.locale, {
    inspect: id => void this.selectNode(id),
    open: group => this.impact.expanded === node.node_id + group,
    expand: group => {
      this.impact.expanded = node.node_id + group;
      this.record.renderKey = "";
      this.render();
      // The command that is gone leaves the focus to the first device it brought into view.
      this.detailContent.querySelectorAll<HTMLElement>('[data-group="' + group + '"] .impact-device')[IMPACT_NAMES]?.focus();
    },
  });
}

/** Opens the record of an equipment on what stops with it. */
function lanTopologyInspectImpact(this: LanTopologyView, nodeId: string) {
  void this.selectNode(nodeId);
  this.record.tab = "impact";
  this.render();
}
