import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {requestErrorCode, errorClass, KNOWN_ERROR_CODES} = runInNewContext(
  bundle + "\n({requestErrorCode,errorClass,KNOWN_ERROR_CODES})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});

const backend = new URL("../../custom_components/ha_network_center/", import.meta.url);
const sources = new URL("../src/", import.meta.url);

test("every code the integration's commands send is a known code", () => {
  const codes = new Set();
  for (const name of readdirSync(backend, {recursive: true}).filter(file => file.endsWith(".py"))) {
    const text = readFileSync(new URL(name, backend), "utf8");
    for (const match of text.matchAll(/send_error\([^,]+,\s*"([a-z_]+)"/g)) codes.add(match[1]);
  }
  // The codes the inventory commands send through a variable.
  for (const code of ["invalid_association", "inventory_changed", "inventory_in_use", "existing_tracker", "invalid_topology"]) codes.add(code);
  // Why an agent was not reached: what its link says, then what the watch of the agents answers.
  const link = readFileSync(new URL("agents/direct_link.py", backend), "utf8"), watch = readFileSync(new URL("runtime/agent_watch.py", backend), "utf8");
  const reasons = [.../^UNREACHABLE, REFUSED, BUSY = (.+)$/m.exec(link)[1].matchAll(/"([a-z_]+)"/g), ...watch.matchAll(/(?:return|refused =) "([a-z_]+)"/g),
    ...watch.matchAll(/ else "([a-z_]+)"$/gm)].map(match => match[1]);
  assert.ok(["unreachable", "refused", "busy", "in_use", "other_agent"].every(reason => reasons.includes(reason)), "the reasons were read: " + reasons);
  for (const code of [...reasons, "invalid_address"]) codes.add(code);
  assert.ok(codes.size > 20, "the backend codes were read");
  for (const code of codes) assert.ok(KNOWN_ERROR_CODES.has(code), code + " must be a known code");
});

test("every code a view decides on is a known code: it would never be met otherwise", () => {
  const met = new Set();
  for (const name of readdirSync(sources, {recursive: true}).filter(file => file.endsWith(".ts") && !file.startsWith("i18n"))) {
    for (const match of readFileSync(new URL(name, sources), "utf8").matchAll(/\bcode === "([a-z_]+)"/g)) met.add(match[1]);
  }
  assert.ok(met.size > 5, "the views were read");
  for (const code of met) assert.ok(KNOWN_ERROR_CODES.has(code) || code === "failed", code + " must be a known code");
});

test("a refused request names a known code only, never what a server chose to say", () => {
  assert.equal(requestErrorCode({code: "settings_changed", message: "Device 192.0.2.10 changed"}), "settings_changed");
  for (const unexpected of [{code: "leak_192_0_2_10"}, {code: "Synthetic Printer"}, {code: 3}, {message: "no code"}, null, "text"]) {
    assert.equal(requestErrorCode(unexpected), "failed", JSON.stringify(unexpected));
  }
});

test("a view's failure names a known class only, never its message", () => {
  assert.equal(errorClass(new TypeError("synthetic-printer is undefined")), "TypeError");
  assert.equal(errorClass({name: "SyntheticPrinterError"}), "Error");
  assert.equal(errorClass({name: "02:00:00:00:00:01"}), "Error");
  assert.equal(errorClass(undefined), "Error");
});

test("no console line of the frontend reads an error's code, name or message itself", () => {
  const files = readdirSync(sources, {recursive: true}).filter(file => file.endsWith(".ts") && !file.endsWith("localization.ts"));
  assert.ok(files.length > 90, "the sources were read");
  for (const name of files) {
    const text = readFileSync(new URL(name, sources), "utf8");
    for (const [index, line] of text.split("\n").entries()) {
      if (!/console\.(debug|info|warn|error|log)\(/.test(line)) continue;
      assert.doesNotMatch(line, /(error|err|exception)\??\.(code|name|message)\b|String\((error|err)\)/,
        name + ":" + (index + 1) + " must go through requestErrorCode or errorClass");
    }
    assert.doesNotMatch(text, /\(error as \{code\?:\s*string\}/, name + " must read a refusal's code through requestErrorCode");
  }
});
