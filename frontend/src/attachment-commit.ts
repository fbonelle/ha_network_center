/**
 * The one way an answer about where a device is attached is saved.
 *
 * The placement window of To do and the attachment of a selection in Administration both
 * write through here, so every answer is checked the same way and refused the same way:
 * - a Wi-Fi client placed under an access point goes through the placement preview, whose
 *   token refuses the write if the client changed meanwhile;
 * - every other answer (a cable under a router or a switch, a link declared Wi-Fi, an access
 *   point or a link nobody knows, a move of a selection) is one `update_nodes` write that
 *   carries the attachment each device had when the window was opened (`previous`), refused
 *   as `settings_changed` when another window changed it since.
 * The pasted list keeps its own preview, with the same token, because it matches lines of text
 * to devices before anything is chosen.
 */

/** One answer about where a device is attached. */
type AttachmentAnswer =
  | {kind: "access_point"; target: string}
  | {kind: "host"; target: string}
  | {kind: "link_wifi"}
  | {kind: "access_point_unknown"}
  | {kind: "link_unknown"};

/** The parent and the declared link of a device, as a window saw them when it opened. */
interface AttachmentSeen { parent_id: string | null; link: string | null }

/** What a device's answer gave: saved, or the code of its refusal. */
type AttachmentOutcome = {node: string; ok: true} | {node: string; ok: false; code: string};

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
      outcomes.push(await commitPlacement(hass, node, answer.target));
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
      outcomes.push(...nodes.map(node => ({node, ok: true as const})));
    } catch (error) {
      if (nodes.length === 1) {
        outcomes.push({node: nodes[0], ok: false, code: requestErrorCode(error)});
        continue;
      }
      // One device of the group was refused: each is tried alone, so the others still go through.
      for (const node of nodes) {
        try {
          await write([node]);
          outcomes.push({node, ok: true});
        } catch (single) {
          outcomes.push({node, ok: false, code: requestErrorCode(single)});
        }
      }
    }
  }
  const refused = outcomes.filter(outcome => !outcome.ok).length;
  console.info("[ha_network_center] Saved attachment answers: saved=%d, refused=%d", outcomes.length - refused, refused);
  return outcomes;
}

/** A Wi-Fi client placed under an access point, with the token of its own preview. */
async function commitPlacement(hass: TopologyHass, node: string, target: string): Promise<AttachmentOutcome> {
  const request = {type: "ha_network_center/place_clients", mode: "wifi", target, node};
  try {
    const preview = await hass.callWS<{rows: PlacementRow[]; confirmation: string}>(request);
    if (!preview.rows.some(row => row.node === node && row.status === "matched")) return {node, ok: false, code: "settings_changed"};
    await hass.callWS({...request, confirmation: preview.confirmation, selected: [node]});
    return {node, ok: true};
  } catch (error) {
    return {node, ok: false, code: requestErrorCode(error)};
  }
}
