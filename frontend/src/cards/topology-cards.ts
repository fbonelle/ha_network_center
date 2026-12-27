// Card editor and the household summary card.

/**
 * The first option a card cannot read, or nothing when the configuration is usable.
 *
 * Every card checks every option it knows, whether it uses it or not: an option a card does
 * not use is left aside, never refused for that, so a configuration moved from one card to
 * another stays valid as long as each value is one the cards can read. A choice is one of its
 * values (an empty text being no choice), and a navigation needs a path that stays inside
 * Home Assistant (`navigation_path` is then the option named). Keys the cards do not know
 * (`card_mod`, `grid_options`, `view_layout`…) are not checked and are kept as they are.
 */
function cardConfigError(config: unknown): string | undefined {
  if (!config || typeof config !== "object" || Array.isArray(config)) return "type";
  const options = config as Record<string, unknown>;
  const text = (value: unknown) => typeof value === "string";
  const flag = (value: unknown) => typeof value === "boolean";
  const texts = (value: unknown) => Array.isArray(value) && value.every(text);
  const among = (...choices: string[]) => (value: unknown) => typeof value === "string" && choices.includes(value);
  // A filter left empty filters nothing: an empty text is accepted beside the values.
  const filter = (...choices: string[]) => among("", ...choices);
  const kinds: Record<string, (value: unknown) => boolean> = {
    root: text, wan_gateway: text, title: text, accent_color: text, family: text, lan_entity: text, wan_entity: text,
    status: filter("online", "offline", "unreachable", "powered_off", "sleeping", "maintenance", "away", "unknown"),
    severity: filter("normal", "critical"), labels: among("name", "ip", "hidden"),
    max_neighbors: value => Number.isInteger(value) && (value as number) >= 1 && (value as number) <= 100,
    include_nodes: texts, exclude_nodes: texts, areas: texts, ha_labels: texts,
    density: among("auto", "compact"), orientation: among("auto", "horizontal", "vertical"),
    sort_by: among("name", "status", "signal"), status_labels: among("attention_only", "all_devices"),
    editable: flag, show_legend: flag, show_leaf_names: flag, fullscreen: flag, remember_navigation: flag, show_badges: flag,
    animate_navigation: flag, animate_traffic: flag, animate_status: flag, illustration: flag, animations: flag, compact: flag,
    show_wifi_band: flag, show_link_speed: flag, show_header: flag, show_network_status: flag, share_selection: flag,
    tap_action: tapActionReadable,
  };
  const invalid = Object.keys(kinds).find(name => options[name] !== undefined && options[name] !== null && !kinds[name](options[name]));
  if (invalid || !options.tap_action) return invalid;
  // A tap action the cards can read may still name a page they cannot go to.
  const tap = options.tap_action as {action?: unknown; navigation_path?: unknown};
  return tap.action === "navigate" && !navigationTarget(tap.navigation_path as string) ? "navigation_path" : undefined;
}

/** The error a card raises for the option `cardConfigError` named, in the reader's language. */
function cardConfigMessage(messages: TopologyMessages, option: string): string {
  return option === "navigation_path" ? messages.card_navigation_invalid : fillText(messages.card_config_invalid, {option});
}

/**
 * A tap action the cards can read: its kind, and for a navigation a path and an optional
 * replace flag. Whether the path can be gone to is `navigationTarget`'s to say.
 */
function tapActionReadable(value: unknown): boolean {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const action = value as Record<string, unknown>;
  if (action.action === "navigate") {
    // A path made of spaces leads nowhere: the navigation needs a real destination.
    return typeof action.navigation_path === "string" && action.navigation_path.trim() !== ""
      && (action.navigation_replace === undefined || typeof action.navigation_replace === "boolean");
  }
  return typeof action.action === "string" && ["details", "none", "nothing", "more-info"].includes(action.action);
}

/**
 * Where a navigation path leads, as the History API takes it, or nothing when it leaves Home
 * Assistant. A card changes the page without loading one, which the browser allows inside the
 * origin of the page only: a dashboard path (`/lovelace/0`), a query, or a hash alone, which
 * keeps the dashboard in view for a pop-up engine. Another site (`https://…`, `//host`), another
 * scheme and a text that is no address are refused when the card is configured, and never
 * reach the History API, which would raise on them.
 */
