const workshopStyles = `
  /* Administration: a row of section tabs, then one section at a time. */
  .nc-workshop {display:grid;gap:16px;container-type:inline-size}
  .nc-workshop-nav {display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;padding-block:2px}
  .nc-workshop-nav button {flex:none;display:inline-flex;align-items:center;gap:8px;min-height:40px;padding:0 16px;border:0;border-radius:12px;
    font:inherit;font-size:var(--nc-font-m);color:var(--secondary-text-color);background:transparent;cursor:pointer}
  .nc-workshop-nav button[aria-selected=true] {color:var(--primary-text-color);
    background:color-mix(in srgb,var(--topology-accent) 16%,transparent)}
  .nc-workshop-nav button:focus-visible {outline:2px solid var(--primary-color);outline-offset:-2px}
  /* The count of the devices to sort is a command beside its section, out of the list of sections. */
  .nc-workshop-tabs {display:contents}
  .nc-workshop-tabs [data-tab=import] {order:2}
  .nc-workshop-nav .nc-workshop-sort {order:1;min-height:28px;align-self:center;margin-inline:-2px 4px;padding:0 10px;border-radius:14px;font-size:var(--nc-font-s);
    font-variant-numeric:tabular-nums;color:var(--primary-text-color);background:color-mix(in srgb,var(--primary-text-color) 8%,transparent)}
  .nc-workshop-nav .nc-workshop-sort[hidden] {display:none}
  .nc-workshop-nav .nc-workshop-sort:hover {background:color-mix(in srgb,var(--primary-text-color) 14%,transparent)}
  .nc-workshop-count {min-width:20px;padding:0 6px;border-radius:10px;font-size:var(--nc-font-s);font-variant-numeric:tabular-nums;
    text-align:center;color:var(--primary-text-color);background:color-mix(in srgb,var(--primary-text-color) 8%,transparent)}
  .nc-workshop-count[data-alert] {color:var(--primary-text-color);background:color-mix(in srgb,var(--topology-warning,#f0a020) 18%,transparent)}
  .nc-workshop-panel {margin:0;padding:0;border:0;border-radius:0;min-width:0}
  .nc-workshop-panel[hidden] {display:none}
  .nc-workshop-empty {margin:0;padding:16px;color:var(--secondary-text-color)}
  .nc-workshop-box {display:grid;grid-template-columns:minmax(0,1fr);gap:12px;align-content:start;margin:0;padding:20px;border-radius:20px;min-width:0;
    background:var(--card-background-color,Canvas);border:1px solid var(--divider-color)}
  [role="tabpanel"] > .nc-workshop-box + .nc-workshop-box {margin-block-start:12px}
  /* The date of the last export stands under the title of its section. */
  .nc-workshop-box > details > summary {flex-wrap:wrap}
  .nc-workshop-box > details > summary .section-state {flex:1 0 100%;order:3;margin:0}
  .nc-workshop-box h3 {margin:0;font-size:var(--nc-font-l);font-weight:500}
  .nc-workshop-box p {margin:0}
  .nc-link {padding:0;border:0;background:transparent;font:inherit;font-weight:500;text-align:start;color:var(--lt-accent-ink,var(--topology-accent));
    cursor:pointer;overflow-wrap:anywhere;min-block-size:24px}
  .nc-link:hover {text-decoration:underline}
  .nc-link:focus-visible {outline:2px solid var(--primary-color);outline-offset:2px;border-radius:4px}
  /* To do: two groups of cards, one per problem: what is wrong on the left, what settles it on the right. */
  .nc-workshop-panel[data-tab=todo]:not([hidden]) {display:grid;grid-template-columns:minmax(0,1fr);gap:20px}
  .nc-todo-group {display:grid;grid-template-columns:minmax(0,1fr);gap:10px;margin:0;padding:0;border:0}
  .nc-todo-group > h3 {margin:0;letter-spacing:.04em;text-transform:uppercase}
  .nc-todo-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,26rem),1fr));gap:12px}
  .nc-todo-card {display:flex;flex-wrap:wrap;align-items:center;gap:10px 16px;padding:14px 16px;border-radius:16px;min-width:0;
    background:var(--card-background-color,Canvas);border:1px solid var(--divider-color)}
  .nc-todo-card:is([data-tone=warning],[data-tone=critical]) {border-inline-start:4px solid var(--warning-color,#b17822)}
  .nc-todo-card[data-tone=critical] {border-inline-start-color:var(--topology-critical)}
  .nc-todo-card > div:first-child {flex:1 1 14rem;min-width:0;display:grid;gap:4px}
  .nc-todo-card h4 {margin:0;font-size:var(--nc-font-m);font-weight:500;line-height:20px;overflow-wrap:break-word}
  .nc-todo-card p {margin:0;font-size:var(--nc-font-s);line-height:18px;color:var(--secondary-text-color);overflow-wrap:break-word}
  .nc-todo-actions {display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .nc-todo-actions a.nc-button {text-decoration:none}
  .nc-todo-image {position:relative;display:grid;gap:6px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-todo-image code {padding:6px 10px;border-radius:8px;overflow-wrap:anywhere;user-select:all;color:var(--primary-text-color);
    background:color-mix(in srgb,var(--primary-text-color,#212121) 7%,transparent)}
  .nc-copy-source {position:absolute;inset:0 auto auto 0;inline-size:1px;block-size:1px;padding:0;border:0;opacity:0}
  /* The window of a finding: each equipment with what is known of it, then its command. */
  .nc-todo-list {margin:0;padding:0;border:0;list-style:none;display:grid}
  .nc-todo-list li {display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;padding-block:10px;border-top:1px solid var(--divider-color)}
  .nc-todo-list li > span {flex:1 1 12rem;min-width:0;display:grid;justify-items:start;gap:2px;overflow-wrap:anywhere}
  .nc-todo-list li small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  /* Equipment: a table on a wide screen, two lines per record on a phone. */
  .nc-table-box {display:grid;border-radius:20px;overflow:clip;background:var(--card-background-color,Canvas);
    border:1px solid var(--divider-color)}
  /* The selection bar stands under the rows and stays at the bottom of the view while the
     table scrolls: it takes no row away above the table and stays in reach deep in the list. */
  .nc-selection-bar {display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px 20px;position:sticky;bottom:0;z-index:1;
    background:color-mix(in srgb,var(--topology-accent) 12%,var(--card-background-color,Canvas));
    border-block:1px solid var(--divider-color);box-shadow:0 -4px 12px -8px rgb(0 0 0 / .45)}
  .nc-selection-bar[hidden] {display:none}
  .nc-selection-bar > span:first-of-type {flex:1 1 6rem;font-weight:500}
  .nc-selection-bar > span:first-of-type > .nc-link {text-align:start;font-weight:500}
  .nc-selection-commands {display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .nc-selection-bar > .nc-button:is(.nc-selection-clear,.nc-selection-actions) {display:none}
  .nc-selection-bar > .nc-selection-clear {min-width:44px;padding:0;color:inherit}
  /* On a phone the bar keeps one line, two with larger text, and its commands open as a list. */
  @container (max-width:760px) {
    .nc-selection-bar {padding:8px 12px}
    .nc-selection-bar > span:first-of-type {flex:1 1 auto;min-width:0}
    .nc-selection-commands {display:none}
    .nc-selection-bar > .nc-button:is(.nc-selection-clear,.nc-selection-actions) {display:inline-flex;flex:none}
  }
  .nc-table {display:grid}
  .nc-row {display:grid;grid-template-columns:44px minmax(10rem,1.3fr) minmax(8.5rem,.8fr) minmax(9rem,1.2fr) minmax(9rem,1.1fr) minmax(7rem,1fr);
    align-items:center;gap:8px;min-height:56px;padding:6px 20px 6px 8px;border-top:1px solid var(--divider-color);font-size:var(--nc-font-m)}
  .nc-row[data-selected] {background:color-mix(in srgb,var(--topology-accent) 8%,transparent)}
  .nc-row-head {min-height:40px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-row > div:first-child {display:flex;justify-content:center}
  .nc-row input[type=checkbox] {width:20px;height:20px;margin:0;accent-color:var(--topology-accent)}
  /* Touch: check boxes and radio buttons keep a target of at least 24 px. */
  @media (pointer:coarse),(max-width:600px) {
    input:is([type=checkbox]:not([role=switch]),[type=radio]) {min-width:24px;min-height:24px}
  }
  .nc-cell-name {display:grid;gap:2px;min-width:0;padding-inline-start:calc(var(--depth,0) * 12px)}
  .nc-cell-name small,.nc-row-head {overflow-wrap:anywhere}
  .nc-cell-name small,:is(.nc-cell-addresses,.nc-cell-tracking) small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* The addresses: the IP address over the MAC address, in figures of one width. */
  .nc-cell-addresses {display:grid;gap:2px;font-size:var(--nc-font-s);font-variant-numeric:tabular-nums}
  .nc-cell-tracking {display:grid;gap:4px;justify-items:start}
  .nc-cell-seen {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-seen-by {min-height:32px;min-width:24px;padding:0;border:0;background:transparent;font:inherit;color:inherit;text-align:start;cursor:pointer;
    text-decoration:underline dotted;text-underline-offset:3px}
  .nc-seen-by:hover {color:var(--lt-accent-ink,var(--topology-accent))}
  .nc-seen-by:focus-visible {outline:2px solid var(--topology-accent);outline-offset:2px;border-radius:4px}
  /* The state of a device, the same label in every state of the list. */
  .device-state {display:inline-flex;align-items:center;min-height:22px;padding:0 10px;border-radius:11px;font-size:var(--nc-font-s);white-space:nowrap;
    color:var(--primary-text-color);background:color-mix(in srgb,var(--secondary-text-color) 16%,transparent)}
  .device-state[data-state=supervise] {background:color-mix(in srgb,var(--topology-accent) 20%,transparent)}
  .device-state[data-state=maintenance] {background:color-mix(in srgb,var(--info-color,#039be5) 20%,transparent)}
  .device-state[data-state=sort] {background:color-mix(in srgb,var(--warning-color,#b17822) 24%,transparent)}
  /* Inside the list of devices the table of the configured equipment is one of its states, not a card of its own. */
  .inventory-results > .nc-table-box {border:0;border-radius:0;background:transparent;overflow:visible}
  .inventory-results .nc-row {padding-inline:0 8px}
  .inventory-results .nc-table-footer,.inventory-results .nc-selection-bar {padding-inline:12px}
  .inventory-results .nc-table-beyond {padding-inline:0}
  .nc-cell-parent[data-warning] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  .nc-row > div {min-width:0;overflow-wrap:anywhere}
  /* The updates of the equipment: what is to install, what is up to date, what nobody says. */
  .nc-workshop-panel[data-tab=equipment] > .wifi-inventory {box-sizing:border-box;padding:16px;border-radius:var(--lt-radius);background:var(--lt-raised)}
  .update-header {display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}
  .equipment-updates p {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .update-group {display:grid;grid-template-columns:minmax(0,1fr);gap:10px;padding:14px 16px;border-radius:14px;border-inline-start:3px solid transparent;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 4%,transparent)}
  .update-group[data-tone=warning] {border-inline-start-color:var(--warning-color,#b17822)}
  .update-group[data-tone=good] {border-inline-start-color:var(--success-color,#43a047)}
  .update-group h4 {margin:0;font-size:var(--nc-font-m);font-weight:500}
  /* The columns are those of the table, so that every line follows its head. */
  .update-table {display:grid;grid-template-columns:minmax(10rem,1.4fr) minmax(7rem,1fr) minmax(7rem,1fr) auto;column-gap:12px}
  .update-row {display:grid;grid-column:1 / -1;grid-template-columns:subgrid;align-items:center;
    min-height:44px;padding:4px 0;border-top:1px solid var(--divider-color);font-size:var(--nc-font-m)}
  .update-row > div {min-width:0;overflow-wrap:anywhere}
  .update-head {min-height:32px;border-top:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .update-name {display:grid;justify-items:start;gap:2px}
  .update-name small,.update-version small,.update-device small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .update-version small {display:none}
  .update-action {display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:4px 8px}
  .update-devices {display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;border:0;list-style:none}
  .update-devices li {max-width:100%;margin:0;padding:0}
  .update-device {display:inline-flex;flex-wrap:wrap;align-items:baseline;align-content:center;gap:0 8px;max-width:100%;min-height:32px;padding:5px 12px;border:0;border-radius:16px;
    font:inherit;font-size:var(--nc-font-s);text-align:start;overflow-wrap:anywhere;color:var(--primary-text-color);cursor:pointer;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 7%,transparent)}
  .update-device:hover {background:color-mix(in srgb,var(--topology-accent) 16%,transparent)}
  .update-device:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  @container (max-width:760px) {
    .update-head {display:none}
    .update-table {grid-template-columns:minmax(0,1fr)}
    .update-row {grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:4px 12px;padding:10px 0}
    .update-row > div:first-child,.update-row > div:last-child {grid-column:1 / -1}
    .update-version {display:grid;gap:2px}
    .update-version small {display:block}
    .update-action {display:grid;justify-items:start}
    .update-action > .nc-button {margin-inline-start:-12px}
  }
  .nc-table-footer {margin:0;padding:12px 20px;border-top:1px solid var(--divider-color);font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* The commands that stand under the table: quiet, on one line that wraps. */
  .nc-table-beyond {display:flex;flex-wrap:wrap;gap:4px 12px;padding:4px 8px 8px}
  .nc-table-beyond .nc-button {white-space:normal;text-align:start}
  @container (max-width:760px) {
    .nc-row-head {display:none}
    .nc-row {grid-template-columns:36px minmax(0,1fr);grid-template-areas:"check name" ". addresses" ". parent" ". tracking" ". seen";
      gap:2px 8px;padding:10px 14px 10px 4px}
    .nc-row > div:nth-child(1) {grid-area:check;align-self:start;padding-top:2px}
    .nc-row > .nc-cell-name {grid-area:name;padding-inline-start:0}
    .nc-row > .nc-cell-addresses {grid-area:addresses;display:flex;flex-wrap:wrap;gap:0 8px}
    .nc-row > .nc-cell-parent {grid-area:parent;font-size:var(--nc-font-s)}
    .nc-row > .nc-cell-tracking {grid-area:tracking;display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding-block:2px}
    .nc-row > .nc-cell-seen {grid-area:seen}
    /* Nobody to name: the line is left out where each cell takes one. */
    .nc-row > .nc-cell-seen:not(:has(button)) {display:none}
  }
  /* The maintenance of the whole network, under the paused equipment. */
  .nc-network-pause {display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;padding:8px 12px 12px;font-size:var(--nc-font-s)}
  .nc-network-pause p {margin:0;color:var(--secondary-text-color)}
  .nc-network-pause strong {font-weight:500;color:var(--primary-text-color)}
  .nc-menu-rich {display:grid;gap:2px;padding-block:10px}
  .nc-menu-rich small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
`;
