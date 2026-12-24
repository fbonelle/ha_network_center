// What saving a setting would do to an equipment, said before it is saved.
//
// A setting that changes how the presence of an equipment is read applies at once: the state
// may change, an incident may open or end. The equipment form and the tracking window ask the
// integration what the record would become (the `setting_preview` command, the same evaluation
// as a refresh, on a record that is not saved) and show the answer in the notice of the dialog,
// just above its buttons. Nothing is blocked: saving stays one gesture.

interface SettingPreview {
  before?: string;
  after?: string | null;
  reason?: string;
  checkin_age?: number;
  /** Why the equipment would be without news, as the overview names it, and since when for a silent source. */
  silent?: string;
  silent_age?: number;
  incident?: "closes" | "opens";
  push?: "local" | "cloud";
  integration?: string;
}

interface SettingEffectContext {
  /** The name of the equipment, as the window shows it. */
  name: string;
  /** Whether the presence source itself was replaced, rather than how it is read. */
  sourceChanged?: boolean;
  /** The tracking chosen in the tracking window. */
  tracking?: string;
}

// The fields of the equipment form that decide how a presence is read.
const settingEffectFields = ["state_entity", "state_source", "kuma_mode", "connectivity_max_age", "network_max_age", "strict",
  "sleepy", "expected_checkin_interval", "checkin_tolerance", "router_tracker", "tracker_router_id", "device_id"];

/** A sentence whose named places hold text or elements, such as a status. */
function settingEffectLine(template: string, values: Record<string, string | Node>, quiet = false) {
  const line = document.createElement("p");
  if (quiet) line.className = "nc-effect-more";
  for (const part of template.split(/(\{[a-z_]+\})/)) {
    const key = /^\{[a-z_]+\}$/.test(part) ? part.slice(1, -1) : "";
    line.append(key && Object.hasOwn(values, key) ? values[key] : part);
  }
  return line;
}

function settingEffectBlock(tone: "info" | "warning", title: string, lines: HTMLElement[]) {
  const block = document.createElement("div");
  block.className = "nc-effect";
  block.dataset.tone = tone;
  const heading = document.createElement("strong");
  heading.textContent = title;
  block.append(heading, ...lines);
  return block;
}

/** The blocks that tell a preview: what the equipment becomes, then a source that publishes on change. */
function settingEffectBlocks(preview: SettingPreview, context: SettingEffectContext, m: TopologyMessages, hass: TopologyHass) {
  const e = m.effect as Record<string, string>;
  const status = (state: string) => statusPill(state, (m.statuses as Record<string, string>)[state] ?? m.unknown);
  const blocks: HTMLElement[] = [];
  if (preview.before !== undefined) {
    const lines: HTMLElement[] = [];
    let alarming = preview.incident === "opens";
    if (preview.after && preview.after !== preview.before) {
      const fresh = context.sourceChanged ? "_new" : "";
      // Without news, the cause is said as the overview says it of an equipment in that state.
      const lacking = (m.silent as Record<string, string>)[preview.silent ?? ""];
      const silent = !lacking || preview.silent === "other" || (preview.silent === "stale" && preview.silent_age === undefined) ? ""
        : (lacking.includes("{source}") ? lacking.slice(0, lacking.lastIndexOf(" · ")) : lacking);
      const reason = silent || e[({
        reachable: "reason_reachable" + fresh, reachable_child: "reason_reachable_child",
        no_response: "reason_no_response" + fresh, checkin_overdue: "reason_checkin_overdue",
        absence_allowed: preview.checkin_age === undefined ? "reason_absence_allowed" : "reason_absence_checkin",
        insufficient_evidence: "reason_insufficient_evidence" + fresh, weak_negative_evidence: "reason_insufficient_evidence" + fresh,
      } as Record<string, string>)[preview.reason ?? ""] ?? ""];
      const sentence = (reason ? e.because.replace("{reason}", reason) : e.plain).replace("{sentence}", e.change);
      lines.push(settingEffectLine(sentence, {
        name: context.name, before: status(preview.before), after: status(preview.after),
        age: formatQualityDuration(preview.silent_age ?? preview.checkin_age ?? 0, hass.language),
      }));
      if (preview.incident) lines.push(settingEffectLine(preview.incident === "closes" ? e.closes : e.opens, {}, true));
      alarming ||= ["unknown", "offline", "unreachable"].includes(preview.after);
    } else if (preview.incident) {
      // The state stays, or the record leaves the tree: only the incident changes. An ignored
      // record takes its incident with it, closed as removed from the configuration.
      lines.push(settingEffectLine(preview.after === null ? e.closes_removed
        : preview.incident === "closes" ? e.closes_only : e.opens_only, {name: context.name}));
      const more = preview.after === null ? e.leaves
        : [context.tracking === "observe" ? e.no_more_incident : "", e.stays].filter(Boolean).join(" ");
      lines.push(settingEffectLine(more, {state: status(preview.before)}, true));
    }
    if (lines.length) blocks.push(settingEffectBlock(alarming ? "warning" : "info", e.title, lines));
  }
  if (preview.push) {
    const integration = providerTitle(hass, preview.integration ?? "");
    const text = preview.push === "cloud" ? e.push_local + " " + e.push_cloud_more : e.push_local;
    blocks.push(settingEffectBlock("warning", e.push_title, [settingEffectLine(text.replaceAll("{integration}", integration), {})]));
  }
  return blocks;
}