function navigationTarget(path: string): string | undefined {
  const here = typeof location === "undefined" ? undefined : location;
  // Outside a page (the checks of a build) any address stands for Home Assistant's.
  const base = here?.href ?? "http://homeassistant.invalid/lovelace/0";
  const trimmed = path.trim();
  let target: URL, page: URL;
  try {
    page = new URL(base);
    target = new URL(trimmed, page);
  } catch {
    return undefined;
  }
  // The scheme and the host, not the origin: a page opened from a file has none to compare.
  if (target.protocol !== page.protocol || target.host !== page.host) return undefined;
  if (!trimmed.startsWith("#")) return trimmed;
  // A hash alone keeps the dashboard in view.
  return here ? here.pathname + here.search + trimmed : trimmed;
}

type EditorField = {name: string; selector?: object; type?: string; title?: string; flatten?: boolean; expanded?: boolean;
  disabled?: boolean; schema?: EditorField[]};

/** The option names of a form, those inside its folded sections included. */
function editorLeaves(schema: EditorField[]): string[] {
  return schema.flatMap(field => field.schema ? editorLeaves(field.schema) : [field.name]);
}

/**
 * What a tap does, as the editor shows it: the card's own details, Home Assistant's more-info,
 * a page, with its path and whether it replaces the page in the history, or nothing. Home
 * Assistant's own action picker is not used: its "No action" is stored as `none`, which opens
 * the card's details, as dashboards made before this editor expect. Doing nothing is a choice
 * of its own, stored as `nothing`.
 */
function tapFields(action: CardOptions["tap_action"]): {tap_action: string; navigation_path?: string; navigation_replace?: boolean} {
  if (action?.action === "more-info") return {tap_action: "more-info"};
  if (action?.action === "nothing") return {tap_action: "nothing"};
  if (action?.action === "navigate") {
    return {tap_action: "navigate", navigation_path: action.navigation_path ?? "", navigation_replace: action.navigation_replace === true};
  }
  return {tap_action: "details"};
}

/**
 * The tap action the editor's fields make. A choice of the card's details keeps the action the
 * configuration already held when it meant the same (absent, `none` or `details`), so editing
 * another setting never rewrites it.
 */
function tapActionOf(fields: Record<string, unknown>, previous: CardOptions["tap_action"]): CardOptions["tap_action"] {
  if (fields.tap_action === "more-info") return {action: "more-info"};
  if (fields.tap_action === "nothing") return {action: "nothing"};
  if (fields.tap_action === "navigate") {
    return {action: "navigate", navigation_path: typeof fields.navigation_path === "string" ? fields.navigation_path : "",
      ...(fields.navigation_replace === true ? {navigation_replace: true} : {})};
  }
  return !previous || previous.action === "none" || previous.action === "details" ? previous : {action: "details"};
}

