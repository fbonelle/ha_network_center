import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { bundle, bundleAlone, catalogs, languages } from "./bundle-source.mjs";

const component = new URL("../../custom_components/ha_network_center/", import.meta.url);

const { locale, format, fill, bundles, text } = runInNewContext(
  bundle + "\n({ locale: topologyLocale, format: formatTopologyMessage, fill: fillText, bundles: topologyLanguages, text: pluralText });",
  { HTMLElement: class {}, customElements: { get() {}, define() {} } },
);
const translations = (file) => JSON.parse(readFileSync(new URL(file, component), "utf8"));

function messageSignatures(messages, prefix = "") {
  return Object.entries(messages).flatMap(([key, value]) => {
    const name = prefix + key;
    if (typeof value !== "string") return messageSignatures(value, name + ".");
    // A form a language adds for its own numbers has no English counterpart: the counted sentences have their own test.
    if (/(^|[._])(few|many)$/.test(name)) return [];
    // English may name a single thing without its number, where another language counts it (21 reads in the singular in Ukrainian).
    const placeholders = (value.match(/\{[a-z_]+\}/g) ?? []).filter(word => word !== "{count}" || !/(^|[._])one$/.test(name)).sort();
    return [name + " " + placeholders.join(" ")];
  }).sort();
}

/** Every counted sentence of a catalog, by its name, in the forms the catalog gives. */
function countedSentences(messages, prefix = "") {
  return Object.entries(messages).flatMap(([key, value]) => {
    if (typeof value !== "string") {
      const nested = countedSentences(value, prefix + key + ".");
      return typeof value.other === "string" && typeof value.one === "string" ? [[prefix + key, value], ...nested] : nested;
    }
    const stem = /^(.+)_other$/.exec(key)?.[1];
    if (!stem || typeof messages[stem + "_one"] !== "string") return [];
    return [[prefix + stem, Object.fromEntries(["one", "few", "many", "other"].map(form => [form, messages[stem + "_" + form]]))]];
  });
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
  for (const [language, name] of Object.entries({
    pl: "Centrum sieci", "pt-BR": "Central de rede", hu: "Hálózati központ", ro: "Centru de rețea", sv: "Nätverkscenter",
    cs: "Centrum sítě", da: "Netværkscenter", nb: "Nettverkssenter", fi: "Verkkokeskus", uk: "Центр мережі",
  })) {
    assert.equal(locale(language).messages.ha_network_center, name);
    assert.equal(locale(language).language, language);
  }
  // A close language serves a reader whose own has no catalog, better than English would.
  for (const language of ["pt", "pt-PT", "pt_BR"]) assert.equal(locale(language).messages.ha_network_center, "Central de rede", language);
  for (const language of ["no", "nn", "nn-NO"]) assert.equal(locale(language).messages.ha_network_center, "Nettverkssenter", language);
  assert.equal(locale("pt-PT").language, "pt-PT", "numbers and dates keep the reader's own conventions");
  for (const language of ["ja", "franken", "invalid language", "toString", undefined]) {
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
  assert.deepEqual(Object.keys(catalogs), ["ca", "cs", "da", "de", "es", "fi", "fr", "hu", "it", "nb", "nl", "pl", "pt-BR", "ro", "sv", "uk"]);
  // The integration declares the scripts it serves, and Home Assistant gets a native catalog for each language.
  const declared = /CATALOG_LANGUAGES = \(([^)]+)\)/.exec(readFileSync(new URL("const.py", component), "utf8"))[1].match(/[a-z]{2}(-[A-Z]{2})?/g);
  assert.deepEqual(declared.sort(), Object.keys(catalogs));
  for (const language of languages) assert.ok(existsSync(new URL(`translations/${language}.json`, component)), language);
  // A language script registers its messages and the names of the native form, and nothing else.
  runInNewContext(catalogs.fr, context);
  assert.deepEqual([...alone.languages.keys()], ["en", "fr"]);
  assert.equal(alone.locale("fr-CA").messages.ha_network_center, "Centre réseau");
  assert.deepEqual(Object.keys(alone.forms), ["en", "fr"]);
  // One more language would add some 200 kB: the budget, a little above what English alone weighs, proves the bundle carries no other.
  assert.ok(bundleAlone.length < 1_300_000, "the bundle must stay under 1.3 MB without the other languages: " + bundleAlone.length);
});

