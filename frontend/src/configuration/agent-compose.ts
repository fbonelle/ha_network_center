// The compose file that installs an agent, from what the reader gives of it. The guide of the
// agent (agent/README.md) shows the same file, and a test compares the two.

/** What the reader gives of a new agent; an empty text is an answer that is not given. */
interface AgentAnswers {
  mode: "mqtt" | "direct";
  name: string;
  /** The language of the reader among those of the agent. */
  language: string;
  host: string;
  brokerPort: string;
  /** The account on the broker; empty for a broker without accounts. */
  user: string;
  /** Whether the broker is encrypted on that port. */
  tls: boolean;
  agentPort: string;
  /** The Wi-Fi card to listen with; undefined without Wi-Fi listening. */
  card?: string;
  /** What Network Center will know the agent by, made once by the window: 12 lowercase hexadecimal digits. */
  identifier?: string;
}

/** A piece of the file; `given` marks what comes from an answer, `note` a comment. */
interface ComposePiece {
  text: string;
  kind?: "given" | "note";
}

/** The port an agent waits on, unless its AGENT_PORT says another one. */
const agentPort = 28473;
/** The usual port of an MQTT broker, the one the agent takes without MQTT_PORT. */
const brokerPort = 1883;

/**
 * A new identifier for an agent: 12 lowercase hexadecimal digits, as the agent asks for them.
 *
 * Without one, an agent names itself after the MAC address of the interface that carries its
 * network: a card that is replaced, or a cable given up for Wi-Fi, makes another agent of it. The
 * file gives it an identity of its own instead. Its first byte reads as a locally administered
 * address, which no network card carries from its maker: it never is the name another agent
 * takes from its own card.
 */
function newAgentIdentifier(fill: (bytes: Uint8Array<ArrayBuffer>) => void = bytes => { crypto.getRandomValues(bytes); }): string {
  const bytes = new Uint8Array(6);
  fill(bytes);
  bytes[0] = (bytes[0] & 0xfc) | 0x02;
  return [...bytes].map(byte => byte.toString(16).padStart(2, "0")).join("");
}

/** Whether a text is a TCP port. */
const isPort = (text: string) => /^\d{1,5}$/.test(text) && Number(text) > 0 && Number(text) < 65536;

/**
 * An answer as a value of the file. A plain word or an IPv4 address stays as typed; any other
 * text is quoted, so that YAML reads it as it is, and a dollar sign is doubled, since Compose
 * would read a variable in it.
 */
function composeValue(typed: string): string {
  const text = typed.replace(/\p{Cc}/gu, " ").trim();
  const plain = /^\p{L}[\p{L}\p{M}\d ._'’-]*$/u.test(text) && !/^(?:true|false|yes|no|on|off|null|y|n)$/i.test(text);
  if (plain || ipv4Number(text) !== undefined) return text;
  return '"' + text.replace(/[\\"]/g, "\\$&").replaceAll("$", "$$$$") + '"';
}

/** The secret file that stands beside the compose file, when one is needed. */
function agentSecret(answers: AgentAnswers): string {
  return answers.mode === "direct" ? "agent_key" : answers.user.trim() ? "mqtt_password" : "";
}

/** The compose file, one list of pieces per line. */
function agentCompose(answers: AgentAnswers, notes: {network: string; rights: string; rights_wifi: string; identity: string}): ComposePiece[][] {
  const secret = agentSecret(answers), wifi = answers.card !== undefined;
  const line = (text: string, value?: string): ComposePiece[] => value === undefined ? [{text}] : [{text: text + " "}, {text: composeValue(value), kind: "given"}];
  // The comments stand in one column, past the longest value they explain.
  const noted = (pieces: ComposePiece[], note: string): ComposePiece[] =>
    [...pieces, {text: " ".repeat(Math.max(1, 34 - pieces.reduce((length, piece) => length + piece.text.length, 0)))}, {text: "# " + note, kind: "note"}];
  const port = (name: string, typed: string, usual: number) => isPort(typed.trim()) && Number(typed) !== usual
    ? [[{text: `      ${name}: `}, {text: String(Number(typed)), kind: "given" as const}]] : [];
  const link = answers.mode === "direct"
    ? [line("      AGENT_KEY_FILE: /run/secrets/agent_key"), ...port("AGENT_PORT", answers.agentPort, agentPort)]
    : [line("      MQTT_HOST:", answers.host), ...port("MQTT_PORT", answers.brokerPort, brokerPort),
      ...(answers.tls ? [line('      MQTT_TLS: "true"')] : []),
      ...(secret ? [line("      MQTT_USERNAME:", answers.user), line("      MQTT_PASSWORD_FILE: /run/secrets/mqtt_password")] : [])];
  return [
    line("services:"),
    line("  network-center-agent:"),
    line(`    image: ${listenerImage}:latest`),
    noted(line("    network_mode: host"), notes.network),
    line("    restart: unless-stopped"),
    line("    cap_drop: [ALL]"),
    noted(wifi ? [{text: "    cap_add: [NET_RAW, "}, {text: "NET_ADMIN", kind: "given"}, {text: "]"}] : line("    cap_add: [NET_RAW]"), wifi ? notes.rights_wifi : notes.rights),
    line("    read_only: true"),
    line("    security_opt: [no-new-privileges:true]"),
    line("    environment:"),
    // Quoted: a text made of digits alone would be read as a number.
    ...(/^[0-9a-f]{12}$/.test(answers.identifier ?? "") ? [noted(line(`      AGENT_ID: "${answers.identifier}"`), notes.identity)] : []),
    // Without a name, the agent takes the one of its host.
    ...(answers.name.trim() ? [line("      AGENT_NAME:", answers.name)] : []),
    line("      AGENT_LANGUAGE:", answers.language),
    ...link,
    ...(wifi ? [line("      WIFI_INTERFACE:", answers.card)] : []),
    ...(secret ? [line(`    secrets: [${secret}]`), line("secrets:"), line(`  ${secret}:`), line(`    file: ./${secret}`)] : []),
  ];
}

/** The file as it is copied. */
const composeText = (lines: ComposePiece[][]) => lines.map(pieces => pieces.map(piece => piece.text).join("")).join("\n") + "\n";
