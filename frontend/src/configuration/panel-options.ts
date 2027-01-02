async function loadTopologyForm() {
  if (customElements.get("ha-form")) return;
  // The dashboard loads native form controls on demand.
  type EditorHost = { getConfigElement?: () => Promise<HTMLElement> };
  const host = window as Window & {
    loadCardHelpers?: () => Promise<{
      createCardElement: (config: object) => HTMLElement;
    }>;
  };
  const helpers = await host.loadCardHelpers?.();
  if (helpers) {
    const card = await helpers.createCardElement({ type: "entities", entities: [] });
    await (card.constructor as EditorHost).getConfigElement?.();
  }
}

interface OptionField {
  name: string;
  type?: string;
  default?: unknown;
  description?: {suggested_value?: unknown};
  selector?: {select?: {translation_key?: string; options: (string | {value:string; label:string})[]}};
  /** A section of the form (`expandable`): its own fields, folded unless `expanded`. */
  schema?: OptionField[];
  expanded?: boolean;
}
interface PanelFlow {
  type: string;
  step_id: string;
  data_schema: OptionField[];
  errors?: Record<string,string>;
  /** Why a flow ended without saving anything. */
  reason?: string;
  description_placeholders?: Record<string,string>;
}
/** A field of a form with where it stands: the names of its section, when it is in one, and its own. */
interface PlacedField { field: OptionField; path: string[] }

/**
 * The values of a form as text, for comparison: a field emptied is a field never filled, and a
 * duration is its seconds, whatever the parts Home Assistant's field writes it with.
 */
function typedValues(data: unknown): string {
  const plain = (value: unknown): unknown => {
    if (value === null || value === "" || (Array.isArray(value) && !value.length)) return undefined;
    if (Array.isArray(value)) return value.map(plain);
    if (typeof value !== "object" || value === undefined) return value;
    const entries = Object.entries(value).filter(([, inner]) => plain(inner) !== undefined).sort(([a], [b]) => a < b ? -1 : 1);
    if (entries.length && entries.every(([key]) => ["days","hours","minutes","seconds","milliseconds"].includes(key))) {
      return typedDurationSeconds(value as Record<string, unknown>);
    }
    return entries.length ? Object.fromEntries(entries.map(([key, inner]) => [key, plain(inner)])) : undefined;
  };
  return JSON.stringify(plain(data)) ?? "";
}

/** The fields of a form in the order they are read, those of the sections included. */
function placedFields(schema: OptionField[], path: string[] = []): PlacedField[] {
  return schema.flatMap(field => field.schema ? placedFields(field.schema, [...path, field.name]) : [{field, path: [...path, field.name]}]);
}

/** The first control an element draws, in its own shadow or in those of what it draws. */
function firstControl(element: Element): HTMLElement | undefined {
  for (const inner of (element.shadowRoot ?? element).querySelectorAll<HTMLElement>("*")) {
    const control = inner.matches(focusableControls) ? inner : inner.shadowRoot ? firstControl(inner) : undefined;
    if (control?.getClientRects().length) return control;
  }
  return undefined;
}

/** What the values of a form hold at a place. */
function valueAt(data: unknown, path: string[]): unknown {
  return path.reduce<unknown>((value, name) => (value as Record<string, unknown> | undefined)?.[name], data);
}

/**
 * What a form is refused for, in the order it is read: each with the place of its field, none for
 * the form as a whole.
 *
 * The form's own checks name a field, and its section too for Home Assistant's own pages, which
 * show nothing inside a section. What Home Assistant refuses before the form reads it (a value out
 * of its bounds) comes as sentences of its own in English, which only say where: `reason` then
 * gets "invalid_value".
 */
