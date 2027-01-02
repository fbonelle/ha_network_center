/**
 * The radios of an access point, router or gateway, and the networks each one broadcasts.
 *
 * A radio carries the band, the Wi-Fi standard, the declared capacity and the channel width.
 * The networks read as a grid, one row per network name and one column per radio: a ticked
 * cell says the name is broadcast on that radio, with its BSSID when it is known. Networks
 * the clients report and the equipment does not declare yet are offered above the grid, and
 * shown dashed once added, until they are saved.
 *
 * Nothing is written before Save: one command replaces the declared radios, and is refused
 * when they changed since the window was opened.
 */
interface RadioColumn { id: number; band?: number; standard?: WifiStandard; rate: string; width?: number }
/** What a network is for is said with its network (`wifi-networks.ts`): a cell only gives back the use it was shown with. */
interface RadioCell { bssid: string; proposed: boolean; use?: WifiPurpose }
interface RadioRow { ssid: string; cells: Map<number, RadioCell>; proposed: boolean }

const radioBands = [2.4, 5, 6];
const radioStandards: Record<number, WifiStandard[]> = {2.4: ["wifi4", "wifi6", "wifi7"], 5: ["wifi4", "wifi5", "wifi6", "wifi7"], 6: ["wifi6e", "wifi7"]};
const radioWidths: Record<number, number[]> = {2.4: [20, 40], 5: [20, 40, 80, 160], 6: [20, 40, 80, 160, 320]};
const bssidPattern = /^(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}$/i;

/** The widths a radio can use: 320 MHz needs Wi-Fi 7. */
function radioWidthChoices(column: {band?: number; standard?: WifiStandard}): number[] {
  return (radioWidths[column.band ?? 0] ?? []).filter(width => width < 320 || !column.standard || column.standard === "wifi7");
}

/**
 * What a Wi-Fi listener hears of a radio that its declaration leaves unspecified: the standard
 * its band has, and the channel width its band and its standard allow. A declared value is
 * never replaced.
 */
function radioHeardFill(band: number, standard: WifiStandard | undefined, width: number | undefined,
    heard: HeardRadio): {standard?: WifiStandard; width?: number} {
  const filled = !standard && heard.standard && radioStandards[band]?.includes(heard.standard) ? heard.standard : undefined;
  const wide = !width && heard.channel_width_mhz
    && radioWidthChoices({band, standard: standard ?? filled}).includes(heard.channel_width_mhz) ? heard.channel_width_mhz : undefined;
  return {...(filled ? {standard: filled} : {}), ...(wide ? {width: wide} : {})};
}

/** Whether a Wi-Fi listener hears something a declared radio of this equipment does not specify yet. */
function radiosHeardToFill(node: {wifi_radios?: WifiRadio[]; heard_radios?: HeardRadio[]}): boolean {
  return (node.wifi_radios ?? []).some(radio => radio.band_ghz != null && (node.heard_radios ?? []).some(heard =>
    heard.band_ghz === radio.band_ghz && radio.networks.some(network => network.bssid === heard.bssid)
    && Object.keys(radioHeardFill(heard.band_ghz, radio.standard, radio.channel_width_mhz, heard)).length > 0));
}

/** The grid of one equipment, read from its declared radios. */
function radioGrid(radios: WifiRadio[]): {columns: RadioColumn[]; rows: RadioRow[]} {
  const columns: RadioColumn[] = [];
  const rows: RadioRow[] = [];
  radios.forEach((radio, id) => {
    columns.push({id, band: radio.band_ghz, standard: radio.standard, rate: radio.max_rate_mbps?.toString() ?? "",
      width: radio.channel_width_mhz});
    for (const network of radio.networks) {
      // A BSSID without a name keeps a row of its own until it is named.
      let row = network.ssid ? rows.find(item => item.ssid === network.ssid) : undefined;
      if (!row) rows.push(row = {ssid: network.ssid ?? "", cells: new Map(), proposed: false});
      row.cells.set(id, {bssid: (network.bssid ?? "").toUpperCase(), proposed: false, ...(network.purpose ? {use: network.purpose} : {})});
    }
  });
  return {columns, rows};
}

