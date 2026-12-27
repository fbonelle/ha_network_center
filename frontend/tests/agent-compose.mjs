// The compose files of the panel, as the tests ask for them: what each answer gives.
import {runInNewContext} from "node:vm";
import {bundle} from "./bundle-source.mjs";

const names = ["agentCompose", "composeText", "composeValue", "agentSecret", "isPort", "newAgentIdentifier", "topologyLocale", "topologyCatalogLanguage"];
export const compose = runInNewContext(bundle + "\n({" + names.join(",") + "})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl});

/** The answers the guide shows: an agent on a broker with an account, without Wi-Fi listening. */
export const usual = {mode: "mqtt", name: "Office agent", language: "en", host: "homeassistant.local", brokerPort: "1883", user: "network-center-agent", tls: false, agentPort: "28473",
  identifier: "02005e10a001"};

/** The file these answers give, in the words of a language. */
export const file = (answers, language = "en") =>
  compose.composeText(compose.agentCompose({...usual, ...answers}, compose.topologyLocale(language).messages.agents.setup));