class TopologyCardEditor extends HTMLElement {
  private config: CardOptions = {};
  private current?: TopologyHass;
  private nodes: TopologyNode[] = [];
  private scopeForm = document.createElement("ha-form");
  private appearanceForm = document.createElement("ha-form");
  private generation = 0;
  // Shown instead of the form when Home Assistant's native form cannot be loaded.
  private fallback = document.createElement("div");
  // A page typed in the form that leaves Home Assistant: shown in its field, never saved.
  private heldPath?: {action: "navigate"; navigation_path: string; navigation_replace?: boolean};
  // Says, under the form, why that page is not saved.
  private pathNotice = document.createElement("p");
  constructor() {
    super();
    const root = this.attachShadow({mode:"open"});
    const style = document.createElement("style");
    style.textContent = "fieldset{border:0;margin:0 0 16px;padding:0;min-width:0}legend{font-weight:600;padding:8px 0}"
      + ".fallback{display:flex;flex-direction:column;gap:8px;padding:12px 16px;border-inline-start:4px solid var(--warning-color);"
      + "background:color-mix(in srgb,var(--warning-color) 10%,transparent);border-radius:8px;margin-bottom:16px}"
      // The notice sets its own display: say again that hidden hides it, or its empty frame shows above the form.
      + ".fallback[hidden]{display:none}"
      + ".fallback p{margin:0}.fallback .actions{display:flex;flex-wrap:wrap;gap:12px;align-items:center}"
      + ".fallback button{min-height:36px;padding:0 16px;border-radius:18px;border:1px solid var(--divider-color);"
      + "background:var(--card-background-color);color:var(--primary-text-color);font:inherit;cursor:pointer}"
      + ".fallback a{color:var(--primary-color)}"
      + ".path-notice{margin:0 0 16px;padding:8px 12px;border-inline-start:4px solid var(--error-color);border-radius:8px;"
      + "background:color-mix(in srgb,var(--error-color) 10%,transparent);color:var(--primary-text-color)}"
      + ".path-notice[hidden]{display:none}";
    this.pathNotice.className = "path-notice";
    this.pathNotice.setAttribute("role", "alert");
    this.pathNotice.hidden = true;
    this.fallback.className = "fallback";
    this.fallback.hidden = true;
    root.append(style, this.fallback);
    for (const form of [this.scopeForm, this.appearanceForm]) {
      const group = document.createElement("fieldset");
      group.append(document.createElement("legend"), form);
      root.append(group);
      form.addEventListener("value-changed", event => {
        const config = {...this.config};
        const leaves = editorLeaves((form as HTMLElement & {schema:EditorField[]}).schema);
        for (const name of leaves) delete config[name as keyof CardOptions];
        const value = {...(event as CustomEvent).detail.value} as Record<string, unknown>;
        // The tap fields of the form make one tap action in the configuration.
        if (leaves.includes("tap_action")) {
          const action = tapActionOf(value, this.config.tap_action);
          delete value.tap_action;
          delete value.navigation_path;
          delete value.navigation_replace;
          // A page outside Home Assistant is not saved: the tap action in place is kept, the
          // field keeps what was typed and a notice says why, until the path is one a card can go to.
          const outside = action?.action === "navigate" && action.navigation_path.trim() !== "" && !navigationTarget(action.navigation_path);
          this.heldPath = outside ? action : undefined;
          const kept = outside ? this.config.tap_action : action;
          if (kept) value.tap_action = kept;
        }
        this.config = {...config, ...value, type:this.config.type} as CardOptions;
        this.render();
        this.dispatchEvent(new CustomEvent("config-changed", {detail:{config:this.config}, bubbles:true, composed:true}));
      });
    }
    root.append(this.pathNotice);
  }

  private group(form: HTMLElement, title: string, schema: EditorField[], values: Record<string,unknown>,
                labels: Record<string,string>) {
    const group = form.parentElement!;
    // While the native form cannot be loaded, its place says so instead.
    group.hidden = !schema.length || !this.fallback.hidden;
    group.querySelector("legend")!.textContent = title;
    const data = Object.fromEntries(editorLeaves(schema).filter(name => name in values).map(name => [name, values[name]]));
    const help: Record<string,string> = this.current ? topologyLocale(this.current.language).messages.card_help : {};
    // A setting that depends on another one turned off is greyed, and its help says which to turn on.
    const words = this.current ? topologyLocale(this.current.language).messages.card_editor : undefined;
    const needs: Record<string,string> = {show_network_status: words?.needs_header ?? "", illustration: words?.needs_header ?? "",
      animate_status: words?.needs_animations ?? "", animate_navigation: words?.needs_animations ?? "", animate_traffic: words?.needs_animations ?? ""};
    Object.assign(form, {hass:this.current, data, schema,
      computeLabel:(field:EditorField)=>field.title ?? labels[field.name],
      computeHelper:(field:EditorField)=>field.disabled ? needs[field.name] || help[field.name] : help[field.name]});
  }

  /**
   * The settings that only act while another one is on: greyed while it is off, their value kept.
   * The header carries the network status and the illustration; the animations carry their details.
   */
  private dependent(schema: EditorField[], values: Record<string,unknown>): EditorField[] {
    const off = (name: string) => values[name] === false;
    const parent: Record<string,string> = {show_network_status:"show_header", illustration:"show_header",
      animate_status:"animations", animate_navigation:"animations", animate_traffic:"animations"};
    return schema.map(field => field.schema ? {...field, schema:this.dependent(field.schema, values)}
      : parent[field.name] && off(parent[field.name]) ? {...field, disabled:true} : field);
  }

  /** Shows the native form, or says that it could not be loaded with the way to the code editor. */
  private async showForm() {
    let loaded = false;
    try {
      await loadTopologyForm();
      loaded = !!customElements.get("ha-form");
    } catch {
      loaded = false;
    }
    this.fallback.hidden = loaded;
    if (loaded) { this.render(); return; }
    for (const form of [this.scopeForm, this.appearanceForm]) form.parentElement!.hidden = true;
    console.warn("[ha_network_center] Native form controls unavailable: the editor offers the code editor");
    const words = topologyLocale(this.current?.language ?? "en").messages.card_editor;
    const title = document.createElement("strong");
    title.textContent = words.fallback_title;
    const text = document.createElement("p");
    text.textContent = words.fallback_text;
    const retry = document.createElement("button");
    retry.type = "button";
    retry.textContent = words.retry;
    retry.onclick = () => void this.showForm();
    const guide = document.createElement("a");
    guide.href = cardGuideUrl;
    guide.target = "_blank";
    guide.rel = "noopener noreferrer";
    guide.textContent = words.guide + " ↗";
    const actions = document.createElement("div");
    actions.className = "actions";
    actions.append(retry, guide);
    this.fallback.replaceChildren(title, text, actions);
  }