/** The block that tells what a tracking applied to a selection will do to its incidents. */
function trackingEffectBlocks(preview: {closes?: string[]; opens?: string[]}, tracking: string, selected: number,
  name: (nodeId: string) => string, m: TopologyMessages, language: string) {
  const e = m.effect;
  const counted = (stem: PluralStem<TopologyMessages["effect"]>, count: number, values: Record<string, string | number> = {}) => formatTopologyMessage(
    pluralText(pluralForms(e, stem), language, count), language, {count, ...values});
  // Up to three names, in the reader's order, then how many more.
  const named = (ids: string[]) => {
    const names = ids.map(name).sort((a, b) => a.localeCompare(b, language, {numeric: true}));
    const shown = names.slice(0, 3).join(", ");
    return names.length > 3 ? counted("bulk_more", names.length - 3, {names: shown}) : shown;
  };
  const closes = preview.closes ?? [], opens = preview.opens ?? [];
  const lines: HTMLElement[] = [];
  if (opens.length) lines.push(settingEffectLine(counted("bulk_opens", opens.length, {names: named(opens)}), {}));
  if (closes.length) {
    lines.push(settingEffectLine(tracking === "ignore" ? counted("bulk_removed", closes.length)
      : counted("bulk_closes", closes.length, {names: named(closes)}), {}));
    lines.push(settingEffectLine(counted(tracking === "ignore" ? "bulk_ignore" : "bulk_observe", selected), {}, true));
  }
  return lines.length ? [settingEffectBlock(opens.length ? "warning" : "info", e.apply_title, lines)] : [];
}

/** Asks what a setting would do, a moment after the last change, and shows the answer in the dialog. */
class SettingEffect {
  private timer?: number;
  private serial = 0;
  private asked = "";

  constructor(private readonly shell: DialogShell) {}

  /** Nothing waits behind Save any more, or the window shows something else. */
  clear() {
    window.clearTimeout(this.timer);
    this.serial++;
    this.asked = "";
    this.shell.setEffect([]);
  }

  /** One equipment: the fields of its form, or the tracking chosen in its tracking window. */
  ask(hass: TopologyHass, m: TopologyMessages, nodeId: string, changes: Record<string, unknown>, context: SettingEffectContext) {
    this.show(JSON.stringify([nodeId, changes, context]), async () => {
      const preview = await hass.callWS<SettingPreview>({type: "ha_network_center/setting_preview", node_id: nodeId, changes});
      if (preview.integration) await learnIntegrationNames(hass, m, [preview.integration]);
      return settingEffectBlocks(preview, context, m, hass);
    });
  }

  /** A selection: the tracking about to be applied to several equipment. */
  askSelection(hass: TopologyHass, m: TopologyMessages, nodeIds: string[], tracking: string, name: (nodeId: string) => string) {
    this.show(JSON.stringify([nodeIds, tracking]), async () => trackingEffectBlocks(
      await hass.callWS<{closes: string[]; opens: string[]}>({type: "ha_network_center/tracking_preview", node_ids: nodeIds, tracking}),
      tracking, nodeIds.length, name, m, hass.language));
  }

  private show(asked: string, read: () => Promise<HTMLElement[]>) {
    if (asked === this.asked) return;
    window.clearTimeout(this.timer);
    this.asked = asked;
    const serial = ++this.serial;
    // The announcement in view stays until the answer for the new values arrives.
    this.timer = window.setTimeout(async () => {
      let blocks: HTMLElement[] = [];
      try {
        blocks = await read();
      } catch (error) {
        // An announcement that cannot be read is left out: saving itself is unchanged.
        console.debug("[ha_network_center] Setting preview unavailable: code=%s", requestErrorCode(error));
      }
      if (serial === this.serial) this.shell.setEffect(blocks);
    }, 350);
  }
}
