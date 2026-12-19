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
      const reason = e[({
        reachable: "reason_reachable" + fresh, reachable_child: "reason_reachable_child",
        no_response: "reason_no_response" + fresh, checkin_overdue: "reason_checkin_overdue",
        absence_allowed: preview.checkin_age === undefined ? "reason_absence_allowed" : "reason_absence_checkin",
        insufficient_evidence: "reason_insufficient_evidence" + fresh, weak_negative_evidence: "reason_insufficient_evidence" + fresh,
      } as Record<string, string>)[preview.reason ?? ""] ?? ""];
      const sentence = (reason ? e.because.replace("{reason}", reason) : e.plain).replace("{sentence}", e.change);
      lines.push(settingEffectLine(sentence, {
        name: context.name, before: status(preview.before), after: status(preview.after),
        age: formatQualityDuration(preview.checkin_age ?? 0, hass.language),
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
    const domain = preview.integration ?? "";
    const integration = hass.localize?.(`component.${domain}.title`) || domain;
    const text = preview.push === "cloud" ? e.push_local + " " + e.push_cloud_more : e.push_local;
    blocks.push(settingEffectBlock("warning", e.push_title, [settingEffectLine(text.replaceAll("{integration}", integration), {})]));
  }
  return blocks;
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

  ask(hass: TopologyHass, m: TopologyMessages, nodeId: string, changes: Record<string, unknown>, context: SettingEffectContext) {
    const asked = JSON.stringify([nodeId, changes, context]);
    if (asked === this.asked) return;
    window.clearTimeout(this.timer);
    this.asked = asked;
    const serial = ++this.serial;
    // The announcement in view stays until the answer for the new values arrives.
    this.timer = window.setTimeout(async () => {
      let preview: SettingPreview = {};
      try {
        preview = await hass.callWS<SettingPreview>({type: "ha_network_center/setting_preview", node_id: nodeId, changes});
      } catch (error) {
        // An announcement that cannot be read is left out: the save itself is unchanged.
        console.debug("[ha_network_center] Setting preview unavailable: code=%s", requestErrorCode(error));
      }
      if (serial === this.serial) this.shell.setEffect(settingEffectBlocks(preview, context, m, hass));
    }, 350);
  }
}