test("the button that unfolds a list names the device when there is one, in every language", () => {
  const context = { HTMLElement: class {}, customElements: { get() {}, define() {} } };
  const { view, locale: read, forms } = runInNewContext(bundle + "\n({ view: LanTopologyView, locale: topologyLocale, forms: pluralForms });", context);
  for (const script of Object.values(catalogs)) runInNewContext(script, context);
  const expected = {
    en: ["Show the device", "Show the 3"], fr: ["Voir l’équipement", "Voir les 3"], es: ["Ver el equipo", "Ver los 3"],
    it: ["Mostra il dispositivo", "Mostra i 3"], de: ["Das Gerät anzeigen", "Die 3 anzeigen"],
    ca: ["Mostra l’equip", "Mostra els 3"], nl: ["Toon het apparaat", "Toon de 3"],
    pl: ["Pokaż urządzenie", "Pokaż 3"], "pt-BR": ["Mostrar o dispositivo", "Mostrar os 3"], hu: ["Az eszköz megjelenítése", "Mind a(z) 3 megjelenítése"],
    ro: ["Afișați dispozitivul", "Afișați cele 3"], sv: ["Visa enheten", "Visa alla 3"], cs: ["Zobrazit zařízení", "Zobrazit všechna 3"],
    da: ["Vis enheden", "Vis de 3"], nb: ["Vis enheten", "Vis alle 3"], fi: ["Näytä laite", "Näytä kaikki 3"],
    // The singular of Ukrainian also tells 21 and 31: it carries the number.
    uk: ["Показати 1 пристрій", "Показати 3"],
  };
  assert.deepEqual(Object.keys(expected).sort(), [...languages].sort());
  for (const [language, [one, several]] of Object.entries(expected)) {
    const found = read(language);
    assert.equal(found.language, language);
    const words = found.messages.workshop;
    // As Administration → To do writes it: the panel's own plural, on the number of devices listed.
    const label = count => view.prototype.plural.call({ locale: found }, forms(words, "show_list"), count);
    assert.equal(label(1), one, language);
    assert.equal(label(3), several, language);
    assert.equal(/\d/.test(label(1)), new Intl.PluralRules(language).select(21) === "one",
      language + ": one device is named, and counted only where the singular tells more than one");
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

test("Home Assistant names each kind of change with the words of the Journal", () => {
  for (const [language, messages] of bundles) {
    const [entity] = Object.values(translations(`translations/${language}.json`).entity.event);
    const names = entity.state_attributes.event_type.state;
    const { changes: { kinds }, journal, local_network } = messages;
    const same = { ...kinds, ...Object.fromEntries(
      ["announced_name_changed", "band_changed", "medium_changed", "clients_reassigned_ended", "setting_applied", "source_relinked", "source_lost",
        "device_relinked", "tracking_changed", "switched_off_withdrawn"].map(kind => [kind, journal.lines[kind]])) };
    // A pattern has a subject in the Journal: here its name carries it.
    for (const [kind, subject] of [["wan", journal.internet], ["latency", journal.internet], ["lan", local_network], ["degraded", local_network]])
      same["recurring_" + kind] += " · " + subject;
    for (const [kind, words] of Object.entries(same)) if (kind in names) assert.equal(names[kind], words, `${language}: ${kind}`);
    assert.equal(new Set(Object.values(names)).size, Object.keys(names).length, language + ": two kinds of change under one name");
  }
});

test("a counted sentence has the forms its language counts with", () => {
  // Chosen by whether one radio changed alone, never by a number: no other form is needed.
  const chosen = new Set(["journal.lines.radio_channel"]);
  for (const [language, messages] of bundles) {
    const rules = new Intl.PluralRules(language), numbers = Array.from({length: 200}, (_, index) => index + 1);
    const used = new Set(numbers.map(number => rules.select(number)));
    const singular = numbers.filter(number => rules.select(number) === "one");
    const sentences = countedSentences(messages);
    assert.ok(sentences.length > 150, language + ": " + sentences.length);
    for (const [name, forms] of sentences) {
      if (chosen.has(name)) continue;
      const where = language + " " + name;
      if (used.has("few")) assert.ok(forms.few?.trim(), where + " lacks the form of 2");
      const placeholders = form => new Set(form.match(/\{[a-z_]+\}/g) ?? []);
      for (const form of [forms.few, forms.many].filter(Boolean))
        assert.deepEqual([...placeholders(form)].sort(), [...placeholders(forms.other)].sort(), where);
      // Where the singular also tells 21 or 31, it says the number whenever the plural does.
      if (singular.length > 1 && placeholders(forms.other).has("{count}")) assert.ok(placeholders(forms.one).has("{count}"), where);
    }
  }
  const devices = language => count => format(text(Object.fromEntries(["one", "few", "other"].map(form =>
    [form, bundles.get(language)["group_devices_" + form]])), language, count), language, {count});
  assert.deepEqual([1, 2, 5, 12, 22, 25].map(devices("pl")),
    ["1 urządzenie", "2 urządzenia", "5 urządzeń", "12 urządzeń", "22 urządzenia", "25 urządzeń"]);
  assert.deepEqual([1, 2, 5, 11, 21, 22].map(devices("uk")),
    ["1 пристрій", "2 пристрої", "5 пристроїв", "11 пристроїв", "21 пристрій", "22 пристрої"]);
  assert.deepEqual([1, 2, 19, 20, 102].map(devices("ro")),
    ["1 dispozitiv", "2 dispozitive", "19 dispozitive", "20 de dispozitive", "102 dispozitive"]);
});

test("every merge conflict and nested alert setting has a standalone label in every language", () => {
  const present = runInNewContext(bundle+"\nmergePresentation", {HTMLElement:class {}, customElements:{get(){},define(){}}});
  const schema = readFileSync(new URL("model/document.py", component),"utf8").split("NODE_FIELDS = vol.Schema({")[1].split("\n})")[0];
  // Whatever form holds them, the radios of a record are one choice, named `wifi_radios`: the merge itself
  // never makes one of the two older lists.
  const radios = /_RADIO_FIELDS = \(([^)]*)\)/.exec(readFileSync(new URL("inventory/equipment_merge.py", component),"utf8"))[1].match(/\w+/g);
  assert.ok(radios.includes("wifi_radios"));
  const excluded = new Set(["node_id","yaml_key","name","label_ids","inventory_entities","mac_addresses","service_entities",
    ...radios.filter(key=>key!=="wifi_radios")]);
  const fields = [...schema.matchAll(/vol\.(?:Optional|Required)\("([^"]+)"\)/g)].map(match=>match[1]).filter(key=>!excluded.has(key));
  assert.ok(fields.includes("absence_alert_minutes") && fields.includes("inventory_tracker"));
  const delays = {ca:"Temps d’espera per a l’alerta d’absència (minuts)",de:"Wartezeit bis zum Abwesenheitsalarm (Minuten)",
    en:"Absence alert delay (minutes)",es:"Tiempo de espera para la alerta de ausencia (minutos)",
    fr:"Délai d’alerte d’absence (minutes)",it:"Ritardo dell’avviso di assenza (minuti)",nl:"Wachttijd voor afwezigheidsmelding (minuten)",
    pl:"Opóźnienie alertu o nieobecności (minuty)","pt-BR":"Prazo do alerta de ausência (minutos)",hu:"A hiányriasztás késleltetése (perc)",
    ro:"Întârzierea alertei de absență (minute)",sv:"Fördröjning för frånvarolarm (minuter)",cs:"Prodleva upozornění na nepřítomnost (minuty)",
    da:"Forsinkelse for fraværsalarm (minutter)",nb:"Forsinkelse for fraværsvarsel (minutter)",fi:"Poissaolohälytyksen viive (minuuttia)",
    uk:"Затримка сповіщення про відсутність (хвилини)"};
  assert.deepEqual(Object.keys(delays).sort(), [...languages].sort());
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

test("a French sign never starts a line: what stands before it is a no-break space", () => {
  const texts = value => typeof value === "string" ? [value] : Object.values(value).flatMap(texts);
  const apart = [...texts(locale("fr").messages), ...texts(translations("translations/fr.json"))].filter(text => /\S [;:!?»](\s|$)/.test(text));
  assert.deepEqual(apart, []);
});

test("follows the 12 or 24 hours of the Home Assistant profile and tells moments near today", () => {
  const time = runInNewContext(bundle + `
    ({follow: followTopologyTimeFormat, moment: formatTopologyMoment, near: formatTopologyNearMoment, options: timeOptions, clock: clockText});`,
    { HTMLElement: class {}, customElements: { get() {}, define() {} }, console: { debug() {} } });
  const evening = new Date(); evening.setHours(21, 5, 0, 0);
  time.follow("12");
  assert.match(time.moment("fr", evening.getTime()), /9:05\sPM/, "12 hours whatever the language");
  assert.equal(time.options({day: "numeric"}).hour12, true);
  assert.match(time.clock("fr", "22:00"), /10:00\sPM/, "silent hours follow the profile too");
  time.follow("24");
  assert.equal(time.clock("en", "07:30"), "07:30");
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

test("a name is written in its sentence as it is, whatever it holds", () => {
  for (const name of ["Cash$$", "$& & co", "$'Lab", "{time}", "$1"]) {
    assert.equal(fill("{name} until {time}", {name, time: "21:05"}), name + " until 21:05");
    assert.equal(format("{name}: {count}", "fr", {name, count: 1200}).replace(/\s/g, " "), name + ": 1 200");
  }
  assert.equal(fill("{name} · {other}", {name: "Lab"}), "Lab · {other}", "a placeholder nobody fills stays as written");
  // String.prototype.replace reads "$$" and "$&" of a name as orders: only fillText fills a sentence.
  const sources = new URL("../src/", import.meta.url);
  const files = readdirSync(sources, {recursive: true}).filter(file => file.endsWith(".ts"));
  assert.ok(files.length > 90, "the sources were read");
  for (const name of files) {
    assert.doesNotMatch(readFileSync(new URL(name, sources), "utf8"), /\.replace(All)?\(\s*["'`]\{/, name + " must fill its sentences with fillText");
  }
});

test("a word the reader sees is never written in the code of the panel: it comes from the catalogs", () => {
  // The words that were once written in the code itself: the Internet access, the local network and the highest
  // value of a chart. A language that writes them otherwise (Інтернет) would read the English word.
  const sources = [];
  const gather = directory => { for (const entry of readdirSync(directory, {withFileTypes: true})) {
    const path = new URL(entry.name + (entry.isDirectory() ? "/" : ""), directory);
    if (entry.isDirectory()) { if (entry.name !== "i18n") gather(path); }
    else if (entry.name.endsWith(".ts")) sources.push(path);
  } };
  gather(new URL("../src/", import.meta.url));
  const found = [];
  for (const path of sources) {
    // Comments, of the code and of the styles it carries, and the lines written to the console are not read by a reader.
    const code = readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").split("\n")
      .filter(line => !/^\s*\/\//.test(line) && !/console\.(debug|info|warn|error|log)\(/.test(line)).map(line => line.replace(/\s\/\/ .*$/, ""));
    code.forEach(line => {
      const written = line.match(/(["'`])(?:(?!\1).)*(?:\bInternet\b|\bLAN\b|· max\b)(?:(?!\1).)*\1/);
      if (written) found.push(path.pathname.split("/src/")[1] + ": " + written[0].slice(0, 60));
    });
  }
  assert.deepEqual(found, []);
  for (const language of languages) {
    const {messages} = locale(language);
    assert.ok(messages.internet && /\{value\}/.test(messages.chart_max), language + " names the Internet access and the highest value of a chart");
  }
  assert.equal(locale("uk").messages.internet, "Інтернет");
});

test("a moment is told in the time zone of the Home Assistant profile, a clock of a setting is not", () => {
  const time = runInNewContext(bundle + `
    ({zone: followTopologyTimeZone, format: followTopologyTimeFormat, moment: formatTopologyMoment, options: momentOptions, plain: timeOptions, clock: clockText});`,
    { HTMLElement: class {}, customElements: { get() {}, define() {} }, console: { debug() {} } });
  time.format("24");
  // A moment far from today, so that its day is written: noon in UTC is the next day's small hours in Auckland.
  const noon = Date.UTC(2020, 5, 15, 12, 30);
  time.zone({locale: {time_zone: "server"}, config: {time_zone: "Pacific/Auckland"}});
  assert.match(time.moment("en", noon), /Jun 16, 2020, 00:30/, "the server's time zone when the profile asks for it");
  assert.equal(time.options({hour: "2-digit"}).timeZone, "Pacific/Auckland");
  assert.equal(time.options({hour: "2-digit", timeZone: "UTC"}).timeZone, "UTC", "a time zone the options name is kept");
  assert.equal(time.options({hour: "2-digit", timeZone: undefined}).timeZone, undefined, "and so is the device's own, when it is asked for");
  assert.equal(time.plain({hour: "2-digit"}).timeZone, undefined, "a clock that is no moment has no time zone");
  assert.equal(time.clock("en", "22:00"), "22:00", "the hour of a setting reads as it was set");
  time.zone({locale: {time_zone: "local"}, config: {time_zone: "Pacific/Auckland"}});
  assert.equal(time.moment("en", noon), new Date(noon).toLocaleString("en", {dateStyle: "medium", timeStyle: "short", hour12: false}),
    "the device's own time zone when the profile asks for it");
  assert.equal(time.options({hour: "2-digit"}).timeZone, undefined);
});

test("no view writes a moment its own way", () => {
  const sources = new URL("../src/", import.meta.url), found = [];
  for (const name of readdirSync(sources, {recursive: true}).filter(file => file.endsWith(".ts") && !file.startsWith("i18n"))) {
    const lines = readFileSync(new URL(name, sources), "utf8").split("\n");
    lines.forEach((line, index) => {
      if (!/toLocaleTimeString\(|toLocaleString\(|Intl\.DateTimeFormat\(/.test(line)) return;
      // The call and the line that ends it.
      const call = line + " " + (lines[index + 1] ?? "");
      const where = name + ":" + (index + 1);
      // A date written with no option at all follows neither the profile's hours nor its time zone.
      if (/new Date\([^;]*?\)\.toLocale(Time)?String\(\s*[\w.?]*\s*\)/.test(line)) found.push(where + " writes a moment without the common rule");
      if (!/\bhour\b|timeStyle/.test(call) || /unit:\s*"hour"/.test(call)) return;
      if (!/timeOptions\(|momentOptions\(/.test(call)) found.push(where + " writes a time without the profile's 12 or 24 hours");
      // A time that is a moment names its time zone or takes the profile's; the hour of a setting and the
      // next 8:00 of the device are clocks, built for the device's own time.
      else if (!/momentOptions\(|timeZone/.test(call) && !/new Date\(2026, 0, 1,|\bnext\.toLocaleTimeString\(/.test(call))
        found.push(where + " writes a moment without the profile's time zone");
    });
  }
  assert.deepEqual(found, []);
});
