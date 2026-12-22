import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { bundle, bundleAlone, catalogs } from "./bundle-source.mjs";

const component = new URL("../../custom_components/ha_network_center/", import.meta.url);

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

test("delivers English with the bundle and each other language as its own script", () => {
  const context = { HTMLElement: class {}, customElements: { get() {}, define() {} } };
  const alone = runInNewContext(bundleAlone + "\n({ locale: topologyLocale, pending: topologyCatalogPending, languages: topologyLanguages, forms: mergeFormCatalogs });", context);
  assert.deepEqual([...alone.languages.keys()], ["en"], "the bundle carries English only");
  assert.deepEqual(Object.keys(alone.forms), ["en"]);
  assert.equal(alone.locale("fr").messages.ha_network_center, "Network Center", "English serves until a language has arrived");
  assert.equal(alone.locale("fr").language, "en");
  assert.equal(alone.pending("fr"), undefined, "without a document there is nothing to wait for");
  assert.deepEqual(Object.keys(catalogs), ["ca", "de", "es", "fr", "it", "nl"]);
  // A language script registers its messages and the names of the native form, and nothing else.
  runInNewContext(catalogs.fr, context);
  assert.deepEqual([...alone.languages.keys()], ["en", "fr"]);
  assert.equal(alone.locale("fr-CA").messages.ha_network_center, "Centre réseau");
  assert.deepEqual(Object.keys(alone.forms), ["en", "fr"]);
  // One more language would add some 200 kB: the budget proves the bundle carries English alone.
  assert.ok(bundleAlone.length < 900_000, "the bundle must stay under 900 kB without the other languages: " + bundleAlone.length);
});

test("the button that unfolds a list names the device when there is one, in the seven languages", () => {
  const context = { HTMLElement: class {}, customElements: { get() {}, define() {} } };
  const { view, locale: read } = runInNewContext(bundle + "\n({ view: LanTopologyView, locale: topologyLocale });", context);
  for (const script of Object.values(catalogs)) runInNewContext(script, context);
  const expected = {
    en: ["Show the device", "Show the 3"], fr: ["Voir l’équipement", "Voir les 3"], es: ["Ver el equipo", "Ver los 3"],
    it: ["Mostra il dispositivo", "Mostra i 3"], de: ["Das Gerät anzeigen", "Die 3 anzeigen"],
    ca: ["Mostra l’equip", "Mostra els 3"], nl: ["Toon het apparaat", "Toon de 3"],
  };
  for (const [language, [one, several]] of Object.entries(expected)) {
    const found = read(language);
    assert.equal(found.language, language);
    const words = found.messages.workshop;
    // As Administration → To do writes it: the panel's own plural, on the number of devices listed.
    const label = count => view.prototype.plural.call({ locale: found }, words.show_list_one, words.show_list_other, count);
    assert.equal(label(1), one, language);
    assert.equal(label(3), several, language);
    assert.ok(!/\d/.test(label(1)), language + ": one device is named, never counted");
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

test("French quotation marks hold their words with a narrow no-break space", () => {
  // An ordinary space lets « or » begin or end a line alone, away from the name it quotes.
  const french = [JSON.stringify(locale("fr").messages), readFileSync(new URL("translations/fr.json", component), "utf8")];
  for (const text of french) {
    assert.doesNotMatch(text, /« | »/, "an ordinary space beside a French quotation mark");
  }
});

test("follows the 12 or 24 hours of the Home Assistant profile and tells moments near today", () => {
  const time = runInNewContext(bundle + `
    ({follow: followTopologyTimeFormat, moment: formatTopologyMoment, near: formatTopologyNearMoment, options: timeOptions});`,
    { HTMLElement: class {}, customElements: { get() {}, define() {} }, console: { debug() {} } });
  const evening = new Date(); evening.setHours(21, 5, 0, 0);
  time.follow("12");
  assert.match(time.moment("fr", evening.getTime()), /9:05\sPM/, "12 hours whatever the language");
  assert.equal(time.options({day: "numeric"}).hour12, true);
  time.follow("24");
  assert.equal(time.moment("en", evening.getTime()), "21:05", "24 hours whatever the language");
  time.follow("language");
  assert.equal(time.moment("fr", evening.getTime()), "21:05", "the language decides again");
  assert.deepEqual(time.options({hour: "2-digit"}), {hour: "2-digit"}, "nothing is added when the language decides");
  time.follow(undefined);
  assert.equal(time.near("fr", evening.getTime(), "{day} à {time}"), "aujourd’hui à 21:05");
  const tomorrow = new Date(evening); tomorrow.setDate(tomorrow.getDate() + 1); tomorrow.setHours(21, 5, 0, 0);
  assert.equal(time.near("en", tomorrow.getTime(), "{day} at {time}"), "tomorrow at 9:05 PM");
  const far = new Date(evening.getTime() - 5 * 86400000);
  assert.equal(time.near("fr", far.getTime(), "{day} à {time}"), time.moment("fr", far.getTime()), "further away, the usual moment");
});
