/**
 * The one way an answer about where a device is attached is saved, and told.
 *
 * The placement window of To do, the attachment of a selection in Administration and the
 * pasted list of Attachments all write through here, so every answer is checked the same way,
 * refused the same way and reported the same way, device by device:
 * - a client placed under an access point, a switch or a router network goes through the
 *   placement preview, whose token refuses the write if the client changed after it, and
 *   carries the attachment the window saw (`previous`), refused as `settings_changed` if the
 *   client changed before it;
 * - every other answer (a cable under a router or a switch, a link declared Wi-Fi, an access
 *   point or a link nobody knows, a move of a selection) is one `update_nodes` write that
 *   carries the attachment each device had when the window was opened (`previous`), refused
 *   as `settings_changed` when another window changed it since.
 * The pasted list keeps its own preview, which matches lines of text to devices before
 * anything is chosen; its write then goes through the same placement as the other windows.
 *
 * A refusal is either a device's or the whole request's (`ROW_REFUSALS`). A device's refusal
 * leaves the other devices of the same write to be tried one by one. Any other refusal (no
 * right to write, the integration not loaded, a request that got no answer) would be the same
 * for every device: nothing more is sent, and every answer not yet saved is told refused that
 * way, so a denial costs one request whatever the number of devices.
 */

/**
 * The refusals `update_nodes` and `place_clients` give because of one device among those they
 * were sent: another device of the same write can still go through.
 */
const ROW_REFUSALS: ReadonlySet<string> = new Set(["settings_changed", "revision_conflict", "in_use", "invalid_topology",
  "invalid_placement", "invalid_format", "not_found"]);

/** The refusals that say the reader may not write. */
const DENIED_REFUSALS: ReadonlySet<string> = new Set(["unauthorized", "not_allowed"]);

/** The refusal of the whole request among these outcomes, if there is one. */
function wholeRefusal(outcomes: AttachmentOutcome[]): string | undefined {
  for (const outcome of outcomes) if (outcome.result === "refused" && !ROW_REFUSALS.has(outcome.code)) return outcome.code;
  return undefined;
}

/**
 * Whether a device already is as an answer asks. A write whose answer never arrived may have
 * been applied: before it is sent again, the device is compared with what the panel now shows,
 * so an answer that did get through is told saved, not refused as changed in another window.
 */
function attachmentHolds(node: TopologyNode, answer: AttachmentAnswer): boolean {
  switch (answer.kind) {
    case "host": return node.parent_id === answer.target && node.link === "wired";
    case "link_wifi": return node.link === "wifi";
    case "access_point_unknown": return node.access_point_unknown === true;
    case "link_unknown": return node.link_unknown === true;
    // A placement under an access point has a preview of its own, which says the same.
    default: return false;
  }
}

/** One answer about where a device is attached. */
type AttachmentAnswer =
  | {kind: "access_point"; target: string}
  | {kind: "host"; target: string}
  | {kind: "link_wifi"}
  | {kind: "access_point_unknown"}
  | {kind: "link_unknown"};

/** The parent and the declared link of a device, as a window saw them. */
interface AttachmentSeen { parent_id: string | null; link: string | null }

/**
 * What a device's answer gave: saved; already attached that way (nothing to write); skipped,
 * because the new preview no longer offers it; or refused, with the code of the refusal.
 */
type AttachmentOutcome =
  | {node: string; result: "saved" | "already" | "skipped"}
  | {node: string; result: "refused"; code: string};

/** A row of the placement preview. */
interface PlacementRow {
  line:number; evidence:string; node:string|null; before?:string; before_mode?:string; seen?:AttachmentSeen;
  status:"matched"|"duplicate"|"ambiguous"|"invalid"|"unknown"|"unchanged";
}

/** A placement request without its destination: the kind of link, and the client or the pasted list it names. */
type PlacementSource = {mode: string; node: string} | {mode: string; text: string};

function attachmentSeen(node: TopologyNode): AttachmentSeen {
  const link = node.link && node.link !== "unknown" ? node.link : null;
  return {parent_id: node.parent_id ?? null, link};
}

/** The `update_nodes` change an answer makes, for the answers that are not a Wi-Fi placement. */
function attachmentChange(answer: AttachmentAnswer): Record<string, unknown> {
  switch (answer.kind) {
    case "host": return {parent_id: answer.target, link: "wired"};
    case "link_wifi": return {link: "wifi"};
    case "access_point_unknown": return {access_point_unknown: true};
    case "link_unknown": return {link_unknown: true};
    default: return {};
  }
}

/**
 * Save the answers, each device on its own: one device's refusal never applies, nor withholds,
 * another device's answer. The same simple answer given to several devices goes in one write,
 * still refused whole when one of them changed meanwhile, so its devices are then told apart
 * again. A refusal of the whole request ends the save: nothing more is sent.
 *
 * `latest` gives the devices as the panel shows them now: an answer a device already holds is
 * told in place and not written again.
 */
