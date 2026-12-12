import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const component = new URL("../../custom_components/ha_network_center/", import.meta.url);
const bundle = readFileSync(new URL("frontend/ha_network_center.js", component), "utf8");
const { locale, format, bundles } = runInNewContext(
  bundle + "\n({ locale: topologyLocale, format: formatTopologyMessage, bundles: topologyLanguages });",
  { HTMLElement: class {}, customElements: { get() {}, define() {} } },
);
const translations = (file) => JSON.parse(readFileSync(new URL(file, component), "utf8"));

function messageSignatures(messages, prefix = "") {
  return Object.entries(messages).flatMap(([key, value]) => {
    const name = prefix + key;
    if (typeof value !== "string") return messageSignatures(value, name + ".");
    const placeholders = (value.match(/\{[a-z_]+\}/g) ?? []).sort();
    return [name + " " + placeholders.join(" ")];
  }).sort();
}

test("uses Home Assistant language variants and falls back to English", () => {
  assert.equal(locale("fr").messages.next_step, "Suivant");
  assert.equal(locale("fr_CA").language, "fr-CA");
  assert.equal(locale("fr-CA").messages.ha_network_center, "Centre réseau");
  assert.equal(locale("en-GB").language, "en-GB");
  assert.equal(locale("es-419").messages.ha_network_center, "Centro de red");
  assert.equal(locale("it").messages.ha_network_center, "Centro di rete");
  assert.equal(locale("de-CH").messages.ha_network_center, "Netzwerkzentrale");
  assert.equal(locale("ca").messages.ha_network_center, "Centre de xarxa");
  assert.equal(locale("nl-BE").messages.ha_network_center, "Netwerkcentrum");
  for (const language of ["pt-BR", "franken", "invalid language", "toString", undefined]) {
    assert.equal(locale(language).language, "en");
    assert.equal(locale(language).messages.ha_network_center, "Network Center");
  }
});

test("formats named placeholders and counts for the selected locale", () => {
  const french = locale("fr-CA");
  const summary = format(french.messages.import_summary, french.language, { added: 1234, updated: 2, removed: 0 });
  assert.equal(summary, `${(1234).toLocaleString("fr-CA")} ajout(s), 2 modification(s), 0 suppression(s).`);
  const name = "Synthetic {count}";
  assert.equal(format(french.messages.expand_device, french.language, { name }), "Déplier " + name);
});

test("keeps locale keys and named placeholders aligned across the frontend and native HA catalogs", () => {
  const signatures = ({ hidden_devices, ...messages }) => messageSignatures(messages);
  const source = signatures(bundles.get("en"));
  const english = translations("translations/en.json");
  for (const [language, messages] of bundles) {
    assert.deepEqual(signatures(messages), source, language);
    assert.deepEqual(messageSignatures(translations(`translations/${language}.json`)),
      messageSignatures(english), language);
    assert.ok(messages.hidden_devices.other);
    for (const form of Object.values(messages.hidden_devices)) assert.deepEqual(form.match(/\{[a-z_]+\}/g), ["{count}"]);
  }
  // Custom integrations ship finished translations only: no strings.json source catalog.
  assert.ok(!existsSync(new URL("../../custom_components/ha_network_center/strings.json", import.meta.url)));
});

test("every merge conflict and nested alert setting has a standalone label in all seven languages", () => {
  const present = runInNewContext(bundle+"\nmergePresentation", {HTMLElement:class {}, customElements:{get(){},define(){}}});
  const schema = readFileSync(new URL("transfer.py", component),"utf8").split("NODE_FIELDS = vol.Schema({")[1].split("\n})")[0];
  const excluded = new Set(["node_id","yaml_key","name","label_ids","inventory_entities","mac_addresses","service_entities"]);
  const fields = [...schema.matchAll(/vol\.(?:Optional|Required)\("([^"]+)"\)/g)].map(match=>match[1]).filter(key=>!excluded.has(key));
  assert.ok(fields.includes("absence_alert_minutes") && fields.includes("inventory_tracker"));
  const delays = {ca:"Temps d’espera per a l’alerta d’absència (minuts)",de:"Wartezeit bis zum Abwesenheitsalarm (Minuten)",
    en:"Absence alert delay (minutes)",es:"Tiempo de espera para la alerta de ausencia (minutos)",
    fr:"Délai d’alerte d’absence (minutes)",it:"Ritardo dell’avviso di assenza (minuti)",nl:"Wachttijd voor afwezigheidsmelding (minuten)"};
  for (const [language,expected] of Object.entries(delays)) {
    const {fields:labels,ruleFields,value} = present(language,locale(language).messages);
    for (const field of [...fields,"device_alert_rule","network_alert_rule"]) {
      assert.ok(labels[field]?.trim() && labels[field]!==field, language+" "+field);
    }
    for (const key of ["minutes","quiet_start","quiet_end","target","connected","digest","recovery"]) {
      assert.ok(ruleFields[key]?.trim() && ruleFields[key]!==key, language+" "+key);
    }
    assert.equal(labels.absence_alert_minutes,expected);
    assert.equal(ruleFields.minutes,expected);
    assert.equal(value("device_alert_rule",{minutes:1440}),expected+" · "+(1440).toLocaleString(language));
    assert.equal(value("link","wired"),translations("translations/"+language+".json").selector.node.options.wired);
    assert.notEqual(value("digest",true),"true");
    assert.notEqual(value("digest",false),"false");
  }
});
