// How a new agent is installed: what the reader gives of it on one side, the three steps on the
// other. The compose file follows the answers as they are typed, and no secret is ever in it.

/** Where Home Assistant's own broker is found from another machine, as the backend proposes it. */
interface AgentBroker {
  host: string | null;
  port: number | null;
  tls: boolean;
}

/** A sentence with an element in the place of one of its words, such as the name of a file. */
function sentenceWith(sentence: string, word: string, element: HTMLElement): Node[] {
  const [before = "", after = ""] = sentence.split(`{${word}}`);
  return [document.createTextNode(before), element, document.createTextNode(after)];
}

/** A name a machine reads, in the letters of code. */
function codeWord(text: string): HTMLElement {
  const code = document.createElement("code");
  code.textContent = text;
  return code;
}

/** The answers about a new agent and the steps that install it. */
class AgentInstall {
  readonly element = document.createElement("div");
  private readonly answers = document.createElement("div");
  private readonly name: HTMLInputElement;
  private readonly host: HTMLInputElement;
  private readonly brokerPort: HTMLInputElement;
  private readonly user: HTMLInputElement;
  private readonly wifi = document.createElement("input");
  private readonly card: HTMLInputElement;
  private readonly file = document.createElement("pre");
  private readonly copy: HTMLButtonElement;
  private readonly missing = document.createElement("small");
  private readonly password: HTMLElement;
  private mode: "mqtt" | "direct" = "mqtt";
  /** The identity the file gives the agent: made once, so that the file read again says the same. */
  private readonly identifier = newAgentIdentifier();
  /** The port on which Home Assistant's own broker is encrypted, when it is. */
  private encrypted: number | null = null;
  private portTyped = false;

  /**
   * ``link`` holds what the window keeps of a direct connection: the address of the machine and
   * its port, the key with its command, and what protects them. ``copied`` tells that the file was.
   */
  constructor(private readonly messages: TopologyMessages, private readonly language: string,
              choices: HTMLElement, private readonly link: {address: HTMLElement; port: HTMLInputElement; key: HTMLElement; note: HTMLElement}, copied: (text: string) => void) {
    const words = messages.agents.setup;
    const field = (value: string, limit: number) => {
      const input = document.createElement("input");
      input.value = value;
      input.maxLength = limit;
      input.autocomplete = "off";
      input.autocapitalize = "none";
      input.spellcheck = false;
      input.oninput = () => this.update();
      return input;
    };
    this.name = field("", 64);
    this.name.autocapitalize = "sentences";
    this.host = field("", 253);
    this.brokerPort = field(String(brokerPort), 5);
    this.brokerPort.inputMode = "numeric";
    this.brokerPort.addEventListener("input", () => { this.portTyped = true; });
    this.user = field("network-center-agent", 128);
    this.card = field("wlan0", 15);
    link.port.addEventListener("input", () => this.update());
    this.answers.className = "agent-answers";
    const broker = document.createElement("div"), direct = document.createElement("div"), address = document.createElement("div");
    address.className = "agent-link-address";
    address.append(this.field(words.host, this.host), this.field(messages.agents.port, this.brokerPort));
    broker.className = direct.className = "agent-answers";
    broker.dataset.mode = "mqtt";
    broker.append(address, this.hint(words.host_hint), this.field(words.user, this.user, words.user_hint));
    direct.dataset.mode = "direct";
    direct.append(link.address);
    this.answers.append(choices, this.field(words.name, this.name, words.name_hint), broker, direct, this.listening());
    // What protects the connection closes the answers of that way.
    const note = document.createElement("div");
    note.dataset.mode = "direct";
    note.append(link.note);
    this.answers.append(note);

    this.copy = document.createElement("button");
    this.copy.type = "button";
    this.copy.className = "agent-command";
    this.copy.append(equipmentIcon("device", "mdi:content-copy"), messages.agents.copy);
    this.copy.setAttribute("aria-label", messages.agents.copy + " compose.yaml");
    this.copy.onclick = async () => {
      if (await copyText(composeText(this.lines()), this.copy)) copied(words.file_copied);
      else this.select();
    };
    this.file.className = "agent-file";
    this.file.tabIndex = 0;
    this.file.setAttribute("role", "region");
    this.file.setAttribute("aria-label", "compose.yaml");
    const steps = document.createElement("ol");
    steps.className = "agent-steps";
    this.password = this.step([sentenceWith(words.secret, "file", codeWord("mqtt_password"))], this.hint(words.password_hint));
    const key = this.step([sentenceWith(words.key, "file", codeWord("agent_key"))], link.key);
    const command = () => codeWord("docker compose up -d");
    const start = this.step([[document.createTextNode(words.start)]], this.hint(sentenceWith(words.start_hint, "command", command())), this.guide());
    const check = this.step([[document.createTextNode(words.check)]], this.hint(sentenceWith(words.check_hint, "command", command())), this.guide());
    this.password.dataset.mode = start.dataset.mode = "mqtt";
    key.dataset.mode = check.dataset.mode = "direct";
    steps.append(this.step([sentenceWith(words.file, "file", codeWord("compose.yaml")), [this.copy]], this.missing, this.file), this.password, key, start, check);
    this.element.className = "agent-install";
    this.element.append(this.answers, steps);
    this.update();
  }