async function commitAttachments(hass: TopologyHass, answers: Map<string, AttachmentAnswer>, seen: Map<string, AttachmentSeen>,
                                 latest?: () => TopologyNode[]): Promise<AttachmentOutcome[]> {
  const outcomes: AttachmentOutcome[] = [];
  const now = new Map((latest?.() ?? []).map(node => [node.node_id, node]));
  // What is still to send: each placement alone, each simple answer with the devices that share it.
  const steps: {nodes: string[]; send: () => Promise<AttachmentOutcome[]>}[] = [];
  const groups = new Map<string, string[]>();
  for (const [node, answer] of answers) {
    const held = now.get(node);
    if (held && attachmentHolds(held, answer)) outcomes.push({node, result: "already"});
    else if (answer.kind === "access_point") {
      steps.push({nodes: [node], send: () => commitPlacement(hass, {mode: "wifi", node}, answer.target, [node], seen)});
    } else {
      const key = JSON.stringify(attachmentChange(answer));
      if (!groups.has(key)) {
        const nodes: string[] = [];
        groups.set(key, nodes);
        steps.push({nodes, send: () => commitChange(hass, JSON.parse(key) as Record<string, unknown>, nodes, seen)});
      }
      groups.get(key)!.push(node);
    }
  }
  outcomes.push(...await commitSteps(steps));
  logAttachmentOutcomes(outcomes);
  return outcomes;
}

/**
 * Run the steps of a save in order, until one is refused as a whole request: the devices of
 * the steps not sent are then told refused the same way, without a request of their own.
 */
async function commitSteps(steps: {nodes: string[]; send: () => Promise<AttachmentOutcome[]>}[]): Promise<AttachmentOutcome[]> {
  const outcomes: AttachmentOutcome[] = [];
  let whole: string | undefined;
  for (const step of steps) {
    if (whole !== undefined) {
      const code = whole;
      outcomes.push(...step.nodes.map(node => ({node, result: "refused" as const, code})));
      continue;
    }
    const told = await step.send();
    outcomes.push(...told);
    whole = wholeRefusal(told);
  }
  return outcomes;
}

/** One `update_nodes` change for the devices that share it, told device by device. */
async function commitChange(hass: TopologyHass, change: Record<string, unknown>, nodes: string[],
                            seen: Map<string, AttachmentSeen>): Promise<AttachmentOutcome[]> {
  const write = async (ids: string[]) => hass.callWS({type: "ha_network_center/update_nodes", node_ids: ids, ...change,
    previous: Object.fromEntries(ids.map(id => [id, seen.get(id) ?? {parent_id: null, link: null}]))});
  try {
    await write(nodes);
    return nodes.map(node => ({node, result: "saved" as const}));
  } catch (error) {
    const code = requestErrorCode(error);
    if (nodes.length === 1 || !ROW_REFUSALS.has(code)) return nodes.map(node => ({node, result: "refused" as const, code}));
  }
  // One device of the group was refused: each is tried alone, so the others still go through.
  const outcomes: AttachmentOutcome[] = [];
  for (const [index, node] of nodes.entries()) {
    try {
      await write([node]);
      outcomes.push({node, result: "saved"});
    } catch (single) {
      const code = requestErrorCode(single);
      outcomes.push({node, result: "refused", code});
      if (!ROW_REFUSALS.has(code)) {
        // The whole request is now refused: the devices left are not sent.
        outcomes.push(...nodes.slice(index + 1).map(left => ({node: left, result: "refused" as const, code})));
        break;
      }
    }
  }
  return outcomes;
}

/**
 * Place clients under one destination through a preview of their own: the clients that preview
 * still offers are written with its token and the attachment the window saw; the others are
 * told already in place, or skipped. A write refused for several clients because of one of
 * them is tried again client by client, so one client changed meanwhile never holds back the
 * others; a write refused as a whole request is not sent again.
 */
