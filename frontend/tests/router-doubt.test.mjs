// A router proved wrong by the Wi-Fi listeners: where its clients are shown, and what is said of it in every language.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const {namedOrHeard, issueHint, topologyMessagesEn, displayNode, topologyLocale} = runInNewContext(
  bundle + "\n({namedOrHeard,issueHint,topologyMessagesEn,displayNode,topologyLocale})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});

test("a client whose router is wrong is where it is heard, else where it was last known", () => {
  assert.equal(namedOrHeard({observed_wifi_parent_id: "hall", estimated_wifi_parent_id: "attic"}), "hall");
  assert.equal(namedOrHeard({named_wifi_parent_id: "box", estimated_wifi_parent_id: "attic", last_wifi_parent_id: "hall"}), "attic");
  assert.equal(namedOrHeard({named_wifi_parent_id: "box", last_wifi_parent_id: "hall"}), "hall");
  assert.equal(namedOrHeard({estimated_wifi_parent_id: "attic"}), undefined, "an estimate alone names nothing");
  // The views draw it there too, never under what its router says.
  assert.equal(displayNode({node_id: "phone", link: "wifi", named_wifi_parent_id: "box", network_router_id: "box", estimated_wifi_parent_id: "attic"}).parent_id, "attic");
});

test("a declared access point the listener contradicts says where the equipment is heard", () => {
  const nodes = [{node_id: "hall", name: "Hall {access_point}"}, {node_id: "camera", name: "Camera", heard_wifi_parent_id: "hall"}];
  assert.ok(issueHint(topologyMessagesEn, nodes[1], "ap_conflict", nodes).includes("“Hall {access_point}”"), "a name is written as it is");
  assert.equal(issueHint(topologyMessagesEn, {node_id: "camera"}, "ap_conflict", nodes), undefined, "a contradiction another source tells has no such hint");
  assert.equal(issueHint(topologyMessagesEn, nodes[1], "port_shared", nodes), topologyMessagesEn.wifi_issue_hints.port_shared);
});

test("every language names the router, the access point and the count", () => {
  for (const language of languages) {
    const words = topologyLocale(language).messages.router_ap;
    for (const key of Object.keys(words).filter(key => key.startsWith("title_"))) assert.ok(words[key].includes("{router}") && words[key].includes("{count}"), `${language} ${key}`);
    for (const key of ["text", "says", "declared"]) assert.ok(words[key].includes("{access_point}"), `${language} ${key}`);
  }
});
