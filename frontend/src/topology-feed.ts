// Shared WebSocket feed: one server subscription per Home Assistant connection,
// fanned out to every open card and reopened after the integration reloads.

const topologyFeeds = new WeakMap<TopologyHass["connection"], SharedFeed>();

async function subscribeTopology(hass: TopologyHass, listener: SnapshotListener) {
  const connection = hass.connection;
  let feed = topologyFeeds.get(connection);
  if (!feed) {
    const created: SharedFeed = { listeners: new Set([listener]), ready: Promise.resolve() };
    topologyFeeds.set(connection, created);
    let epoch = 0;
    let recovering = false;
    let newestRevision = 0;
    const active = () => topologyFeeds.get(connection) === created && created.listeners.size > 0;
    const publish = (snapshot: Snapshot, delta?: SnapshotDelta) => {
      created.latest = snapshot;
      // One card that fails to draw never keeps the revision from the others.
      for (const receive of created.listeners) {
        try {
          receive(snapshot, delta);
        } catch (error) {
          console.warn("[ha_network_center] A view failed on a topology revision: error=%s", (error as Error | null)?.name ?? "Error");
        }
      }
    };
    const recover = async (generation: number) => {
      recovering = true;
      let delay = 250;
      while (generation === epoch && created.listeners.size) {
        try {
          const full = await hass.callWS<Snapshot>({type:"ha_network_center/get_topology", schema_version:1});
          if (generation !== epoch || !created.listeners.size) return;
          if (full.revision >= newestRevision) {
            recovering = false;
            publish(full);
            return;
          }
        } catch {
          console.debug("[ha_network_center] Retrying topology synchronization");
        }
        await new Promise(resolve => window.setTimeout(resolve, delay));
        delay = Math.min(delay * 2, 5000);
      }
    };
    const receive = (event: Snapshot | SnapshotDelta | SubscriptionEnd) => {
      if ("unloaded" in event) {
        // The integration was unloaded or reloaded: the server already ended this
        // subscription, so open a new one on the next runtime and keep every listener.
        created.close = undefined;
        epoch++;
        recovering = false;
        console.debug("[ha_network_center] Integration unloaded; subscribing again");
        void reopen();
        return;
      }
      if (!("base_revision" in event)) {
        epoch++;
        recovering = false;
        newestRevision = event.revision;
        publish(event);
        return;
      }
      const previous = created.latest;
      if (previous && event.revision <= previous.revision) return;
      newestRevision = Math.max(newestRevision, event.revision);
      if (recovering) return;
      if (!previous || previous.revision !== event.base_revision) {
        console.debug("[ha_network_center] Recovering a skipped topology revision");
        void recover(epoch);
        return;
      }
      const nodes = Object.keys(event.node_changes).length ? previous.nodes.map(node =>
        Object.hasOwn(event.node_changes, node.node_id) ? {...node, ...event.node_changes[node.node_id]} : node) : previous.nodes;
      publish({...previous, ...event.changes, nodes, revision:event.revision}, event);
    };
    const open = async () => {
      const close = await connection.subscribeMessage<Snapshot | SnapshotDelta | SubscriptionEnd>(
        receive, {type:"ha_network_center/subscribe_topology", schema_version:1, incremental:true});
      // Every listener may have left while the request was pending.
      if (active()) created.close = close;
      else close();
    };
    const reopen = async () => {
      // Setting up the next runtime takes a moment; it reports not_loaded until then.
      let delay = 500;
      while (active() && !created.close) {
        await new Promise(resolve => window.setTimeout(resolve, delay));
        if (!active()) return;
        try {
          await open();
          return;
        } catch {
          console.debug("[ha_network_center] Topology subscription retry scheduled", delay);
          delay = Math.min(delay * 2, 30000);
        }
      }
    };
    created.ready = open();
    feed = created;
  } else {
    feed.listeners.add(listener);
    if (feed.latest) listener(feed.latest);
  }
  try {
    await feed.ready;
    return () => {
      if (feed.listeners.delete(listener) && !feed.listeners.size) {
        topologyFeeds.delete(connection);
        feed.close?.();
        feed.close = undefined;
      }
    };
  } catch (error) {
    if (topologyFeeds.get(connection) === feed) topologyFeeds.delete(connection);
    feed.listeners.delete(listener);
    throw error;
  }
}
