// The compose file that installs an agent: the one the guides show, and what each answer changes in it.
import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {languages} from "./bundle-source.mjs";
import {compose, file} from "./agent-compose.mjs";

const read = path => readFileSync(new URL("../../" + path, import.meta.url), "utf8");
/** The YAML blocks of a page, without the indentation a list gives them. */
const blocks = path => [...read(path).matchAll(/^( *)```yaml\n([\s\S]*?)^ *```$/gm)].map(([, indent, text]) => text.split("\n").map(line => line.slice(indent.length)).join("\n"));
const guides = {en: ["agent/README.md", "Office agent", "Workshop agent"], fr: ["agent/README.fr.md", "Agent du bureau", "Agent de l'atelier"]};

test("the guides show the file the window gives", () => {
  for (const [language, [path, office, workshop]] of Object.entries(guides)) {
    const [whole, direct] = blocks(path);
    assert.equal(file({name: office, language}, language), whole, path);
    // What a direct connection changes, from the environment to the end.
    const given = file({mode: "direct", name: workshop, language}, language);
    assert.equal(given.slice(given.indexOf("    environment:")), direct, path);
  }
});

test("a way without a secret asks for none, and none is ever in the file", () => {
  assert.equal(compose.agentSecret({mode: "direct", user: "someone"}), "agent_key");
  assert.equal(compose.agentSecret({mode: "mqtt", user: "someone"}), "mqtt_password");
  assert.equal(compose.agentSecret({mode: "mqtt", user: "  "}), "", "a broker without accounts");
  const open = file({user: " "});
  assert.ok(!/USERNAME|PASSWORD|secret/.test(open), open);
  assert.ok(open.endsWith("      MQTT_HOST: homeassistant.local\n"), open);
  for (const mode of ["mqtt", "direct"]) assert.ok(!/^ *(?:AGENT_KEY|MQTT_PASSWORD):/m.test(file({mode})), mode);
  assert.ok(!/MQTT/.test(file({mode: "direct"})), "a direct connection has no broker");
});

test("the file gives the agent an identity of its own, which a new network card does not change", () => {
  // Quoted, whatever its digits: YAML would read some as a number.
  assert.match(file({}), /\n {6}AGENT_ID: "02005e10a001" +# its identity: keep this line\n/);
  assert.match(file({mode: "direct", identifier: "123456789012"}), /\n {6}AGENT_ID: "123456789012" /);
  // What is no identifier of an agent never reaches the file: the agent then takes the address of its card.
  for (const wrong of [undefined, "", "02005E10A001", "02005e10a00", "02005e10a0011", "02:00:5e:10:a0:01", "zz005e10a001"])
    assert.ok(!/AGENT_ID/.test(file({identifier: wrong})), String(wrong));
  // A new one is 12 lowercase hexadecimal digits that read as a locally administered unicast address.
  const made = compose.newAgentIdentifier(bytes => { bytes.fill(0xff); });
  assert.equal(made, "feffffffffff");
  assert.equal(compose.newAgentIdentifier(bytes => { bytes.fill(0x01); }), "020101010101");
  assert.equal(compose.newAgentIdentifier(bytes => { bytes.fill(0); }), "020000000000");
  const agent = read("agent/src/hnc_agent/core/config.py");
  assert.ok(agent.includes('"AGENT_ID"') && agent.includes("[0-9a-f]{12}"), "the agent takes exactly such an identifier");
});

test("a port is written only when it is not the usual one", () => {
  assert.ok(!/PORT/.test(file({}) + file({mode: "direct"})));
  assert.match(file({brokerPort: " 8883 ", tls: true}), /\n {6}MQTT_PORT: 8883\n {6}MQTT_TLS: "true"\n/);
  assert.match(file({mode: "direct", agentPort: "28480"}), /\n {6}AGENT_PORT: 28480\n/);
  for (const wrong of ["", "0", "65536", "80a", "-1", "123456"]) {
    assert.equal(compose.isPort(wrong), false, wrong);
    assert.ok(!/PORT/.test(file({brokerPort: wrong})), "what is no port never reaches the file");
  }
});

test("Wi-Fi listening adds the card and the right to drive it", () => {
  const listening = file({card: "wlp2s0"});
  assert.match(listening, /\n {4}cap_add: \[NET_RAW, NET_ADMIN\] # /);
  assert.match(listening, /\n {6}WIFI_INTERFACE: wlp2s0\n/);
  assert.ok(!/NET_ADMIN|WIFI/.test(file({})));
});

test("an answer is written so that YAML and Compose read it as typed", () => {
  for (const plain of ["Office agent", "Agent de l’atelier", "Büro 2", "192.0.2.10", "nas.example.org", "Агент"]) assert.equal(compose.composeValue(` ${plain} `), plain);
  for (const [typed, written] of [["yes", '"yes"'], ["Null", '"Null"'], ["007", '"007"'], ["1e3", '"1e3"'], ["a: b", '"a: b"'], ["bureau #2", '"bureau #2"'], ["- x", '"- x"'],
    ['the "big" one', '"the \\"big\\" one"'], ["a\\b", '"a\\\\b"'], ["$HOME", '"$$HOME"'], ["cost ${X}", '"cost $${X}"'], ["2001:db8::7", '"2001:db8::7"'], ["{a}", '"{a}"'], ["", '""'],
    ["a\tb", "a b"], ["999.1.1.1", '"999.1.1.1"']]) assert.equal(compose.composeValue(typed), written, typed);
  assert.ok(!/AGENT_NAME/.test(file({name: "  "})), "an agent without a name takes the one of its machine");
});

test("the agent knows every variable and every language the file may give", () => {
  const config = read("agent/src/hnc_agent/core/config.py"), known = read("agent/src/hnc_agent/core/strings.py");
  const all = [file({tls: true, brokerPort: "8883", card: "wlan0"}), file({mode: "direct", agentPort: "1024"})].join("");
  const variables = new Set([...all.matchAll(/^ {6}([A-Z_]+):/gm)].map(([, name]) => name));
  assert.deepEqual([...variables].sort(), ["AGENT_ID", "AGENT_KEY_FILE", "AGENT_LANGUAGE", "AGENT_NAME", "AGENT_PORT", "MQTT_HOST", "MQTT_PASSWORD_FILE", "MQTT_PORT", "MQTT_TLS", "MQTT_USERNAME", "WIFI_INTERFACE"]);
  for (const name of variables) assert.ok(config.includes(`"${name.replace(/_FILE$/, "")}"`), name);
  for (const language of languages) {
    assert.ok(known.includes(`"${language}"`), language);
    assert.ok(file({language: compose.topologyCatalogLanguage(language) ?? "en"}, language).includes(`\n      AGENT_LANGUAGE: ${language}\n`), language);
  }
  assert.equal(compose.topologyCatalogLanguage("fr-CH"), "fr");
});

test("the words of the window keep the names of the files and of the command in their place", () => {
  for (const language of languages) {
    const words = compose.topologyLocale(language).messages.agents.setup;
    for (const key of ["file", "secret", "key"]) assert.equal(words[key].split("{file}").length, 2, language + "." + key);
    for (const key of ["start_hint", "check_hint"]) assert.equal(words[key].split("{command}").length, 2, language + "." + key);
    // A comment of the file stays on its line.
    for (const key of ["network", "rights", "rights_wifi", "identity"]) assert.ok(!/[\n#]/.test(words[key]), language + "." + key);
  }
});