  /** A folded section of the form; its options stay at the top level of the configuration. */
  private section(name: string, title: string, names: string[], selectors: Record<string, object> = {}): EditorField {
    return {type:"expandable", name, title, flatten:true,
      schema:names.map(option => ({name:option, selector:selectors[option] ?? {boolean:{}}}))};
  }
  connectedCallback() {
    void this.showForm();
  }

  private choicesConnection?: TopologyHass["connection"];
  setConfig(config: CardOptions) { this.config = config; this.loadChoices(); this.render(); }
  set hass(hass: TopologyHass) {
    followTopologyTimeFormat(hass.locale?.time_format);
    followTopologyTimeZone(hass);
    const languageChanged = this.current?.language !== hass.language;
    const first = !this.current;
    this.current = hass;
    for (const form of [this.scopeForm, this.appearanceForm]) Object.assign(form, { hass });
    this.loadChoices();
    if (first || languageChanged) this.render();
  }
  private loadChoices() {
    const hass = this.current;
    if (hass && hass.connection !== this.choicesConnection && this.config.type) {
      this.choicesConnection = hass.connection;
      const generation = ++this.generation;
      this.nodes = [];
      void hass.callWS<Snapshot>({type:"ha_network_center/get_topology"}).then(snapshot => {
        if (generation === this.generation) { this.nodes = snapshot.nodes; this.render(); }
      }).catch(() => console.debug("[ha_network_center] Editor network choices unavailable"));
    }
  }
  private render() {
    if (!this.current || topologyCatalogWait(this.current.language, () => this.render())) return;
    const m = topologyLocale(this.current.language).messages;
    const type = this.config.type ?? "";
    const choices = this.nodes.map(n => ({value:n.node_id, label:n.name}));
    const select = (name: string, options: {value:string;label:string}[]) =>
      ({name, selector:{select:{options, mode:"dropdown"}}});
    if (type === "custom:network-center-summary-card") {
      this.group(this.scopeForm, m.sources, ["lan_entity","wan_entity"].map(name=>({name,selector:{entity:{filter:{domain:"sensor"}}}})),
        {lan_entity:"sensor.ha_network_center",wan_entity:"sensor.ha_network_center_wan",...this.config},
        {lan_entity:m.local_network,wan_entity:m.internet});
      this.group(this.appearanceForm,m.scope,[select("root",choices)],{...this.config},{root:m.branch_root});
      return;
    }
    const overview = type === "custom:network-center-overview-card";
    // Interactions: what a tap on a device does, and whether the selection is shared with the
    // other cards of the dashboard (a pop-up engine such as Bubble Card then shows the details).
    const taps = m.card_interactions;
    const tap = tapFields(this.heldPath ?? this.config.tap_action);
    this.pathNotice.hidden = !this.heldPath;
    this.pathNotice.textContent = this.heldPath ? m.card_editor.navigation_outside : "";
    const tapSelectors: Record<string, object> = {
      tap_action: {select: {mode: "dropdown", options: [{value: "details", label: taps.tap_details},
        {value: "more-info", label: taps.tap_more_info}, {value: "navigate", label: taps.tap_navigate},
        {value: "nothing", label: taps.tap_nothing}]}},
      navigation_path: {text: {}}, navigation_replace: {boolean: {}}};
    // The path and the history follow a tap that goes to a page.
    const tapNames = tap.tap_action === "navigate" ? ["tap_action", "navigation_path", "navigation_replace"] : ["tap_action"];
    const interactionLabels = {tap_action:taps.tap_action, navigation_path:taps.navigation_path,
      navigation_replace:taps.navigation_replace, share_selection:taps.share_selection};
    const diagram = overview || type.includes("-diagram-");
    const incidentOnly = type.includes("-incidents-");
    const explorer = type.includes("-explorer-");
    const map = type.includes("-constellation-");
    // The network map lays itself out: it has no ring, badge or density to set.
    const graph = type.includes("-map-");
    if (explorer || map || graph || type.includes("-diagram-")) {
      const labels:Record<string,string> = {...m.card_controls,root:m.explorer_start,
        areas:m.room,ha_labels:m.ha_labels,show_header:m.show_header,show_network_status:m.network_status_badges,
        show_link_speed:m.show_link_speed,show_wifi_band:m.wifi_band,illustration:m.illustrated_header,animations:m.animations,
        accent_color:m.accent_color,compact:m.compact_layout,wan_gateway:m.wan_gateway,labels:m.diagram_labels,family:m.family_filter,status:m.effective_status,...interactionLabels};
      const multiple = (name:string,options:{value:string;label:string}[])=>({name,selector:{select:{options,multiple:true,mode:"dropdown"}}});
      const strings = (items:(string|undefined)[])=>[...new Set(items.filter((v):v is string=>!!v))].sort().map(value=>({value,label:value}));
      const scope = [select("root",choices),multiple("areas",strings(this.nodes.map(n=>n.organization?.area))),
        multiple("ha_labels",strings(this.nodes.flatMap(n=>n.organization?.labels ?? []))),multiple("include_nodes",choices),multiple("exclude_nodes",choices)];
      if (!explorer) scope.push(select("family",strings(this.nodes.map(n=>n.family ?? undefined))),
        select("status",Object.entries(m.statuses).map(([value,label])=>({value,label}))));
      // The starting point stays in view; the filters that narrow the card fold into one
      // section, which counts those in use and opens by itself when one is.
      const [rootField, ...filters] = scope;
      const active = filters.filter(field => {
        const value = this.config[field.name as keyof CardOptions];
        return Array.isArray(value) ? value.length > 0 : value !== undefined && value !== null && value !== "";
      }).length;
      const words = m.card_editor;
      const advanced: EditorField = {type:"expandable", name:"advanced_section", flatten:true, expanded:active > 0, schema:filters,
        title:active ? formatTopologyMessage(pluralText(pluralForms(words, "advanced_active"), this.current!.language, active), this.current!.language, {count:active})
          : words.advanced};
      this.group(this.scopeForm,m.scope,[rootField, advanced],{...this.config},labels);
      const named = (name:string,keys:(keyof typeof m.card_controls)[]) => select(name,keys.map(value=>({value,label:m.card_controls[value]})));
      // Everyday options stay in view; the header, the animations and the interactions
      // each fold into a section, so the form reads in one screen.
      const shown = graph ? ["show_legend"] : ["show_badges","show_wifi_band","show_link_speed"];
      if (map) shown.push("show_legend","show_leaf_names");
      if (diagram) shown.push("compact");
      const header = ["show_header","show_network_status","illustration"];
      const motion = graph ? ["animations"] : ["animations","animate_status","animate_navigation","animate_traffic"];
      const behaviour = [...tapNames,"share_selection","fullscreen","remember_navigation"];
      if (map) behaviour.push("editable");
      // The title and the order come first: they are what a card is most often given.
      const appearance:EditorField[] = [{name:"title",selector:{text:{}}},...(graph ? [] : [named("sort_by",["name","status"])]),{name:"accent_color",selector:{ui_color:{}}},
        ...(graph ? [] : [named("status_labels",["attention_only","all_devices"]),named("density",["auto","compact"])])];
      if (diagram) appearance.push(named("orientation",["auto","horizontal","vertical"]),select("labels",[{value:"name",label:m.names},{value:"ip",label:m.ip_addresses},{value:"hidden",label:m.hide_labels}]),select("wan_gateway",choices.filter(c=>this.nodes.some(n=>n.node_id===c.value && !n.parent_id))));
      else if (!graph) appearance.push({name:"max_neighbors",selector:{number:{min:1,max:100,step:1,mode:"box"}}});
      if (map || graph) appearance.push(select("wan_gateway",choices.filter(c=>this.nodes.some(n=>n.node_id===c.value && !n.parent_id))));
      appearance.push(...shown.map(name=>({name,selector:{boolean:{}}})),
        this.section("header_section", m.card_sections.header, header),
        this.section("motion_section", m.animations, motion),
        this.section("interaction_section", m.card_sections.interactions, behaviour, tapSelectors));
      const on = [...shown, ...motion, "show_header", "remember_navigation"];
      const shownValues: Record<string,unknown> = {...Object.fromEntries(on.map(k=>[k,true])),show_network_status:false,illustration:false,share_selection:false,editable:false,show_leaf_names:false,fullscreen:false,compact:false,show_link_speed:!diagram,density:"auto",sort_by:"name",orientation:"auto",status_labels:"attention_only",...this.config,...tap};
      this.group(this.appearanceForm,m.appearance,this.dependent(appearance, shownValues),shownValues,labels);
      return;
    }
    const schema: {name:string;selector:object}[] = [select("root",choices)];
    if (!incidentOnly && !type.includes("-conflicts-")) schema.push(select("family", [...new Set(this.nodes.map(n=>n.family).filter((v): v is string=>!!v))].sort().map(v=>({value:v,label:v}))),
      select("status", Object.entries(m.statuses).map(([value,label])=>({value,label}))));
    if (incidentOnly || overview) schema.push(select("severity", [{value:"critical",label:m.critical},{value:"normal",label:m.normal_severity}]));
    const scope = schema.splice(0);
    if (diagram) schema.push(select("labels", [{value:"name",label:m.names},{value:"ip",label:m.ip_addresses},{value:"hidden",label:m.hide_labels}]),
      select("wan_gateway", this.nodes.filter(node => !node.parent_id).map(node => ({value: node.node_id, label: node.name}))),
      {name:"compact",selector:{boolean:{}}});
    // The declared speed belongs to wired links: the Wi-Fi card, which lists wireless clients, has none to show.
    if (!incidentOnly && !type.includes("-conflicts-") && !type.includes("-wifi-")) schema.push({name:"show_link_speed",selector:{boolean:{}}});
    // The Wi-Fi card can open with the weakest signals first in each group.
    if (type.includes("-wifi-")) schema.push(select("sort_by", [{value:"name",label:m.link.sort_name},{value:"signal",label:m.link.sort_signal}]));
    // The status labels are a display setting: they stay with the sort, above the folded sections.
    if (!incidentOnly && !type.includes("-conflicts-")) schema.push(select("status_labels",
      (["attention_only","all_devices"] as const).map(value=>({value,label:m.card_controls[value]}))));
    const fields: EditorField[] = schema;
    fields.push({name:"accent_color",selector:{ui_color:{}}},{name:"animations",selector:{boolean:{}}},
      this.section("header_section", m.card_sections.header, ["show_header","show_network_status","illustration"]));
    if (!incidentOnly) fields.push(this.section("interaction_section", m.card_sections.interactions,
      [...tapNames,"share_selection"], tapSelectors));
    const labels: Record<string,string> = {root:m.branch_root, family:m.family_filter, status:m.effective_status,
      severity:m.filter_incident_severity, labels:m.diagram_labels, compact:m.compact_layout,
      show_link_speed:m.show_link_speed, show_header:m.show_header, show_network_status:m.network_status_badges, wan_gateway:m.wan_gateway, animations:m.animations, illustration:m.illustrated_header,
      accent_color:m.accent_color, status_labels:m.card_controls.status_labels, sort_by:m.card_controls.sort_by, ...interactionLabels};
    // The tabbed overview carries the illustrated header and the network status; the other
    // cards open with their title alone.
    const full = overview || type === "custom:network-center-home-card";
    const values = {show_header:true,show_network_status:full,animations:true,illustration:full,share_selection:false,status_labels:"attention_only",...this.config,...tap};
    this.group(this.scopeForm, m.scope, scope, values, labels);
    this.group(this.appearanceForm, m.appearance, this.dependent(schema, values), values, labels);
  }
}
if (!customElements.get("ha-network-center-editor")) customElements.define("ha-network-center-editor", TopologyCardEditor);