async function commitPlacement(hass: TopologyHass, source: PlacementSource, target: string, members: string[],
                               seen: Map<string, AttachmentSeen>): Promise<AttachmentOutcome[]> {
  const request = {type: "ha_network_center/place_clients", target, ...source};
  let rows: PlacementRow[], confirmation: string;
  try {
    ({rows, confirmation} = await hass.callWS<{rows: PlacementRow[]; confirmation: string}>(request));
  } catch (error) {
    const code = requestErrorCode(error);
    return members.map(node => ({node, result: "refused" as const, code}));
  }
  const outcomes: AttachmentOutcome[] = [];
  const ready: string[] = [];
  for (const node of members) {
    const status = rows.find(row => row.node === node)?.status;
    if (status === "matched") ready.push(node);
    else outcomes.push({node, result: status === "unchanged" ? "already" : "skipped"});
  }
  if (!ready.length) return outcomes;
  const write = (ids: string[], token: string) => hass.callWS({...request, confirmation: token, selected: ids,
    previous: Object.fromEntries(ids.filter(id => seen.has(id)).map(id => [id, seen.get(id)!]))});
  try {
    await write(ready, confirmation);
    outcomes.push(...ready.map(node => ({node, result: "saved" as const})));
  } catch (error) {
    const code = requestErrorCode(error);
    if (ready.length === 1 || !ROW_REFUSALS.has(code)) {
      outcomes.push(...ready.map(node => ({node, result: "refused" as const, code})));
      return outcomes;
    }
    // Each client alone, with a preview of its own, so the others still go through.
    outcomes.push(...await commitSteps(ready.map(node => ({nodes: [node],
      send: () => commitPlacement(hass, {mode: source.mode, node}, target, [node], seen)}))));
  }
  return outcomes;
}

/**
 * Place the clients of a pasted list, each destination with a preview of its own, until a
 * destination is refused as a whole request.
 */
function commitPlacements(hass: TopologyHass, source: PlacementSource, groups: Map<string, string[]>,
                          seen: Map<string, AttachmentSeen>): Promise<AttachmentOutcome[]> {
  return commitSteps([...groups].map(([destination, members]) => ({nodes: members,
    send: () => commitPlacement(hass, source, destination, members, seen)})));
}

/** The counts of a save: done (saved or already in place) and pending (skipped or refused). */
function attachmentTally(outcomes: AttachmentOutcome[]): {done: number; pending: number} {
  const done = outcomes.filter(outcome => outcome.result === "saved" || outcome.result === "already").length;
  return {done, pending: outcomes.length - done};
}

function logAttachmentOutcomes(outcomes: AttachmentOutcome[]): void {
  const count = (result: AttachmentOutcome["result"]) => outcomes.filter(outcome => outcome.result === result).length;
  console.info("[ha_network_center] Saved attachment answers: saved=%d, already=%d, skipped=%d, refused=%d",
    count("saved"), count("already"), count("skipped"), count("refused"));
}

/** The sentence under a device once its answer was sent, and whether it calls for attention. */
function attachmentOutcomeLine(outcome: AttachmentOutcome, words: TopologyMessages["attachment_outcome"]):
  {text: string; warning: boolean} {
  switch (outcome.result) {
    case "saved": return {text: words.row_saved, warning: false};
    case "already": return {text: words.row_already, warning: false};
    case "skipped": return {text: words.row_skipped, warning: true};
    default: return {text: outcome.code === "settings_changed" || outcome.code === "revision_conflict" ? words.row_changed
      : DENIED_REFUSALS.has(outcome.code) ? words.row_denied : words.row_failed, warning: true};
  }
}

/**
 * Tell a save in the banner of its window, counting what the earlier saves of that window
 * already did (`earlier` devices): a result when every device is done; the counts of the
 * window when this save did some and left some; and, when this save did nothing, why (no right
 * to write, no answer, or a reason each device gives), under a title that says nothing was
 * saved, or, once earlier saves did some, that this attempt failed and how many are saved
 * already. Returns whether everything is done.
 */
function showAttachmentOutcome(shell: DialogShell, outcomes: AttachmentOutcome[], locale: ReturnType<typeof topologyLocale>,
                               saved: string, earlier = 0): boolean {
  const m = locale.messages, words = m.attachment_outcome;
  const {done, pending} = attachmentTally(outcomes);
  shell.clearBanner();
  if (!pending) {
    shell.showResult(saved);
    return true;
  }
  const rules = new Intl.PluralRules(locale.language);
  const count = (value: number, one: string, other: string) =>
    (rules.select(value) === "one" ? one : other).replace("{count}", value.toLocaleString(locale.language));
  if (done) {
    shell.showBanner("warning", words.partial_title, formatTopologyMessage(words.partial_text, locale.language, {
      saved: count(earlier + done, words.saved_one, words.saved_other), pending: count(pending, words.pending_one, words.pending_other)}));
    return false;
  }
  const whole = wholeRefusal(outcomes);
  const reason = whole === undefined ? words.none_text : DENIED_REFUSALS.has(whole) ? words.denied_text : words.unanswered_text;
  if (!earlier) {
    shell.showBanner("warning", m.record.conflict_title, reason);
    return false;
  }
  const already = formatTopologyMessage(rules.select(earlier) === "one" ? words.earlier_one : words.earlier_other, locale.language,
    {saved: earlier, total: earlier + outcomes.length});
  shell.showBanner("warning", words.attempt_failed_title, already + " " + reason);
  return false;
}
