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
  description_placeholders?: Record<string,string>;
}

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

// The same native options flow serves Repairs, HA settings and this dialog. The panel
// renders the flow's own schema with Home Assistant's form in the shared dialog shell;
// closing an unfinished form cancels its flow.
class PanelOptions {
  private shell = new DialogShell("panel-options", "");
  private form = document.createElement("ha-form");
  // `opened` is the step as it was first shown, to know whether something was typed since.
  private session?: {hass: TopologyHass; path?: string; data: Record<string,unknown>; opened?: string; changed?: () => void};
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

  // `first` answers the flow's first step at once (the alert rule to edit, for instance);
  // `saved` runs once the flow has stored its entry; `known` fills in the fields of that name.
  async open(hass: TopologyHass, target: string, title: string, m:TopologyMessages,
    first?: Record<string,unknown>, saved?: () => void, known: Record<string,unknown> = {}) {
    if (this.shell.open) return;
    const session: NonNullable<PanelOptions["session"]> = {hass,data:{}};
    this.session = session;
    const icon = ({wan:"mdi:web",observer:"mdi:eye-outline",alert_rules:"mdi:bell-outline"} as Record<string,string>)[target] ?? "mdi:pencil-outline";
    this.shell.dialog.querySelector(".nc-dialog-close")?.setAttribute("aria-label", m.record.close);
    this.shell.setHeader({icon,title});
    this.shell.clearBanner();
    this.shell.draft = {changed: () => this.session?.opened !== undefined && typedValues(this.session.data) !== this.session.opened, words: () => m.record};
    this.effect.clear();
    this.form.hidden = true;
    this.shell.body.replaceChildren(document.createTextNode(m.loading), this.form);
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
      const id = await hass.callWS<string>({type:"ha_network_center/open_equipment_options",target});
      const path = "config/config_entries/options/flow/" + encodeURIComponent(id);
      if (this.session !== session) { await this.abort(hass,path); return; }
      session.path = path;
      let flow = await hass.callApi<PanelFlow>("GET",path);
      if (this.session !== session) return;
      if (first && flow.type === "form") {
        flow = await hass.callApi<PanelFlow>("POST",path,first);
        if (this.session !== session) return;
      }
      if (flow.type !== "form") throw new Error();
      // A field inside a section is translated under that section; a section by its name.
      const prefix = (path?: string[]) => "component.ha_network_center.options.step." + flow.step_id
        + (path?.length ? ".sections." + path[0] : "");
      const label = (field:OptionField, _data?:unknown, options?:{path?:string[]}) => field.type === "expandable"
        ? localize(prefix([field.name]) + ".name") || field.name
        : localize(prefix(options?.path) + ".data." + field.name) || field.name;
      const description = document.createElement("p");
      description.className = "nc-field-help nc-step-description";
      // The step's own description, with its placeholders, above the fields: what a refusal names is said there.
      const describe = () => {
        description.textContent = fillText(localize(prefix() + ".description") || "", flow.description_placeholders ?? {});
        description.hidden = !description.textContent;
      };
      const save: ShellAction = {label:m.supervision_save,kind:"primary",onClick:()=>void submit()};
      const renderForm = () => {
        save.label = flow.step_id === "alert_rules" ? m.next_step : m.supervision_save;
        const translate = (fields:OptionField[]):OptionField[] => fields.map(field=>{
          if (field.schema) return {...field, schema:translate(field.schema)};
          const select = field.selector?.select;
          if (!select?.translation_key) return field;
          const options = select.options.map(option => typeof option === "string" ? {value:option,
            label:localize("component.ha_network_center.selector." + select.translation_key + ".options." + option) || option} : option);
          return {...field, selector:{select:{...select,options}}};
        });
        const schema = translate(flow.data_schema);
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
        session.data = initial(schema);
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
          const shown = settingEffectFields.filter(name => names.has(name));
          // A delay is typed as a duration (days, hours, minutes, seconds) and asked about in seconds, as it is kept.
          const kept = (value:unknown) => value && typeof value === "object" && !Array.isArray(value) ? typedDurationSeconds(value as Record<string,unknown>) : value;
          return {name: flat.name, values: Object.fromEntries(shown.map(name => [name, kept(flat[name]) ?? null]))};
        };
        const opened = presence(session.data).values;
        session.changed = flow.step_id !== "node" || /^[a-z_]+$/.test(target) ? undefined : () => {
          const now = presence(session.data);
          if (JSON.stringify(now.values) === JSON.stringify(opened)) { this.effect.clear(); return; }
          this.effect.ask(hass, m, target, now.values, {name: typeof now.name === "string" && now.name ? now.name : title,
            sourceChanged: now.values.state_entity !== opened.state_entity});
        };
        this.effect.clear();
        // A field without a description gets no helper at all: an empty one still reserves its line.
        const helper = (field:OptionField, options?:{path?:string[]}) =>
          localize(prefix(options?.path) + ".data_description." + field.name) || undefined;
        describe();
        Object.assign(this.form,{hass,schema,data:session.data,computeLabel:label,computeHelper:helper});
        this.shell.setActions([close,save]);
      };
      const submit = async () => {
        this.setBusy(true);
        this.shell.clearBanner();
        try {
          const result = await hass.callApi!<PanelFlow>("POST",path,session.data);
          if (this.session !== session) return;
          if (result.type === "create_entry") {
            console.info("[ha_network_center] Saved an options form from the panel: step=%s", flow.step_id);
            session.path = undefined;
            this.setBusy(false);
            this.close();
            saved?.();
          } else if (result.type === "form" && result.step_id !== flow.step_id) {
            flow = result;
            renderForm();
          } else {
            flow.description_placeholders = result.description_placeholders;
            describe();
            const errors = Object.entries(result.errors ?? {}).map(([field,code])=>{
              const reason = localize("component.ha_network_center.options.error."+code) || m.setting_save_failed;
              return field === "base" ? reason : label({name:field}) + " · " + reason;
            });
            console.info("[ha_network_center] Options form refused: errors=%d", errors.length);
            this.shell.showBanner("warning", m.setting_save_failed, errors.join(" · "));
            if (result.type === "abort") { session.path = undefined; this.shell.setActions([close]); }
          }
        } catch (error) {
          if (this.session === session) {
            console.warn("[ha_network_center] Options form request failed: code=%s", requestErrorCode(error));
            this.shell.showBanner("critical", m.record.failed_title, m.setting_save_failed);
          }
        } finally { if (this.session === session) this.setBusy(false); }
      };
      renderForm();
      this.shell.body.replaceChildren(description, this.form);
      this.form.hidden = false;
    } catch (error) {
      if (this.session === session) {
        console.warn("[ha_network_center] Options form could not open: code=%s", requestErrorCode(error));
        this.shell.body.replaceChildren();
        this.shell.showBanner("critical", m.settings_open_failed, "");
      }
    }
  }
}