/** The use every radio of a row says, for one more radio that broadcasts it; none when they differ or say nothing. */
function radioRowUse(row: RadioRow): WifiPurpose | undefined {
  const said = new Set([...row.cells.values()].map(cell => cell.use));
  return said.size === 1 ? [...said][0] : undefined;
}

/** The radios the grid describes, as the command takes them; a radio without a band and without a network is dropped. */
function radioPayload(columns: RadioColumn[], rows: RadioRow[]): WifiRadio[] {
  const radios: WifiRadio[] = [];
  for (const column of columns) {
    const networks: WifiNetwork[] = [];
    for (const row of rows) {
      const cell = row.cells.get(column.id);
      // A network name is kept as typed: a space at either end is part of the name the clients report.
      const ssid = row.ssid, bssid = cell?.bssid.trim().toLowerCase().replace(/-/g, ":") ?? "";
      if (!cell || !(ssid || bssid)) continue;
      networks.push({...(ssid ? {ssid} : {}), ...(bssid ? {bssid} : {}), ...(ssid && cell.use ? {purpose: cell.use} : {})});
    }
    if (column.band == null && !networks.length) continue;
    const rate = Number(column.rate);
    radios.push({
      ...(column.band != null ? {band_ghz: column.band} : {}),
      ...(column.band != null && column.standard ? {standard: column.standard} : {}),
      ...(column.band != null && column.rate.trim() && Number.isInteger(rate) ? {max_rate_mbps: rate} : {}),
      ...(column.band != null && column.width ? {channel_width_mhz: column.width} : {}),
      networks,
    });
  }
  return radios;
}

/**
 * What a row holds that no radio would carry, were the grid saved as it is: a name on no radio, or
 * a ticked radio without the name or the BSSID it needs. A blank row holds nothing, and
 * a BSSID without a name is a declaration of its own.
 */
function radioRowLacks(row: RadioRow): "no_radio" | "unnamed" | undefined {
  if (row.ssid) return row.cells.size ? undefined : "no_radio";
  return [...row.cells.values()].some(cell => !cell.bssid.trim()) ? "unnamed" : undefined;
}

interface RadioProblem {
  kind: "name_long" | "name_twice" | "no_radio" | "unnamed" | "bssid" | "bssid_twice" | "rate";
  /** Where it stands: a row, one of its radios, or a radio alone. */
  row?: RadioRow;
  column?: RadioColumn;
}

/** What keeps the grid from being saved: the first problem found, with its place, or nothing. */
function radioProblem(columns: RadioColumn[], rows: RadioRow[]): RadioProblem | undefined {
  const long = rows.find(row => new TextEncoder().encode(row.ssid).length > 32);
  if (long) return {kind: "name_long", row: long};
  const twice = rows.find((row, index) => row.ssid && rows.findIndex(other => other.ssid === row.ssid) < index);
  if (twice) return {kind: "name_twice", row: twice};
  for (const row of rows) {
    const lacks = radioRowLacks(row);
    if (lacks) return {kind: lacks, row};
  }
  const addresses = new Set<string>();
  for (const row of rows) for (const column of columns) {
    const address = row.cells.get(column.id)?.bssid.trim().toLowerCase().replace(/-/g, ":");
    if (!address) continue;
    if (!bssidPattern.test(address) || parseInt(address.slice(0, 2), 16) & 1) return {kind: "bssid", row, column};
    if (addresses.has(address)) return {kind: "bssid_twice", row, column};
    addresses.add(address);
  }
  const column = columns.find(item => item.rate.trim() && !(Number.isInteger(Number(item.rate)) && Number(item.rate) >= 1
    && Number(item.rate) <= 10000000));
  return column && {kind: "rate", column};
}

