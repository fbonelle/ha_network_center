/**
 * The common base of the windows where an administrator declares something on equipment:
 * the radios of an access point, the ports of a switch, the address ranges of a network and
 * the way addresses are assigned.
 *
 * Each of them is one dialog over the view in use. Nothing is written before its command is
 * sent; what keeps it from being sent is named in the footer; closing with something typed
 * warns once; a refusal is shown inside the window, which stays open. A window builds its
 * own body and says what it sends: the rest is here, so that the four behave alike.
 */
class DeclarationWindow {
  readonly shell: DialogShell;
  private readonly initial: string | undefined;
  // Set once the reader was warned, or once the declaration is saved: closing then goes through.
  private warned = false;

  /**
   * `state` gives what is typed, as text, and is compared with what the window opened with.
   * A window whose choices cannot be lost by closing (nothing is typed) gives none.
   */
  constructor(className: string, header: {icon: string; title: string; eyebrow?: string},
              private readonly messages: TopologyMessages, private readonly state?: () => string) {
    this.shell = new DialogShell(className, messages.record.close);
    this.shell.setHeader(header);
    // Built for one opening, the window leaves the page once closed.
    this.shell.onClosed = () => this.shell.dialog.remove();
    // Nothing is written before its command is sent: the window says so under its title.
    this.shell.setSaveMode("staged", messages.settings.save_staged);
    this.initial = state?.();
    if (state) this.shell.beforeClose = () => {
      if (!this.changed() || this.warned) return true;
      this.warned = true;
      this.shell.showBanner("warning", messages.record.unsaved_title, messages.record.unsaved_text);
      return false;
    };
  }

  /** Whether what is typed differs from what the window opened with. */
  changed() {
    return !!this.state && this.state() !== this.initial;
  }

  /**
   * The footer: Close, then the commands of the window, the primary one last. `note` names the
   * first thing that keeps the declaration from being sent. `before` holds a command that
   * stands apart, before Close (withdrawing a declaration).
   */
  footer(commands: ShellAction[], note = "", before: ShellAction[] = []) {
    this.shell.setActions([...before,
      {label: this.messages.placement.close, kind: "secondary", onClick: () => this.shell.requestClose()}, ...commands], note);
  }

  /**
   * Send the command of the window. Once it is applied the window closes and `done` runs;
   * a refusal stays in the window, in the words `refusal` gives for its code. `what` names
   * the declaration in the browser trace, which carries the code alone.
   */
  async send(hass: TopologyHass, message: object, what: string, refusal: (code: string) => string, done: () => void) {
    this.shell.setBusy(true);
    this.shell.clearBanner();
    try {
      await hass.callWS(message);
      this.warned = true;
      this.shell.dialog.close();
      done();
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] " + what + " refused: code=%s", code);
      this.shell.showBanner("warning", this.messages.record.conflict_title, refusal(code));
    } finally { this.shell.setBusy(false); }
  }

  /** Show the window over `root`, the focus on its title. */
  open(root: Node) {
    this.shell.show(root);
    this.shell.focusTitle();
  }
}