  /** The way the agent and Network Center talk changes what is asked, the file and the steps. */
  show(mode: "mqtt" | "direct") {
    this.mode = mode;
    this.update();
  }

  /** Propose the broker of Home Assistant, over nothing the reader already typed: neither the address nor the port. */
  propose(broker: AgentBroker) {
    if (!this.host.value.trim()) this.host.value = broker.host ?? "";
    if (broker.port !== null && !this.portTyped) this.brokerPort.value = String(broker.port);
    this.encrypted = broker.tls ? broker.port : null;
    this.update();
  }

  private given(): AgentAnswers {
    return {mode: this.mode, name: this.name.value, language: topologyCatalogLanguage(this.language) ?? "en", host: this.host.value, brokerPort: this.brokerPort.value,
      user: this.user.value, tls: this.encrypted === Number(this.brokerPort.value), agentPort: this.link.port.value, identifier: this.identifier, ...(this.wifi.checked ? {card: this.card.value} : {})};
  }

  private lines(): ComposePiece[][] {
    return agentCompose(this.given(), this.messages.agents.setup);
  }

  /** The first answer the file cannot do without. */
  private lacks(): string {
    const words = this.messages.agents;
    if (this.mode === "mqtt" && !this.host.value.trim()) return words.setup.host;
    if (!isPort((this.mode === "mqtt" ? this.brokerPort : this.link.port).value.trim())) return words.port;
    return this.wifi.checked && !/^[\w.:-]{1,15}$/.test(this.card.value.trim()) ? words.setup.card : "";
  }

  private update() {
    for (const part of this.element.querySelectorAll<HTMLElement>("[data-mode]")) part.hidden = part.dataset.mode !== this.mode;
    // A broker without accounts needs no password.
    this.password.hidden ||= !this.user.value.trim();
    this.card.parentElement!.hidden = !this.wifi.checked;
    this.file.replaceChildren(...this.lines().flatMap((pieces, index) => [...(index ? [document.createTextNode("\n")] : []), ...pieces.map(piece => {
      if (!piece.kind) return document.createTextNode(piece.text);
      const marked = document.createElement(piece.kind === "given" ? "b" : "i");
      marked.textContent = piece.text;
      return marked;
    })]));
    const lacks = this.lacks();
    this.copy.disabled = !!lacks;
    this.missing.textContent = lacks ? fillText(this.messages.agents.setup.missing, {field: lacks}) : "";
    this.missing.hidden = !lacks;
  }

  /** The browser let nothing be copied: the file is selected, for the reader to copy it. */
  private select() {
    this.file.focus();
    const range = document.createRange();
    range.selectNodeContents(this.file);
    const selection = getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
  }

  private field(caption: string, input: HTMLInputElement, hint = ""): HTMLLabelElement {
    const label = document.createElement("label"), text = document.createElement("span");
    label.className = "agent-field";
    text.textContent = caption;
    label.append(text, input, ...(hint ? [this.hint(hint)] : []));
    return label;
  }

  private hint(content: string | Node[]): HTMLElement {
    const hint = document.createElement("small");
    hint.append(...(typeof content === "string" ? [content] : content));
    return hint;
  }

  /** Wi-Fi listening needs a card of the machine and the right to drive it: both are lines of the file. */
  private listening(): HTMLElement {
    const words = this.messages.agents.setup, block = document.createElement("div"), label = document.createElement("label"), text = document.createElement("span");
    block.className = "agent-listening";
    this.wifi.type = "checkbox";
    this.wifi.onchange = () => this.update();
    text.textContent = words.wifi;
    label.append(this.wifi, text, this.hint(words.wifi_hint));
    block.append(label, this.field(words.card, this.card));
    return block;
  }

  /** One step: its title, with a command beside it when there is one, then what it holds. */
  private step(title: Node[][], ...content: HTMLElement[]): HTMLLIElement {
    const step = document.createElement("li"), block = document.createElement("div"), heading = document.createElement("div");
    heading.className = "agent-step-title";
    heading.append(...title.map((nodes, index) => {
      if (index) return nodes[0]!;
      const text = document.createElement("h3");
      text.append(...nodes);
      return text;
    }));
    block.append(heading, ...content);
    step.append(block);
    return step;
  }

  private guide(): HTMLAnchorElement {
    const link = document.createElement("a");
    link.href = agentGuide(this.language);
    link.target = "_blank";
    link.rel = "noreferrer";
    link.dataset.external = "";
    link.textContent = this.messages.agents.setup.guide;
    return link;
  }
}