function showRadioWindow(host: NetworksWindowHost, nodeId: string, saved?: () => void) {
  const {root, hass, locale} = host, snapshot = host.snapshot();
  if (!snapshot) return;
  const node = snapshot.nodes.find(item => item.node_id === nodeId);
  if (!node) return;
  const m = locale.messages, words = m.radios, language = locale.language;
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (forms: PluralForms, count: number) =>
    format(pluralText(forms, language, count), {count: count.toLocaleString(language)});
  const previous: WifiRadio[] = JSON.parse(JSON.stringify(node.wifi_radios ?? []));
  const {columns, rows} = radioGrid(previous);
  let nextId = columns.length;
  let meshRole = node.mesh_role ?? "", backhaul = node.backhaul ?? "";
  // What the Wi-Fi listeners hear of the equipment's BSSIDs when the window opens.
  const heardRadios = node.heard_radios ?? [];
  const openedMeshRole = meshRole, openedBackhaul = backhaul;
  let proposals = (snapshot.wifi_proposals ?? []).filter(item => item.node_id === nodeId);
  // The proposals an administrator refused for this equipment: no longer made, until offered again.
  let refusals: {ssid: string; bssid?: string}[] = (snapshot.wifi_refusals ?? []).filter(item => item.node_id === nodeId);
  // Refusing or offering again is saved at once: it is a decision about the proposal, not an edit of the radios.
  async function decide(item: {ssid: string; bssid?: string}, refused: boolean) {
    try {
      await hass.callWS({type: "ha_network_center/refuse_wifi_proposal", node_id: nodeId, ssid: item.ssid,
        ...(item.bssid ? {bssid: item.bssid.toLowerCase()} : {}), refused});
      console.debug("[ha_network_center] Wi-Fi proposal decision saved: refused=%s", refused);
      return true;
    } catch (error) {
      console.warn("[ha_network_center] Wi-Fi proposal decision failed: code=%s", requestErrorCode(error));
      shell.showBanner("warning", words.refuse_failed, "");
      return false;
    }
  }
  const names = new Map(snapshot.nodes.map(item => [item.node_id, item.name]));
  // The networks as they are now: a use said from this window shows here at once.
  let networks: readonly WifiNetworkUse[] = snapshot.wifi_networks ?? [];
  const mine = () => networks.filter(item => item.access_points.some(point => point.node_id === nodeId));
  const declaration = new DeclarationWindow("nc-radio-window", {icon: "mdi:access-point", title: words.title, eyebrow: node.name}, m,
    // A row that could not be saved as it is counts too: the payload alone does not hold it.
    () => JSON.stringify([radioPayload(columns, rows), rows.filter(radioRowLacks).map(row => [row.ssid, [...row.cells]]), meshRole, backhaul]));
  const shell = declaration.shell;

  const select = (label: string, options: [string, string][], value: string, onChange: (value: string) => void) => {
    const control = document.createElement("select");
    control.setAttribute("aria-label", label);
    for (const [key, text] of options) control.add(new Option(text, key, false, key === value));
    control.onchange = () => { onChange(control.value); footer(); };
    return control;
  };
  const labelled = (label: string, control: HTMLElement) => {
    const line = document.createElement("label");
    line.className = "nc-radio-field";
    const caption = document.createElement("span");
    caption.textContent = label;
    line.append(caption, control);
    return line;
  };
  // Two radios of one band are told apart by their place, as everywhere a radio is named.
  const bandOf = (column: RadioColumn) => column.band == null ? words.band_unknown
    : radioBandName(language, column.band, radioPlace(columns, column, item => item.band));

  function addProposal(proposal: WifiProposal) {
    let column = columns.find(item => item.band === proposal.band_ghz);
    if (!column) {
      // The radio without a band keeps the last place.
      const loose = proposal.band_ghz == null ? -1 : columns.findIndex(item => item.band == null);
      columns.splice(loose < 0 ? columns.length : loose, 0, column = {id: nextId++, band: proposal.band_ghz, rate: ""});
    }
    let row = rows.find(item => item.ssid === proposal.ssid);
    if (!row) rows.push(row = {ssid: proposal.ssid, cells: new Map(), proposed: true});
    const use = radioRowUse(row);
    row.cells.set(column.id, {bssid: proposal.bssid.toUpperCase(), proposed: true, ...(use ? {use} : {})});
    proposals = proposals.filter(item => item !== proposal);
  }

  function proposalStrip() {
    const strip = document.createElement("div");
    strip.className = "nc-radio-proposals";
    const text = document.createElement("p");
    text.textContent = plural(pluralForms(words, "proposals"), proposals.length);
    const list = document.createElement("ul");
    for (const proposal of proposals) {
      const item = document.createElement("li");
      const what = document.createElement("span");
      what.textContent = [proposal.ssid, proposal.band_ghz == null ? "" : bandText(language, proposal.band_ghz),
        proposal.bssid.toUpperCase(),
        proposal.client_id && names.has(proposal.client_id) ? format(words.seen_by, {name: names.get(proposal.client_id)!}) : "",
        proposal.ambiguous ? words.ambiguous : ""].filter(Boolean).join(" · ");
      const add = document.createElement("button");
      add.type = "button";
      add.className = "nc-button";
      add.dataset.kind = "quiet";
      add.textContent = words.add_proposal;
      add.onclick = () => { addProposal(proposal); render(); };
      const refuse = document.createElement("button");
      refuse.type = "button";
      refuse.className = "nc-button";
      refuse.dataset.kind = "quiet";
      refuse.textContent = words.refuse;
      refuse.title = words.refuse_hint;
      refuse.onclick = async () => {
        refuse.disabled = true;
        if (await decide(proposal, true)) {
          proposals = proposals.filter(other => other !== proposal);
          refusals = [...refusals, {ssid: proposal.ssid, bssid: proposal.bssid}];
        }
        render();
      };
      item.append(what, add, refuse);
      list.append(item);
    }
    strip.append(text, list);
    if (proposals.length > 1) {
      const all = document.createElement("button");
      all.type = "button";
      all.className = "nc-button";
      all.dataset.kind = "secondary";
      all.textContent = plural(pluralForms(words, "accept"), proposals.length);
      all.onclick = () => { for (const proposal of [...proposals]) addProposal(proposal); render(); };
      strip.append(all);
    }
    return strip;
  }

  /** The refused proposals, each with the way to have it offered again. */
  function refusalStrip() {
    const strip = document.createElement("div");
    strip.className = "nc-radio-proposals nc-radio-refusals";
    const text = document.createElement("p");
    text.textContent = words.refused_title;
    const list = document.createElement("ul");
    for (const refusal of refusals) {
      const item = document.createElement("li");
      const what = document.createElement("span");
      what.textContent = [refusal.ssid, refusal.bssid?.toUpperCase() ?? ""].filter(Boolean).join(" · ");
      const again = document.createElement("button");
      again.type = "button";
      again.className = "nc-button";
      again.dataset.kind = "quiet";
      again.textContent = words.offer_again;
      again.onclick = async () => {
        again.disabled = true;
        if (await decide(refusal, false)) refusals = refusals.filter(other => other !== refusal);
        render();
      };
      item.append(what, again);
      list.append(item);
    }
    strip.append(text, list);
    return strip;
  }

  function radioCard(column: RadioColumn) {
    const card = document.createElement("div");
    card.className = "nc-radio-card";
    const head = document.createElement("div");
    head.className = "nc-radio-card-head";
    if (column.band == null) {
      const title = document.createElement("strong");
      title.textContent = words.band_unknown;
      const help = document.createElement("p");
      help.className = "nc-field-help";
      help.textContent = words.band_unknown_help;
      head.append(title);
      card.append(head, help);
      return card;
    }
    // The name of the radio, with the channel a Wi-Fi listener hears it on.
    const title = document.createElement("strong");
    title.textContent = bandOf(column);
    head.append(title);
    const channel = heardOf(column)?.channel;
    if (channel != null) {
      const heardOn = document.createElement("small");
      heardOn.textContent = format(words.heard_channel, {channel: channel.toLocaleString(language)});
      head.append(heardOn);
    }
    const bandChoice = select(words.band, radioBands.map(band => [String(band), bandText(language, band)]), String(column.band), value => {
      column.band = Number(value);
      if (column.standard && !radioStandards[column.band].includes(column.standard)) column.standard = undefined;
      if (column.width && !radioWidthChoices(column).includes(column.width)) column.width = undefined;
      render();
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "nc-icon-button";
    remove.title = format(words.remove_radio, {band: bandOf(column)});
    remove.setAttribute("aria-label", remove.title);
    remove.append(shellIcon("mdi:close"));
    remove.onclick = () => {
      columns.splice(columns.indexOf(column), 1);
      for (const row of rows) row.cells.delete(column.id);
      render();
    };
    head.append(remove);
    const standards: [string, string][] = [["", words.unspecified],
      ...radioStandards[column.band].map(value => [value, words.standards[value]] as [string, string])];
    const rate = document.createElement("input");
    rate.type = "text";
    rate.inputMode = "numeric";
    rate.value = column.rate;
    rate.placeholder = words.unspecified;
    rate.setAttribute("aria-label", words.max_rate);
    rate.dataset.rate = String(column.id);
    rate.oninput = () => { column.rate = rate.value; footer(); };
    const rateBox = document.createElement("span");
    rateBox.className = "nc-radio-rate";
    const unit = document.createElement("span");
    unit.textContent = "Mbit/s";
    rateBox.append(rate, unit);
    const widths: [string, string][] = [["", words.unspecified],
      ...radioWidthChoices(column).map(value => [String(value), value.toLocaleString(language) + " MHz"] as [string, string])];
    card.append(head, labelled(words.band, bandChoice),
      labelled(words.standard, select(words.standard, standards, column.standard ?? "", value => {
        column.standard = (value || undefined) as WifiStandard | undefined;
        if (column.width && !radioWidthChoices(column).includes(column.width)) column.width = undefined;
        render();
      })),
      labelled(words.max_rate, rateBox),
      labelled(words.channel_width, select(words.channel_width, widths, column.width ? String(column.width) : "",
        value => { column.width = value ? Number(value) : undefined; })));
    const heard = heardLine(column);
    if (heard) card.append(heard);
    return card;
  }

  /** What a Wi-Fi listener hears of one of this radio's BSSIDs, on its band. */
  function heardOf(column: RadioColumn): HeardRadio | undefined {
    const addresses = new Set(rows.map(row => row.cells.get(column.id)?.bssid.trim().toLowerCase().replace(/-/g, ":"))
      .filter((value): value is string => !!value));
    return heardRadios.find(item => addresses.has(item.bssid) && item.band_ghz === column.band);
  }

  /**
   * What a Wi-Fi listener hears of this radio's BSSIDs, read from the record: its channel, its
   * width and its standard. **Fill in** puts the standard and the width into the card where
   * they are not specified yet, when the band and the standard allow them; nothing is saved
   * before Save, and a value already chosen is never replaced.
   */
  function heardLine(column: RadioColumn): HTMLElement | undefined {
    const heard = heardOf(column);
    if (!heard || column.band == null) return undefined;
    const facts = [heard.channel != null ? format(words.heard_channel, {channel: heard.channel.toLocaleString(language)}) : "",
      heard.channel_width_mhz != null ? heard.channel_width_mhz.toLocaleString(language) + " MHz" : "",
      heard.standard ? words.standards[heard.standard] : ""].filter(Boolean).join(" · ");
    if (!facts) return undefined;
    const line = document.createElement("div");
    line.className = "nc-radio-heard";
    const text = document.createElement("p");
    text.className = "nc-field-help";
    text.textContent = format(words.heard, {facts});
    line.append(text);
    const {standard, width} = radioHeardFill(column.band, column.standard, column.width, heard);
    if (standard || width) {
      const fill = document.createElement("button");
      fill.type = "button";
      fill.className = "nc-button";
      fill.dataset.kind = "quiet";
      // The button says what it fills in: a standard already chosen is not named.
      fill.textContent = format(words.heard_fill, {facts: [standard ? words.standards[standard] : "",
        width ? width.toLocaleString(language) + " MHz" : ""].filter(Boolean).join(" · ")});
      fill.title = words.heard_hint;
      fill.setAttribute("aria-label", format(words.heard_fill_label, {band: bandOf(column)}));
      fill.onclick = () => {
        if (standard) column.standard = standard;
        if (width) column.width = width;
        console.debug("[ha_network_center] Radio filled in from a Wi-Fi listener: standard=%s, width=%s", !!standard, !!width);
        render();
      };
      line.append(fill);
    }
    return line;
  }

  function grid() {
    const table = document.createElement("table");
    table.className = "nc-radio-grid";
    const head = table.createTHead().insertRow();
    for (const text of [words.network, ...columns.map(bandOf), words.purpose, ""]) {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = text;
      head.append(cell);
    }
    const body = table.createTBody();
    for (const row of rows) {
      const line = body.insertRow();
      line.toggleAttribute("data-proposed", row.proposed);
      const name = document.createElement("input");
      name.type = "text";
      name.value = row.ssid;
      name.placeholder = words.network_placeholder;
      name.setAttribute("aria-label", words.network);
      name.dataset.network = "";
      // What the boxes, the addresses and the button of the row are called follows its name as it is typed.
      const called: (() => void)[] = [], call = (control: HTMLElement, text: () => string) => {
        const write = () => { control.setAttribute("aria-label", text()); if (control instanceof HTMLButtonElement) control.title = text(); };
        called.push(write);
        write();
      };
      name.oninput = () => { row.ssid = name.value; for (const write of called) write(); footer(); };
      line.insertCell().append(name);
      for (const column of columns) {
        const cell = line.insertCell();
        cell.dataset.label = bandOf(column);
        const state = row.cells.get(column.id);
        cell.toggleAttribute("data-proposed", !!state?.proposed);
        const box = document.createElement("label");
        box.className = "nc-radio-cell";
        const tick = document.createElement("input");
        tick.type = "checkbox";
        tick.checked = !!state;
        call(tick, () => format(words.broadcast_on, {network: row.ssid || words.network_placeholder, band: bandOf(column)}));
        const address = document.createElement("input");
        address.type = "text";
        address.className = "nc-radio-bssid";
        address.value = state?.bssid ?? "";
        address.placeholder = "BSSID";
        address.hidden = !state;
        call(address, () => format(words.bssid_of, {network: row.ssid || words.network_placeholder, band: bandOf(column)}));
        const band = document.createElement("span");
        band.className = "nc-radio-cell-band";
        band.textContent = bandOf(column);
        tick.onchange = () => {
          const use = radioRowUse(row);
          if (tick.checked) row.cells.set(column.id, {bssid: address.value, proposed: false, ...(use ? {use} : {})});
          else row.cells.delete(column.id);
          address.hidden = !tick.checked;
          footer();
        };
        address.oninput = () => {
          const current = row.cells.get(column.id);
          if (current) current.bssid = address.value;
          footer();
        };
        box.append(tick, band);
        cell.append(box, address);
      }
      // What the network is for belongs to all its access points: it is read here, and said in its own window.
      const purpose = line.insertCell(), network = networkOn(networks, nodeId, row.ssid);
      purpose.dataset.label = words.purpose;
      purpose.className = "nc-radio-use";
      purpose.textContent = (network && networkUseText(m, network)) || words.unspecified;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "nc-icon-button";
      call(remove, () => format(words.remove_network, {network: row.ssid || words.network_placeholder}));
      remove.append(shellIcon("mdi:close"));
      remove.onclick = () => { rows.splice(rows.indexOf(row), 1); render(); };
      line.insertCell().append(remove);
    }
    return table;
  }

  /** Where the uses of these networks are said: once for all their access points, in their own window over this one. */
  function usesLine() {
    const line = document.createElement("p"), edit = quiet(m.wifi_networks.edit_uses, () => showNetworksWindow({...host, saved: now => { networks = now; render(); }}, mine()));
    line.className = "nc-field-help nc-radio-uses";
    line.append(m.wifi_networks.said_once + " ", edit);
    return line;
  }

  /** The grid in a box of its own: with many radios it scrolls there, never the window. */
  function gridBox() {
    const box = document.createElement("div");
    box.className = "nc-radio-grid-box";
    box.append(grid());
    return box;
  }

  function section(title: string, hint: string, ...content: HTMLElement[]) {
    const block = document.createElement("section");
    block.className = "nc-radio-section";
    const heading = document.createElement("h3");
    heading.className = "nc-section-title";
    heading.textContent = title;
    const help = document.createElement("p");
    help.className = "nc-field-help";
    help.textContent = hint;
    help.hidden = !hint;
    block.append(heading, help, ...content);
    return block;
  }

  function quiet(label: string, onClick: () => void, disabled = false) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "nc-button";
    button.dataset.kind = "quiet";
    button.textContent = label;
    button.disabled = disabled;
    button.onclick = onClick;
    return button;
  }

  function render() {
    const cards = document.createElement("div");
    cards.className = "nc-radio-cards";
    cards.append(...columns.map(radioCard));
    const banded = columns.filter(column => column.band != null).length;
    const addRadio = quiet(words.add_radio, () => {
      const free = radioBands.find(band => !columns.some(column => column.band === band)) ?? 5;
      // The radio without a band keeps the last place.
      const loose = columns.findIndex(column => column.band == null);
      columns.splice(loose < 0 ? columns.length : loose, 0, {id: nextId++, band: free, rate: ""});
      render();
    }, banded >= 8);
    const empty = document.createElement("p");
    empty.className = "nc-field-help";
    empty.textContent = words.no_radio;
    empty.hidden = columns.length > 0;
    const addNetwork = quiet(words.add_network, () => {
      rows.push({ssid: "", cells: new Map(), proposed: false});
      render();
      const inputs = shell.body.querySelectorAll<HTMLInputElement>(".nc-radio-grid tbody tr:last-child input[type=text]");
      inputs[0]?.focus();
    }, !columns.length);
    const roles: [string, string][] = [["", words.unspecified], ["controller", words.mesh_roles.controller],
      ["agent", words.mesh_roles.agent], ["standalone", words.mesh_roles.standalone]];
    const links: [string, string][] = [["", words.unspecified], ["wired", words.backhauls.wired], ["wireless", words.backhauls.wireless]];
    const place = document.createElement("div");
    place.className = "nc-radio-place";
    place.append(labelled(words.mesh_role, select(words.mesh_role, roles, meshRole, value => { meshRole = value; })),
      labelled(words.backhaul, select(words.backhaul, links, backhaul, value => { backhaul = value; })));
    // A radio added or removed, a box ticked or a proposal answered draws the window again: the control just used keeps the focus.
    replaceShown(shell.body, [
      ...(proposals.length ? [proposalStrip()] : []),
      section(words.radios, words.radios_hint, cards, empty, addRadio),
      // Without any radio left, the networks still named stay in view: each is ticked on another radio, or removed.
      section(words.networks, words.networks_hint, ...(columns.length || rows.length ? [gridBox()] : []), ...(mine().length ? [usesLine()] : []), addNetwork),
      section(words.place, "", place),
      ...(refusals.length ? [refusalStrip()] : [])]);
    footer();
  }

  function footer() {
    const problem = radioProblem(columns, rows);
    declaration.footer([{label: m.record.save, kind: "primary", disabled: !declaration.changed(), onClick: () => { if (problem) show(problem); else void save(); }}],
      problem ? format(words.problems[problem.kind], {network: problem.row?.ssid ?? ""}) : words.footer);
  }

  /** Takes the reader to what keeps the grid from being saved, which the footer names. */
  function show(problem: RadioProblem) {
    const line = problem.row && shell.body.querySelectorAll<HTMLElement>(".nc-radio-grid tbody tr")[rows.indexOf(problem.row)];
    const cell = (column: RadioColumn) => line?.querySelectorAll<HTMLElement>("td")[1 + columns.indexOf(column)];
    const control = problem.kind === "rate" ? shell.body.querySelector<HTMLElement>(`[data-rate="${problem.column!.id}"]`)
      : problem.kind === "no_radio" ? line?.querySelector<HTMLElement>("input[type=checkbox]") ?? line?.querySelector<HTMLElement>("button")
      : problem.column ? cell(problem.column)?.querySelector<HTMLElement>(".nc-radio-bssid") : line?.querySelector<HTMLElement>("[data-network]");
    console.debug("[ha_network_center] Radios not sent: problem=%s", problem.kind);
    if (control) shell.point(control);
  }

  function save() {
    const radios = radioPayload(columns, rows);
    // The place in the mesh is sent only when this window changed it: left as it was opened, it would
    // undo what another window saved meanwhile, which the check on the radios does not see.
    return declaration.send(hass, {type: "ha_network_center/set_wifi_radios", node_id: nodeId, radios, previous,
      ...(meshRole !== openedMeshRole ? {mesh_role: meshRole || null} : {}),
      ...(backhaul !== openedBackhaul ? {backhaul: backhaul || null} : {})}, "Radio declaration",
      code => code === "settings_changed" ? words.changed : code === "invalid_radios" ? words.invalid : words.failed,
      () => {
        console.info("[ha_network_center] Declared the radios of an equipment: radios=%d, networks=%d", radios.length,
          radios.reduce((count, radio) => count + radio.networks.length, 0));
        saved?.();
      });
  }

  render();
  declaration.open(root);
}