function formRefusals(schema: OptionField[], errors: Record<string, string | string[]>): {path: string[]; code: string}[] {
  const places = placedFields(schema).map(item => item.path), found: {path: string[]; code: string}[] = [];
  const add = (path: string[], code: string) => { if (!found.some(item => item.path.join() === path.join())) found.push({path, code}); };
  for (const [name, said] of Object.entries(errors)) {
    if (Array.isArray(said)) {
      for (const sentence of said) {
        const text = String(sentence);
        add(places.find(path => text.includes("'" + path.join(".") + "'") || text.includes(path.map(name => "['" + name + "']").join(""))) ?? [], "invalid_value");
      }
      continue;
    }
    const path = places.find(path => path.at(-1) === name);
    if (path) add(path, /^[a-z0-9_]+$/.test(said) ? said : "invalid_value");
    // A section repeats what one of its fields is refused for.
    else if (!schema.some(field => field.schema && field.name === name)) add([], said);
  }
  const rank = (path: string[]) => path.length ? places.findIndex(place => place.join() === path.join()) : -1;
  return found.sort((a, b) => rank(a.path) - rank(b.path));
}

// The same native options flow serves Repairs, HA settings and this dialog. The panel
// renders the flow's own schema with Home Assistant's form in the shared dialog shell;
// closing an unfinished form cancels its flow.
class PanelOptions {
  private shell = new DialogShell("panel-options", "");
  private form = document.createElement("ha-form");
  // `opened` is the step as it was first shown, to know whether something was typed since, and
  // `answered` the answers that led to it, given again when the form has to be read anew.
  private session?: {hass: TopologyHass; path?: string; data: Record<string,unknown>; start: Record<string,unknown>; opened?: string;
    answered: Record<string,unknown>[]; changed?: () => void};
  private effect = new SettingEffect(this.shell);

  constructor() {
    this.form.addEventListener("value-changed", event=>{
      if (!this.session) return;
      this.session.data = (event as CustomEvent).detail.value;
      this.session.changed?.();
    });
    this.shell.onClosed = () => this.finish();
  }

  get dialog() { return this.shell.dialog; }

  close() {
    this.finish();
    if (this.shell.open) this.shell.dialog.close();
  }

  private finish() {
    const session = this.session;
    this.session = undefined;
    this.effect.clear();
    if (session?.path) void this.abort(session.hass,session.path);
  }

  private async abort(hass: TopologyHass, path:string) {
    try { await hass.callApi?.("DELETE",path); } catch { console.debug("[ha_network_center] Options flow already closed"); }
  }

  private setBusy(busy: boolean) {
    this.form.inert = busy;
    this.shell.setBusy(busy);
  }

  /**
   * What Home Assistant's form draws, once it is there: it loads the element of each kind of field
   * the first time a form needs one, so a form just opened is not drawn whole at once. Given up
   * after two seconds, or once the window closed.
   */
  private async drawn<T>(find: () => T | null | undefined): Promise<T | undefined> {
    for (let attempt = 0; attempt < 40 && this.shell.open; attempt++) {
      const found = find();
      if (found) return found;
      await new Promise(resolve => window.setTimeout(resolve, 50));
    }
    console.debug("[ha_network_center] Options form field not drawn");
    return undefined;
  }

  /**
   * Unfolds the section of a field and gives the field the focus. Home Assistant's form keeps, on
   * each element it draws, the part of the schema it draws it for.
   */
  private async reveal(path: string[], form: HTMLElement = this.form): Promise<void> {
    type Drawn = HTMLElement & {schema?: OptionField; updateComplete?: Promise<unknown>; expanded?: boolean};
    const [name, ...inner] = path;
    await (form as Drawn).updateComplete;
    const field = await this.drawn(() => [...form.shadowRoot?.querySelectorAll<Drawn>("*") ?? []].find(element => element.schema?.name === name));
    if (!field) return;
    await field.updateComplete;
    if (!inner.length) {
      const control = await this.drawn(() => firstControl(field));
      field.scrollIntoView({block: "center"});
      field.focus();
      await field.updateComplete;
      // A field that holds several values, or a switch, does not take the focus by itself.
      if (!field.matches(":focus-within")) control?.focus({preventScroll: true});
      return;
    }
    const nested = await this.drawn(() => field.shadowRoot?.querySelector<HTMLElement>("ha-form"));
    const panel = field.shadowRoot?.querySelector<Drawn>("ha-expansion-panel");
    if (panel && !panel.expanded) { panel.expanded = true; await panel.updateComplete; }
    if (nested) await this.reveal(inner, nested);
  }

