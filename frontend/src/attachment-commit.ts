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
 */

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
 * Save the answers, each device on its own: one refusal never applies, nor withholds, another
 * device's answer. The same simple answer given to several devices goes in one write, still
 * refused whole when one of them changed meanwhile, so its devices are then told apart again.
 */
async function commitAttachments(hass: TopologyHass, answers: Map<string, AttachmentAnswer>,
                                 seen: Map<string, AttachmentSeen>): Promise<AttachmentOutcome[]> {
  const outcomes: AttachmentOutcome[] = [];
  const groups = new Map<string, string[]>();
  for (const [node, answer] of answers) {
    if (answer.kind === "access_point") {
      outcomes.push(...await commitPlacement(hass, {mode: "wifi", node}, answer.target, [node], seen));
      continue;
    }
    const key = JSON.stringify(attachmentChange(answer));
    groups.set(key, [...groups.get(key) ?? [], node]);
  }
  for (const [key, nodes] of groups) {
    const change = JSON.parse(key) as Record<string, unknown>;
    const write = async (ids: string[]) => hass.callWS({type: "ha_network_center/update_nodes", node_ids: ids, ...change,
      previous: Object.fromEntries(ids.map(id => [id, seen.get(id) ?? {parent_id: null, link: null}]))});
    try {
      await write(nodes);
      outcomes.push(...nodes.map(node => ({node, result: "saved" as const})));
    } catch (error) {
      if (nodes.length === 1) {
        outcomes.push({node: nodes[0], result: "refused", code: requestErrorCode(error)});
        continue;
      }
      // One device of the group was refused: each is tried alone, so the others still go through.
      for (const node of nodes) {
        try {
          await write([node]);
          outcomes.push({node, result: "saved"});
        } catch (single) {
          outcomes.push({node, result: "refused", code: requestErrorCode(single)});
        }
      }
    }
  }
  logAttachmentOutcomes(outcomes);
  return outcomes;
}

/**
 * Place clients under one destination through a preview of their own: the clients that preview
 * still offers are written with its token and the attachment the window saw; the others are
 * told already in place, or skipped. A write refused for several clients is tried again client
 * by client, so one client changed meanwhile never holds back the others.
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
    if (ready.length === 1) {
      outcomes.push({node: ready[0], result: "refused", code: requestErrorCode(error)});
      return outcomes;
    }
    // Each client alone, with a preview of its own, so the others still go through.
    for (const node of ready) outcomes.push(...await commitPlacement(hass, {mode: source.mode, node}, target, [node], seen));
  }
  return outcomes;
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
    default: return {text: outcome.code === "settings_changed" || outcome.code === "revision_conflict" ? words.row_changed : words.row_failed,
      warning: true};
  }
}

/**
 * Tell a save in the banner of its window: a result when every device is done, the partial
 * counts when some are and some are not, the total refusal when none is. Returns whether
 * everything is done.
 */
function showAttachmentOutcome(shell: DialogShell, outcomes: AttachmentOutcome[], locale: ReturnType<typeof topologyLocale>,
                               saved: string): boolean {
  const m = locale.messages, words = m.attachment_outcome;
  const {done, pending} = attachmentTally(outcomes);
  shell.clearBanner();
  if (!pending) {
    shell.showResult(saved);
    return true;
  }
  if (!done) {
    shell.showBanner("warning", m.record.conflict_title, words.none_text);
    return false;
  }
  const rules = new Intl.PluralRules(locale.language);
  const count = (value: number, one: string, other: string) =>
    (rules.select(value) === "one" ? one : other).replace("{count}", value.toLocaleString(locale.language));
  shell.showBanner("warning", words.partial_title, formatTopologyMessage(words.partial_text, locale.language, {
    saved: count(done, words.saved_one, words.saved_other), pending: count(pending, words.pending_one, words.pending_other)}));
  return false;
}
