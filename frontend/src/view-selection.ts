// The selection of one view: the equipment whose record is open, the one received before the
// first revision of the topology, and the number of the record opened, which tells whether an
// answer read for a record still belongs to the record in view. The view reads the selection;
// only this object changes it.

/** The number of a record opened: an answer read for it is kept while it is current. */
type SelectionTicket = number;

/** What a selection received from another view asks of the view that receives it. */
type SelectionAdoption = "none" | "select" | "waiting";

class ViewSelection {
  private chosen?: string;
  private waiting?: string;
  private opened = 0;

  /** The equipment whose record is open (`wan` for the Internet access), if any. */
  get id(): string | undefined { return this.chosen; }
  /** The number of the record in view, or of the last one closed. */
  get ticket(): SelectionTicket { return this.opened; }

  /** Opens the record of `id`; answers read for an earlier record are no longer current. */
  choose(id: string): SelectionTicket {
    this.chosen = id;
    return ++this.opened;
  }

  /** Closes the record; answers read for it are no longer current. */
  clear() {
    this.chosen = undefined;
    this.opened++;
  }

  /**
   * A selection made in another view. Nothing to do for none or for the equipment already
   * chosen; before the first revision of the topology it waits (see `takePending`), and the
   * view opens it otherwise.
   */
  adopt(id: string | undefined, ready: boolean): SelectionAdoption {
    if (!id || id === this.chosen) return "none";
    if (ready) return "select";
    this.waiting = id;
    return "waiting";
  }

  /** The selection that waited for the first revision, handed once. */
  takePending(): string | undefined {
    const waiting = this.waiting;
    this.waiting = undefined;
    return waiting;
  }

  /**
   * Names the equipment another view of the same tab will open, without opening a record
   * here: the view is about to be hidden, and the tab carries its selection to the next one.
   */
  carry(id: string) {
    this.chosen = id;
  }

  /** Whether an answer read under `ticket` (for `id`, when given) belongs to the record in view. */
  isCurrent(ticket: SelectionTicket, id?: string): boolean {
    return ticket === this.opened && (id === undefined || id === this.chosen);
  }
}