interface SummaryHass extends TopologyHass {
  states: Record<string, {state:string}>;
  formatEntityState?(entity: {state:string}): string;
}

class HouseholdSummary extends HTMLElement {
  private current?: SummaryHass;
  private rootId?: string;
  private rootNode?: TopologyNode;
  private feedConnection?: TopologyHass["connection"];
  // How long to wait before subscribing again after a refusal; back to its start once a snapshot arrives.
  private feedDelay = 500;
  // The one retry waiting after a refusal, cleared when the feed stops.
  private retryTimer = 0;
  private releaseFeed?: () => void;
  private feedGeneration = 0;
  // Why the branch cannot be read, for the subscription in place: the reader may not read the
  // network (`denied`), Network Center does not answer and is asked again (`retrying`), or the
  // network holds no such equipment (`missing`). Forgotten with the subscription.
  private feedReason?: "denied" | "retrying" | "missing";
  private config = {lan_entity:"sensor.ha_network_center", wan_entity:"sensor.ha_network_center_wan"};
  private card = document.createElement("ha-card");
  // The frame scrolls in place of the card, as in the other cards: a layer a theme paints on
  // the card stays where it is while the rows move.
  private frame = document.createElement("div");
  private heading = document.createElement("h1");
  private readings = document.createElement("div");
  constructor() {
    super();
    const style = document.createElement("style");
    style.textContent = statusStyles + `
      .card-content {padding:4px 16px 12px}
      /* A state goes under its name when one line cannot hold both. */
      .card-content > div {display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:4px 12px;padding:10px 0}
      .card-content > div + div {border-top:1px solid var(--divider-color)}
      .card-content > div[role=button] {cursor:pointer}
      .summary-label {display:flex;flex-direction:column;gap:2px;min-width:0}
      .summary-label small {color:var(--secondary-text-color);font-size:var(--ha-font-size-s,12px);overflow-wrap:anywhere}
      .card-content > div[role=button]:focus-visible {outline:2px solid var(--primary-color);outline-offset:2px}
      :host([hidden]) {display:none!important}
      :host {display:block;height:100%;min-width:0;
        scrollbar-color:var(--scrollbar-thumb-color,color-mix(in srgb,var(--primary-text-color,CanvasText) 32%,transparent)) transparent}
      ha-card {height:100%;box-sizing:border-box;display:flex;flex-direction:column}
      .card-frame {flex:1 1 auto;min-height:0;overflow:auto;border-radius:inherit}
      /* The title keeps the measures of a native card header. */
      .card-header {display:block;margin-block:0;padding:var(--ha-space-5,20px) var(--ha-space-4,16px) var(--ha-space-6,24px);
        color:var(--ha-card-header-color,var(--primary-text-color));font-family:var(--ha-card-header-font-family,inherit);
        font-size:var(--ha-card-header-font-size,var(--ha-font-size-2xl,24px));font-weight:var(--ha-font-weight-normal,400);
        line-height:var(--ha-line-height-condensed,1.2);letter-spacing:-0.012em}
      .card-header + .card-content {margin-top:-8px}
    `;
    this.attachShadow({mode:"open"}).append(style, this.card);
    this.frame.className = "card-frame";
    this.heading.className = "card-header";
    this.readings.className = "card-content";
    this.frame.append(this.heading, this.readings);
    this.card.append(this.frame);
  }
  static getStubConfig() { return {}; }
  static getConfigElement() { return document.createElement("ha-network-center-editor"); }
  getGridOptions() { return {columns:6, rows:3, min_columns:3, min_rows:3}; }
  getCardSize() { return Math.ceil((this.offsetHeight || 150) / 50); }
  connectedCallback() { this.syncFeed(); }
  disconnectedCallback() { this.stopFeed(); }
  private stopFeed() {
    this.feedGeneration++;
    window.clearTimeout(this.retryTimer);
    this.retryTimer = 0;
    this.releaseFeed?.();
    this.releaseFeed = undefined;
    this.feedConnection = undefined;
    this.rootNode = undefined;
    this.feedReason = undefined;
  }
  private syncFeed() {
    const hass = this.current;
    if (!this.rootId || !this.isConnected || !hass?.connection || hass.connection === this.feedConnection) return;
    this.stopFeed();
    const generation = this.feedGeneration;
    this.feedConnection = hass.connection;
    void subscribeTopology(hass,snapshot => {
      if (generation !== this.feedGeneration) return;
      this.feedDelay = 500;
      this.rootNode = snapshot.nodes.find(n=>n.node_id === this.rootId);
      this.feedReason = this.rootNode ? undefined : "missing";
      this.render();
    }).then(release => {
      if (generation === this.feedGeneration) this.releaseFeed = release;
      else release();
    }).catch(error => {
      // A refused subscription is tried again on the same connection while the card is shown,
      // a little later each time (the integration may still be starting); a reader without
      // the right to read the network is not asked again.
      if (generation !== this.feedGeneration) return;
      const code = requestErrorCode(error);
      console.debug("[ha_network_center] Scoped summary unavailable: code=%s", code);
      // The row says why it shows no state, as long as this subscription is the one in place.
      this.rootNode = undefined;
      this.feedReason = code === "unauthorized" ? "denied" : "retrying";
      this.render();
      if (code === "unauthorized") return;
      // One retry waits at a time. The connection stays recorded until it fires, so an ordinary
      // update of Home Assistant on the same connection never asks again before the delay.
      const delay = this.feedDelay;
      this.feedDelay = Math.min(delay * 2, 30000);
      this.retryTimer = window.setTimeout(() => {
        this.retryTimer = 0;
        if (generation !== this.feedGeneration) return;
        this.feedConnection = undefined;
        this.syncFeed();
      }, delay);
    });
  }
  setConfig(config: {lan_entity?:string; wan_entity?:string; root?:string}) {
    // Checked before anything changes: a refused configuration leaves the card as it was.
    const invalid = cardConfigError(config);
    if (invalid) {
      const locale = topologyLocale(document.documentElement.lang || navigator.language);
      throw new Error(cardConfigMessage(locale.messages, invalid));
    }
    if (config.root !== this.rootId) {
      this.stopFeed();
      this.rootId = config.root;
      this.syncFeed();
    }
    // The whole configuration is kept: card-mod reads its own key from the card.
    this.config = {...config,lan_entity:config.lan_entity ?? "sensor.ha_network_center",wan_entity:config.wan_entity ?? "sensor.ha_network_center_wan"};
    this.render();
  }
  set hass(hass: SummaryHass) {
    followTopologyTimeFormat(hass.locale?.time_format);
    followTopologyTimeZone(hass);
    const previous = this.current;
    this.current = hass;
    this.syncFeed();
    if (previous?.language === hass.language && previous &&
        previous.states[this.config.lan_entity] === hass.states[this.config.lan_entity] &&
        previous.states[this.config.wan_entity] === hass.states[this.config.wan_entity] &&
        previous.formatEntityState === hass.formatEntityState) return;
    this.render();
  }
  private render() {
    if (!this.current || topologyCatalogWait(this.current.language, () => this.render())) return;
    const m = topologyLocale(this.current.language).messages;
    this.heading.textContent = m.household_summary;
    const value = (key: string, labels: Record<string,string>) => {
      const entity = this.current?.states[key];
      return entity ? this.current?.formatEntityState?.(entity) ?? labels[entity.state] ?? m.unknown : m.unknown;
    };
    const rows = [
      [m.local_network, this.config.lan_entity, m.lan_status],
      [m.internet, this.config.wan_entity, m.wan_status],
    ] as const;
    const elements = rows.map(([label, key, labels]) => {
      const row = document.createElement("div");
      const name = document.createElement("strong");
      name.textContent = label;
      if (key === this.config.lan_entity && this.rootId && label === m.local_network) {
        const state = this.rootNode?.branch?.status ?? this.rootNode?.effective_status ?? "unknown";
        name.textContent = this.rootNode?.name ?? m.branch_root;
        const statuses:Record<string,string> = {...m.statuses,...m.lan_status};
        if (this.feedReason) {
          // No state can be told: the row says why in place of a state it does not have.
          const label = document.createElement("span");
          label.className = "summary-label";
          const reason = document.createElement("small");
          reason.dataset.reason = this.feedReason;
          reason.textContent = m.summary_reasons[this.feedReason];
          label.append(name, reason);
          row.append(label, statusPill("unknown", m.unknown));
        } else row.append(name,statusPill(state,statuses[state] ?? m.unknown));
      } else {
        row.append(name, statusPill(this.current?.states[key]?.state ?? "unknown", value(key, labels)));
        // The row opens the entity it reads, as a native entity row does.
        row.tabIndex = 0;
        row.setAttribute("role", "button");
        const open = () => row.dispatchEvent(new CustomEvent("hass-more-info", {detail: {entityId: key}, bubbles: true, composed: true}));
        row.onclick = open;
        row.onkeydown = event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); } };
      }
      return row;
    });
    this.readings.replaceChildren(...elements);
  }
}
if (!customElements.get("network-center-summary-card")) {
  customElements.define("network-center-summary-card", HouseholdSummary);
  if (typeof window !== "undefined") {
    const registry = window as Window & {customCards?: Array<{type:string;name:string;description?:string;preview?:boolean;documentationURL?:string}>};
    (registry.customCards ??= []).push({type:"network-center-summary-card", get name() {
      const m = topologyLocale(document.documentElement.lang || navigator.language).messages;
      return `${m.ha_network_center} · ${m.household_summary}`;
    }, get description() {
      return topologyLocale(document.documentElement.lang || navigator.language).messages.card_descriptions.summary;
    }, preview: true, documentationURL: "https://github.com/fbonelle/ha_network_center/blob/main/docs/cards.md"});
  }
}
