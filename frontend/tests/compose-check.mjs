// Docker Compose reads each file the panel can give, and finds in it what was answered: node tests/compose-check.mjs.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {mkdtempSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {languages} from "./bundle-source.mjs";
import {file, usual} from "./agent-compose.mjs";

const folder = mkdtempSync(join(tmpdir(), "network-center-compose-"));
// Names as somebody may type them: each must come out as it went in.
const typed = ["Agent de l’atelier", "yes", "007", "bureau #2", "a: b", 'the "big" $HOME ${one}', "back\\slash", "- list", "{map}", "Агент", "1.5", "2026-12-27", "~", "*all", "&here", "!tag", "%", "@home", "`x`"];
const cases = [];
for (const mode of ["mqtt", "direct"]) for (const card of [undefined, "wlan0"]) cases.push({mode, card});
for (const name of typed) cases.push({name, user: name});
for (const language of languages) cases.push({language});
cases.push({user: ""}, {brokerPort: "8883", tls: true, host: "2001:db8::7"}, {mode: "direct", agentPort: "28480"});
try {
  for (const secret of ["mqtt_password", "agent_key"]) writeFileSync(join(folder, secret), "synthetic");
  for (const answers of cases) {
    const all = {...usual, ...answers}, text = file(answers, all.language), told = JSON.stringify(answers);
    writeFileSync(join(folder, "compose.yaml"), text);
    const read = JSON.parse(execFileSync("docker", ["compose", "--project-directory", folder, "-f", join(folder, "compose.yaml"), "config", "--format", "json"],
      {encoding: "utf8", env: {...process.env, HOME: folder, one: "never read"}}));
    const service = read.services["network-center-agent"];
    // What Compose prints is a compose file again: it doubles each dollar sign, as the file does.
    const environment = Object.fromEntries(Object.entries(service.environment).map(([name, value]) => [name, value?.replaceAll("$$", "$")]));
    assert.equal(environment.AGENT_NAME, all.name, told);
    assert.equal(environment.AGENT_LANGUAGE, all.language, told);
    assert.deepEqual(service.cap_add, answers.card ? ["NET_RAW", "NET_ADMIN"] : ["NET_RAW"], told);
    assert.equal(environment.WIFI_INTERFACE, answers.card, told);
    assert.equal(service.network_mode, "host", told);
    if (all.mode === "mqtt") {
      assert.equal(environment.MQTT_HOST, all.host, told);
      assert.equal(environment.MQTT_USERNAME, all.user || undefined, told);
      assert.equal(environment.MQTT_TLS, all.tls ? "true" : undefined, told);
    }
    const secret = all.mode === "direct" ? "agent_key" : all.user ? "mqtt_password" : undefined;
    assert.deepEqual((service.secrets ?? []).map(item => item.source), secret ? [secret] : [], told);
    if (secret) assert.equal(read.secrets[secret].file, join(folder, secret), told);
  }
} finally {
  rmSync(folder, {recursive: true, force: true});
}
console.log(`Docker Compose read ${cases.length} files as they were answered.`);
