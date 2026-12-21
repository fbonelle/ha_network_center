// The topology feed of one view: which Home Assistant connection it follows, the
// subscription it holds there, the last revision it received and how it recovers from a
// failed subscription. The view owns what it draws from a revision; this object owns when a
// revision, an answer or a retry still belongs to the connection in use.

/** What a view does with its feed: forget, draw, or say that the feed failed. */
interface ViewFeedHandlers {
  /** A new connection is followed: what the view read through the previous one is forgotten. */
  reset(): void;
  /** A revision arrived; `previous` is the one before it, `delta` what changed when known. */
  revision(snapshot: Snapshot, previous: Snapshot | undefined, delta?: SnapshotDelta): void;
  /** The subscription failed; a retry is scheduled unless the account may not read the network. */
  failure(): void;
}

/** The timers a feed waits with, replaceable so that its retries are tested without waiting. */
interface ViewFeedTimers {
  set(callback: () => void, delay: number): number;
  clear(handle: number | undefined): void;
}

type TopologySubscriber = (hass: TopologyHass, listener: SnapshotListener) => Promise<() => void>;

/** How a feed subscribes, waits and names its view; each has a default for the browser. */
interface ViewFeedOptions {
  subscribe?: TopologySubscriber;
  timers?: ViewFeedTimers;
  /** Names the view in the diagnostic log: the panel, the overview or a fixed view. */
  label?: () => string;
}

const browserFeedTimers: ViewFeedTimers = {
  set: (callback, delay) => window.setTimeout(callback, delay),
  clear: handle => window.clearTimeout(handle),
};

class ViewFeed {
  /** The first wait before a failed subscription is tried again, and the longest one. */
  static readonly firstRetryDelay = 1000;
  static readonly longestRetryDelay = 30000;

  private followed?: TopologyHass;
  private current?: TopologyHass["connection"];
  private unsubscribe?: () => void;
  private retryTimer?: number;
  private retryDelay = ViewFeed.firstRetryDelay;
  private era = 0;
  private latest?: Snapshot;
  private broken = false;

  private readonly subscribe: TopologySubscriber;
  private readonly timers: ViewFeedTimers;
  private readonly label: () => string;

  constructor(private readonly handlers: ViewFeedHandlers, options: ViewFeedOptions = {}) {
    this.subscribe = options.subscribe ?? subscribeTopology;
    this.timers = options.timers ?? browserFeedTimers;
    this.label = options.label ?? (() => "view");
  }

  /** The connection followed, if any. */
  get connection(): TopologyHass["connection"] | undefined { return this.current; }
  /** The last revision received through the connection followed. */
  get snapshot(): Snapshot | undefined { return this.latest; }
  /** Whether the last subscription attempt failed and no revision arrived since. */
  get failed(): boolean { return this.broken; }
  /**
   * Changes whenever the connection followed changes or the feed stops. A request started
   * under one epoch ignores its answer once the epoch has moved on.
   */
  get epoch(): number { return this.era; }

  /**
   * Follows the connection of `hass`, and keeps `hass` as the newest state a retry subscribes
   * with. Nothing opens for the connection already followed or without a connection;
   * otherwise the previous subscription ends, the view forgets what it read and a new
   * subscription opens. Returns whether a new subscription opened.
   */
  follow(hass: TopologyHass | undefined): boolean {
    const connection = hass?.connection;
    if (!hass || !connection) return false;
    // A retry subscribes with the newest state Home Assistant gave, even on the same connection.
    this.followed = hass;
    if (connection === this.current) return false;
    this.timers.clear(this.retryTimer);
    this.retryTimer = undefined;
    this.unsubscribe?.();
    this.unsubscribe = undefined;
    this.current = connection;
    this.latest = undefined;
    this.broken = false;
    const epoch = ++this.era;
    console.debug("[ha_network_center] Connecting to topology updates", this.label());
    // A view that fails to forget still gets its subscription: it is drawn again at the
    // first revision instead of staying without one on this connection.
    this.guard("reset", () => this.handlers.reset());
    void this.subscribe(hass, (snapshot, delta) => {
      if (epoch !== this.era) return;
      if (this.latest?.revision !== snapshot.revision) {
        console.debug("[ha_network_center] Received topology revision", snapshot.revision,
          "nodes", snapshot.nodes.length, "incidents", snapshot.incidents.length);
      }
      const previous = this.latest;
      this.retryDelay = ViewFeed.firstRetryDelay;
      this.latest = snapshot;
      this.broken = false;
      this.handlers.revision(snapshot, previous, delta);
    }).then(unsubscribe => {
      // A subscription that opens after the feed moved on is closed at once.
      if (epoch !== this.era) unsubscribe();
      else this.unsubscribe = unsubscribe;
    }).catch((error: unknown) => {
      if (epoch !== this.era) return;
      // An account that may not read the network is not asked again.
      if ((error as {code?: unknown} | null)?.code !== "unauthorized") {
        const delay = this.retryDelay;
        this.retryDelay = Math.min(ViewFeed.longestRetryDelay, delay * 2);
        this.retryTimer = this.timers.set(() => {
          this.retryTimer = undefined;
          if (epoch !== this.era) return;
          // Forgetting the connection makes the same one followed again, from the start.
          this.current = undefined;
          this.follow(this.followed);
        }, delay);
        console.debug("[ha_network_center] Subscription retry scheduled", delay);
      }
      console.warn("[ha_network_center] Could not subscribe to topology updates");
      this.broken = true;
      this.guard("failure", () => this.handlers.failure());
    });
    return true;
  }

  /** Runs a handler of the view; its failure is logged by its type and the feed goes on. */
  private guard(handler: "reset" | "failure", run: () => void) {
    try {
      run();
    } catch (error) {
      console.warn("[ha_network_center] A view failed to handle its feed: handler=%s error=%s", handler,
        (error as Error | null)?.name ?? "Error");
    }
  }

  /**
   * Ends the subscription and any retry. The last revision stays readable; a later
   * `follow` opens a new subscription, even on the same connection.
   */
  stop() {
    this.timers.clear(this.retryTimer);
    this.retryTimer = undefined;
    this.retryDelay = ViewFeed.firstRetryDelay;
    this.era++;
    if (this.current) console.debug("[ha_network_center] Disconnected panel updates");
    this.unsubscribe?.();
    this.unsubscribe = undefined;
    this.current = undefined;
  }
}