  // `first` answers the flow's first step at once (the alert rule to edit, for instance);
  // `saved` runs once the flow has stored its entry; `known` fills in the fields of that name;
  // `shown` says under the title whom the form concerns, and which of its fields it opens on.
  async open(hass: TopologyHass, target: string, title: string, m:TopologyMessages,
    first?: Record<string,unknown>, saved?: () => void, known: Record<string,unknown> = {}, shown: {subtitle?: string; field?: string} = {}) {
    if (this.shell.open) return;
    const session: NonNullable<PanelOptions["session"]> = {hass,data:{},start:{},answered:first ? [first] : []};
    this.session = session;
    const icon = ({wan:"mdi:web",observer:"mdi:eye-outline",alert_rules:"mdi:bell-outline"} as Record<string,string>)[target] ?? "mdi:pencil-outline";
    this.shell.dialog.querySelector(".nc-dialog-close")?.setAttribute("aria-label", m.record.close);
    this.shell.setHeader({icon,title,subtitle:shown.subtitle});
    this.shell.setSaveMode("staged", "");
    this.shell.clearBanner();
    this.shell.draft = {changed: () => this.session?.opened !== undefined && typedValues(this.session.data) !== this.session.opened, words: () => m.record};
    this.effect.clear();
    this.shell.body.replaceChildren(document.createTextNode(m.loading));
    const close: ShellAction = {label:m.placement.close,kind:"secondary",onClick:()=>this.shell.requestClose()};
    this.shell.setActions([close]);
    this.setBusy(false);
    this.shell.show(this.shell.dialog.parentNode ?? document.body);
    try {
      if (!hass.callApi) throw new Error();
      const translations = async (category:string) => {
        const response = await hass.callWS<{resources:Record<string,string>}>({
          type:"frontend/get_translations",language:hass.language,category,integration:["ha_network_center"],
        });
        return response.resources;
      };
      const [options,selectors] = await Promise.all([translations("options"),translations("selector"),loadTopologyForm()]);
      const localize = (key:string) => options[key] ?? selectors[key] ?? hass.localize?.(key);
      if (!customElements.get("ha-form")) throw new Error();
      if (this.session !== session) return;
      // Opens the flow and answers again the steps that lead to the form; null when this window was left meanwhile.
      const start = async (): Promise<PanelFlow | null> => {
        const id = await hass.callWS<string>({type:"ha_network_center/open_equipment_options",target,...(hass.language ? {language:hass.language} : {})});
        const path = "config/config_entries/options/flow/" + encodeURIComponent(id);
        if (this.session !== session) { await this.abort(hass,path); return null; }
        session.path = path;
        let flow = await hass.callApi!<PanelFlow>("GET",path);
        for (const answer of session.answered) {
          if (this.session !== session) return null;
          if (flow.type === "form") flow = await hass.callApi!<PanelFlow>("POST",path,answer);
        }
        if (this.session !== session) return null;
        if (flow.type !== "form") throw new Error();
        return flow;
      };
      const opened = await start();
      if (!opened) return;
      let flow = opened, schema: OptionField[] = [];
      // What each field was refused for, told under it until the next answer.
      let refused: {path: string[]; reason: string}[] = [];
      // A field inside a section is translated under that section; a section by its name.
      const prefix = (path?: string[]) => "component.ha_network_center.options.step." + flow.step_id
        + (path?.length ? ".sections." + path[0] : "");
      const label = (field:OptionField, _data?:unknown, options?:{path?:string[]}) => field.type === "expandable"
        ? localize(prefix([field.name]) + ".name") || field.name
        : localize(prefix(options?.path) + ".data." + field.name) || field.name;
      // A field named from outside its form: its section first.
      const placed = ({field, path}: PlacedField) => [...path.length > 1 ? [localize(prefix(path) + ".name") || path[0]] : [], label(field, undefined, {path: path.slice(0, -1)})].join(" › ");
      const description = document.createElement("p");
      description.className = "nc-field-help nc-step-description";
      const filled = (key:string) => fillText(localize(key) || "", flow.description_placeholders ?? {});
      // The step's own description, with its placeholders, above the fields: what a refusal names is said there.
      const describe = () => {
        description.textContent = filled(prefix() + ".description");
        description.hidden = !description.textContent;
      };
      const save: ShellAction = {label:m.supervision_save,kind:"primary",onClick:()=>void submit()};
      // The value of a field as its form shows it.
      const read = (field:OptionField, value:unknown):string => {
        if (value === undefined || value === null || value === "" || Array.isArray(value) && !value.length) return m.record.value_empty;
        if (Array.isArray(value)) return value.map(item => read(field, item)).join(", ");
        if (typeof value === "boolean") return hass.localize?.(value ? "ui.common.yes" : "ui.common.no") || String(value);
        if (typeof value === "object") return durationText(hass.language, typedDurationSeconds(value as Record<string,unknown>), {exact: true});
        const option = field.selector?.select?.options.find(item => typeof item === "object" && item.value === value);
        if (typeof option === "object") return option.label;
        const named = hass as unknown as {areas?: Record<string,{name?:string}>; devices?: Record<string,{name_by_user?:string; name?:string}>};
        const device = named.devices?.[String(value)];
        return String(hass.states?.[String(value)]?.attributes?.friendly_name ?? named.areas?.[String(value)]?.name ?? device?.name_by_user ?? device?.name ?? value);
      };
      const draw = () => {
        // A field without a description gets no helper at all: an empty one still reserves its line.
        const helper = (field:OptionField, options?:{path?:string[]}) => {
          if (field.type === "expandable") return filled(prefix([field.name]) + ".description") || undefined;
          const at = [...options?.path ?? [], field.name].join();
          const reason = refused.find(item => item.path.join() === at)?.reason;
          return [reason, filled(prefix(options?.path) + ".data_description." + field.name)].filter(Boolean).join(" ") || undefined;
        };
        // A schema of its own each time: the form of a section is drawn again only with another one.
        const fresh = (fields:OptionField[]):OptionField[] => fields.map(field => field.schema ? {...field, schema: fresh(field.schema)} : {...field});
        Object.assign(this.form,{hass,schema:fresh(schema),data:session.data,computeLabel:label,computeHelper:helper});
      };
      // `answers` are those of a form read anew: what was typed in the former one.
      const renderForm = (answers: {item: PlacedField; value: unknown; was: unknown}[] = []) => {
        save.label = flow.step_id === "alert_rules" ? m.next_step : m.supervision_save;
        this.shell.setSaveMode("staged", save.label === m.supervision_save ? m.settings.save_staged : "");
        const translate = (fields:OptionField[]):OptionField[] => fields.map(field=>{
          if (field.schema) return {...field, schema:translate(field.schema)};
          const select = field.selector?.select;
          if (!select?.translation_key) return field;
          const options = select.options.map(option => typeof option === "string" ? {value:option,
            label:localize("component.ha_network_center.selector." + select.translation_key + ".options." + option) || option} : option);
          return {...field, selector:{select:{...select,options}}};
        });
        schema = translate(flow.data_schema);
        refused = [];
        // The starting values, nested by section as the flow expects them back.
        const initial = (fields:OptionField[]) => {
          const data:Record<string,unknown> = {};
          for (const field of fields) {
            if (field.schema) { data[field.name] = initial(field.schema); continue; }
            const value = known[field.name] ?? field.description?.suggested_value ?? field.default;
            if (value !== undefined && value !== null) data[field.name] = value;
          }
          return data;
        };
        session.data = session.start = initial(schema);
        session.opened = typedValues(session.data);
        // The form of an existing equipment says, before it is saved, what a changed way of
        // reading its presence will do: asked with the fields the form shows, emptied ones included.
        const presence = (data:Record<string,unknown>) => {
          const flat:Record<string,unknown> = {};
          const names = new Set<string>();
          for (const field of schema) {
            for (const inner of field.schema ?? [field]) names.add(inner.name);
            Object.assign(flat, field.schema ? data[field.name] as Record<string,unknown> | undefined : {[field.name]: data[field.name]});
          }
          const asked = settingEffectFields.filter(name => names.has(name));
          // A delay is typed as a duration (days, hours, minutes, seconds) and asked about in seconds, as it is kept.
          const kept = (value:unknown) => value && typeof value === "object" && !Array.isArray(value) ? typedDurationSeconds(value as Record<string,unknown>) : value;
          return {name: flat.name, values: Object.fromEntries(asked.map(name => [name, kept(flat[name]) ?? null]))};
        };
        const opened = presence(session.data).values;
        session.changed = flow.step_id !== "node" || /^[a-z_]+$/.test(target) ? undefined : () => {
          const now = presence(session.data);
          if (JSON.stringify(now.values) === JSON.stringify(opened)) { this.effect.clear(); return; }
          this.effect.ask(hass, m, target, now.values, {name: typeof now.name === "string" && now.name ? now.name : title,
            sourceChanged: now.values.state_entity !== opened.state_entity});
        };
        this.effect.clear();
        // What was typed in the former form is put back; what changed on both sides, or is no longer asked, is told.
        const fields = placedFields(schema), told: {label: string; path: string[]}[] = [];
        for (const {item, value, was} of answers) {
          const now = fields.find(other => other.field.name === item.field.name);
          if (!now) { told.push({path: [], label: fillText(m.record.answer_left_out, {field: placed(item), value: read(item.field, value)})}); continue; }
          const holds = valueAt(session.data, now.path);
          if (typedValues(holds) !== typedValues(was) && typedValues(holds) !== typedValues(value)) {
            told.push({path: now.path, label: fillText(m.record.value_in_force, {field: placed(now), value: read(now.field, holds)})});
          }
          const put = (data:Record<string,unknown>, [name, ...inner]:string[]):Record<string,unknown> =>
            ({...data, [name]: inner.length ? put(data[name] as Record<string,unknown> ?? {}, inner) : value});
          session.data = put(session.data, now.path);
        }
        if (told.length) {
          this.shell.showBanner("warning", m.record.both_changed_title, told.some(item => item.path.length) ? m.record.both_changed_text : "",
            ...told.map(({label, path}) => ({label, onClick: () => { if (path.length) void this.reveal(path); }})));
        }
        describe();
        draw();
        this.shell.setActions([close,save]);
        session.changed?.();
      };
      // The flow ended without saving: what was typed stays in view, and the form can be read anew with it or without it.
      const ended = (reason?: string, placeholders?: Record<string,string>) => {
        session.path = undefined;
        this.shell.setActions([close]);
        if (reason !== "configuration_changed") {
          this.shell.showBanner("warning", m.setting_save_failed, fillText((reason && localize("component.ha_network_center.options.abort." + reason)) || "", placeholders ?? {}));
          return;
        }
        this.shell.showBanner("warning", m.record.meanwhile_title, m.record.meanwhile_text,
          {label: m.record.reload_with_answers, onClick: () => void reload(true)}, {label: m.record.reload_without_answers, onClick: () => void reload(false)});
        this.shell.focusBanner();
      };
      const reload = async (keep: boolean) => {
        const before = session.start, typed = session.data, step = flow.step_id;
        const answers = keep ? placedFields(schema).map(item => ({item, value: valueAt(typed, item.path), was: valueAt(before, item.path)}))
          .filter(({value, was}) => typedValues(value) !== typedValues(was)) : [];
        this.setBusy(true);
        try {
          const anew = await start();
          if (!anew) return;
          flow = anew;
          this.shell.clearBanner();
          renderForm(flow.step_id === step ? answers : []);
          console.info("[ha_network_center] Options form read anew: answers kept=%d", answers.length);
        } catch (error) {
          if (this.session !== session) return;
          const code = requestErrorCode(error), gone = code === "unknown_node" || code === "settings_unavailable";
          console.warn("[ha_network_center] Options form could not be read anew: code=%s", code);
          this.shell.showBanner(gone ? "warning" : "critical", gone ? m.record.meanwhile_title : m.settings_open_failed, gone ? m.record.settings_gone : m.record.meanwhile_text,
            ...gone ? [] : [{label: m.record.reload_with_answers, onClick: () => void reload(true)}, {label: m.record.reload_without_answers, onClick: () => void reload(false)}]);
        } finally { if (this.session === session) this.setBusy(false); }
      };
      // Each refused field is named with its section, leads to its place and says why under it; the first one takes the focus.
      const refuse = (errors: Record<string, string | string[]>) => {
        const found = formRefusals(schema, errors).map(({path, code}) => ({path, reason: localize("component.ha_network_center.options.error." + code) || m.setting_save_failed}));
        refused = found.filter(item => item.path.length);
        console.info("[ha_network_center] Options form refused: errors=%d", found.length);
        const fields = placedFields(schema);
        this.shell.showBanner("warning", m.setting_save_failed, found.filter(item => !item.path.length).map(item => item.reason).join(" · "),
          ...refused.map(({path, reason}) => ({label: placed(fields.find(item => item.path.join() === path.join())!) + " · " + reason, onClick: () => void this.reveal(path)})));
        draw();
        if (refused.length) return this.reveal(refused[0].path);
      };
      const submit = async () => {
        this.setBusy(true);
        this.shell.clearBanner();
        // What the form does once it is free again: a field takes the focus only then.
        let after: (() => unknown) | undefined;
        try {
          const result = await hass.callApi!<PanelFlow>("POST",session.path!,session.data);
          if (this.session !== session) return;
          if (result.type === "create_entry") {
            console.info("[ha_network_center] Saved an options form from the panel: step=%s", flow.step_id);
            session.path = undefined;
            this.setBusy(false);
            this.close();
            saved?.();
          } else if (result.type === "form" && result.step_id !== flow.step_id) {
            session.answered.push(session.data);
            flow = result;
            renderForm();
          } else if (result.type === "form") {
            flow.description_placeholders = result.description_placeholders;
            describe();
            after = () => refuse(result.errors ?? {});
          } else {
            console.info("[ha_network_center] Options flow ended without saving: changed meanwhile=%s", result.reason === "configuration_changed");
            after = () => ended(result.reason, result.description_placeholders);
          }
        } catch (error) {
          if (this.session === session) {
            // What Home Assistant refuses before the form reads it: a value out of its bounds.
            const errors = (error as {body?: {errors?: Record<string,string|string[]>}} | undefined)?.body?.errors;
            if (errors && typeof errors === "object") after = () => refuse(Object.fromEntries(Object.entries(errors).map(([name, said]) => [name, Array.isArray(said) ? said : name === "base" ? [String(said)] : "invalid_value"])));
            else {
              console.warn("[ha_network_center] Options form request failed: code=%s", requestErrorCode(error));
              this.shell.showBanner("critical", m.record.failed_title, m.setting_save_failed);
            }
          }
        } finally { if (this.session === session) this.setBusy(false); }
        if (this.session === session) await after?.();
      };
      renderForm();
      this.shell.body.replaceChildren(description, this.form);
      const field = placedFields(schema).find(item => item.field.name === shown.field);
      if (field) await this.reveal(field.path);
    } catch (error) {
      if (this.session === session) {
        console.warn("[ha_network_center] Options form could not open: code=%s", requestErrorCode(error));
        this.shell.body.replaceChildren();
        this.shell.showBanner("critical", m.settings_open_failed, "");
      }
    }
  }
}
