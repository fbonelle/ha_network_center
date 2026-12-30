// Style sheet of the panel and its cards, inside their shadow root.
const panelStyleSheet = `
      :host([hidden]) {display:none!important}
      /* Out of sight, with its place kept, while the reader's language is on its way. */
      :host([data-language-pending]) {visibility:hidden}
      /* The browser's default heading and small text sizes fall between the 12, 14, 16 and 20 px
         steps; bring them onto the scale, below any rule that sets its own size. */
      :where(h3) {font-size:var(--nc-font-l)}
      :where(small) {font-size:var(--nc-font-s)}
      /* A title that receives focus when a record opens shows its ring to keyboard users only. */
      :where(h2,h3)[tabindex]:focus:not(:focus-visible) {outline:none}
      :host {display:block; color:var(--primary-text-color,CanvasText);
        --topology-surface:var(--ha-card-background,var(--card-background-color,Canvas));
        --topology-accent:var(--accent-color,var(--primary-color,LinkText));
        --topology-wire:var(--secondary-text-color,GrayText);
        --topology-positive:var(--success-color,var(--state-binary_sensor-connectivity-on-color,var(--topology-accent)));
        --topology-critical:var(--error-color,var(--state-unavailable-color,var(--topology-wire)));
        --topology-warning:var(--warning-color,var(--topology-wire));
        background:var(--topology-surface);
        border-radius:12px; padding:16px; font:inherit}
      h2 {margin:0 0 12px; font-size:var(--nc-font-l)}
      input {box-sizing:border-box; width:100%; margin-bottom:12px; padding:8px;
        color:inherit; background:var(--secondary-background-color); border:1px solid var(--divider-color)}
      ul {list-style:none; margin:0; padding-inline-start:12px; border-inline-start:1px solid var(--divider-color)}
      li {margin:6px 0; overflow-wrap:anywhere}
      small {color:var(--secondary-text-color)}
      nav {display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px}
      .device-controls:not([hidden]) {display:flex; flex-wrap:wrap; gap:6px; margin-bottom:12px}
      .device-controls input {flex:1 1 12rem; min-width:0; margin:0}
      .incident-controls:not([hidden]) {display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px}
      .device-controls select, .incident-controls select {margin:0; padding:5px 7px; border-radius:6px;
        color:inherit; background:var(--topology-surface); border:1px solid var(--divider-color); max-width:100%}
      :is(.device-controls,.incident-controls) select.filter-source,.device-controls[data-search-only] .filter-chips {display:none}
      /* Filter chips: a wrapped row under the search, one group per filter. */
      .filter-chips {flex:1 1 100%; display:flex; flex-wrap:wrap; gap:6px 14px}
      .filter-chips:empty {display:none}
      .filter-chip-group {display:flex; flex-wrap:wrap; align-items:center; gap:6px}
      /* Each criterion is a labelled group; a rule separates it from the previous one. */
      .filter-group-label {font-size:var(--nc-font-s); font-weight:600; letter-spacing:.06em; text-transform:uppercase;
        color:var(--secondary-text-color); margin-inline-end:4px}
      .filter-chip-group + .filter-chip-group, .incident-controls > .incident-chips {padding-inline-start:14px; border-inline-start:1px solid var(--divider-color)}
      @container (max-width:520px) {
        .filter-chips {flex-direction:column; gap:10px}
        /* Chips wrap instead of scrolling out of sight at the edge of a phone screen. */
        .filter-chip-group {flex-wrap:wrap}
        .filter-group-label {flex:none}
        .filter-chip-group + .filter-chip-group {padding-inline-start:0; border-inline-start:0; padding-block-start:10px; border-block-start:1px solid var(--divider-color)}
      }
      .quality-page > details > summary {display:none}
      /* The list of devices, in the Devices section of Administration. On a screen with the room,
         what stands above the list stays in place and the list alone scrolls: its scrollbar runs
         along it only. Elsewhere, on a phone, the whole page scrolls, the list keeping no height of its own. */
      @media (min-height:560px) {
        @container (min-width:740px) {
          .administration:has(> .nc-workshop > .nc-workshop-panel[data-tab=equipment]:not([hidden]) .inventory-results):not([hidden]) {display:flex;flex-direction:column;overflow:hidden}
          .administration > .nc-workshop:has(> .nc-workshop-panel[data-tab=equipment]:not([hidden]) .inventory-results) {flex:0 1 auto;min-height:0;display:flex;flex-direction:column}
          .nc-workshop-panel[data-tab=equipment]:has(.inventory-results):not([hidden]),
          .nc-workshop-panel[data-tab=equipment]:has(.inventory-results) :is(.wifi-inventory,.inventory-body,.inventory-main) {flex:0 1 auto;min-height:0;display:flex;flex-direction:column}
          .administration > .nc-workshop > .nc-workshop-nav,.nc-workshop-panel[data-tab=equipment] .inventory-top {flex:none}
          .nc-workshop-panel[data-tab=equipment] .inventory-results {flex:0 1 auto;min-height:0;margin-inline:-4px;padding-inline:4px;overflow:auto;overscroll-behavior:contain}
        }
      }
      /* The Quality tab is a page of its own: its title heads it, and its cards stand on the page. */
      .administration.quality-page > details.quality {padding:0;background:none}
      .administration.quality-page > details.quality > summary {display:none}
      .quality-page .quality-title {display:block}
      .filter-chip {display:inline-flex; align-items:center; gap:6px; min-height:30px; padding:4px 12px; border-radius:16px;
        border:1px solid var(--divider-color); background:transparent; font-size:var(--nc-font-s); cursor:pointer}
      .filter-chip small {color:var(--secondary-text-color); font-variant-numeric:tabular-nums}
      .filter-chip:hover {background:var(--lt-raised)}
      .filter-chip[aria-pressed="true"] {border-color:transparent;
        color:color-mix(in srgb,#000 80%,var(--topology-accent)); background:var(--topology-accent)}
      .filter-chip[aria-pressed="true"] small {color:inherit}
      .filter-chip:focus-visible {outline:2px solid var(--primary-color); outline-offset:1px}
      /* On a phone, tighter chips keep a label and its three choices on one 360–390 px line,
         whatever the width of the fallback font; the 30 px touch height is unchanged. */
      @container (max-width:520px) {.filter-chip {padding-inline:9px}}
      .incident-meta {display:block; margin-top:3px; color:var(--secondary-text-color); font-size:var(--nc-font-s)}
      button {font:inherit; color:inherit; background:var(--secondary-background-color);
        padding:5px 10px; border:1px solid var(--divider-color); border-radius:6px}
      details {margin:16px 0}
      .card-header {display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between;
        gap:6px 14px; min-height:68px; padding:8px 12px; box-sizing:border-box; margin-block-end:12px;
        border-bottom:2px solid var(--topology-accent); border-radius:10px 10px 0 0;
        background:color-mix(in srgb,var(--topology-surface) 93%,var(--topology-accent))}
      .card-header[hidden] {display:none}
      .card-header.plain {background:var(--topology-surface);border-bottom:1px solid var(--divider-color)}
      .card-header h2,.card-header p {margin:0}
      .card-header > p {font-size:var(--nc-font-s);color:var(--secondary-text-color);max-width:50%;overflow-wrap:anywhere}
      .card-title {display:flex;align-items:center;gap:8px}
      .card-signal {display:grid;place-items:center;flex-shrink:0;width:34px;height:34px;border-radius:50%;
        color:var(--primary-text-color);font-weight:bold;background:color-mix(in srgb,var(--topology-accent) 17%,var(--topology-surface))}
      .card-signal {position:relative}
      .card-signal ha-icon {--mdc-icon-size:20px}
      .card-signal::after {content:"";position:absolute;right:0;bottom:0;width:8px;height:8px;
        border-radius:50%;border:2px solid var(--topology-surface);
        background:var(--status-tone,var(--topology-wire))}
      @container (max-width:340px) {.card-header > p {max-width:100%;padding-block-end:4px}}
      [data-health="ok"],[data-health="online"] {--status-tone:var(--topology-positive)}
      [data-health="offline"],[data-health="down"],[data-health="unreachable"] {--status-tone:var(--topology-critical)}
      [data-health="degraded"] {--status-tone:var(--topology-warning)}
      .card-tree {padding-inline-start:0;border-inline-start:0}
      .card-tree ul {border-inline-start:1px dashed var(--divider-color);margin-inline-start:12px;padding-inline-start:10px}
      .device-row {display:flex; align-items:center; gap:6px; min-width:0;
        border:1px solid var(--divider-color); border-radius:8px; padding:3px 7px}
      .device-row button.device-label {border:0;background:transparent;text-align:start;padding:3px;min-width:0;flex:1}
      .device-label-text {display:inline-block;max-width:calc(100% - 22px);overflow:hidden;
        text-overflow:ellipsis;white-space:nowrap;vertical-align:middle}
      .wifi-tiles {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(175px,100%),1fr));gap:8px;padding:0;border:0}
      .wifi-tile {display:grid;text-align:start;gap:5px;width:100%;min-height:76px;overflow-wrap:anywhere}
      .wifi-tile strong {display:flex;align-items:center;gap:8px}
      .wifi-badge {display:grid;place-items:center;width:28px;height:28px;flex-shrink:0;border-radius:50%;
        background:color-mix(in srgb,var(--status-tone,#167496) 24%,var(--card-background-color,Canvas))}
      .wifi-tile .status-pill {justify-self:start}
      .radio-band {display:inline-flex;align-items:center;flex:none;white-space:nowrap;
        border:1px solid color-mix(in srgb,currentColor 32%,transparent);border-radius:999px;
        padding:1px 5px;font-family:inherit;
        font-weight:600;font-size:var(--nc-font-s);line-height:1.3;color:var(--primary-text-color);
        background:color-mix(in srgb,var(--band-tone,var(--secondary-text-color)) 18%,var(--topology-surface));
        font-variant-numeric:tabular-nums}
      .radio-band > ha-icon {--mdc-icon-size:12px;display:inline-flex;width:12px;height:12px;margin-inline-end:3px}
      .radio-band[data-band="2.4"] {--band-tone:var(--info-color,#4391bf)}
      .radio-band[data-band="5"] {--band-tone:var(--purple-color,#a087c7)}
      .radio-band[data-band="6"] {--band-tone:var(--teal-color,#36a49f)}
      .diagram-kind .radio-band {position:absolute;left:70%;top:-2px;z-index:1}
      .diagram-node.labels-hidden .radio-band {left:52%}
      .wifi-tile strong {flex-wrap:wrap}
      .detached-group button {display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap}
      @container (max-width: 340px) {.card-tree ul {margin-inline-start:5px;padding-inline-start:5px}}
      :host {container-type:inline-size}
      :host([data-embedded]) {height:auto;padding:0}
      /* The view that shows a record as a window takes no room: its record is a dialog. */
      :host([data-record-window]) {position:fixed!important;inset:0 auto auto 0;width:0!important;height:0!important;min-height:0!important;flex:none!important;overflow:hidden}
      :host([data-record-window]) :is(.card-header,.workspace) {display:none}
      .panel-workspace[hidden], .administration[hidden] {display:none!important}
      .administration:not([hidden]) {display:grid;grid-template-columns:minmax(0,1fr);gap:12px;margin-block-start:16px}
      .administration > details > div:has(> label > select) {display:grid;gap:8px;max-width:48rem;padding-block:12px} .administration > details > div > label > select {max-width:100%}
      .administration > details {padding:0 12px;border:1px solid var(--divider-color);border-radius:10px}
      .administration > details[open] {padding-bottom:12px}
      .changes-area {padding:8px 16px}
      .changes-area[hidden] {display:none}
      .display-switch {display:flex;align-items:center;gap:10px;padding:8px 0;cursor:pointer}
      /* A block of settings read line by line: a name and what it says on the left, its command on the right. */
      .setting-rows {gap:0}
      .setting-rows > h4 {margin:0 0 8px;font-size:var(--nc-font-l,16px);font-weight:500}
      .setting-rows > :is(.display-switch,.source-setting) {border-block-start:1px solid var(--divider-color)}
      .setting-rows > :first-child {border-block-start:0}
      .setting-rows > .display-switch {display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 12px;min-height:44px;padding:10px 0}
      .setting-rows > [role=status]:not([hidden]) {padding-block:4px 8px}
      .setting-rows > [role=alert] {margin:0 0 8px}
      .setting-rows > [role=alert]:empty {display:none}
      .recipient-editor {display:grid;gap:8px;padding:0 0 12px}
      .recipient-editor[hidden] {display:none}
      .discovery-settings,.source-settings,.agent-settings {display:grid;grid-template-columns:minmax(0,1fr);gap:12px;min-width:0}
      .source-setting {display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;padding:10px 0;min-height:44px;box-sizing:border-box}
      .source-setting[hidden] {display:none}
      .source-setting .network-switch-text {flex:1 1 9rem;overflow-wrap:anywhere}
      .source-setting :is(.nc-button,select) {margin-inline-start:auto}
      .source-setting > select {flex:none;max-width:100%;min-height:36px;padding:4px 8px;font:inherit;font-size:var(--nc-font-m);
        color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:10px}
      /* The network sources: a search and three choices, then one folded block per group of the first page. */
      .source-tools {display:flex;flex-wrap:wrap;align-items:center;gap:10px 12px}
      .source-tools > .source-search {flex:1 1 16rem;margin:0;box-sizing:border-box;min-width:0;min-height:44px;padding:0 12px;border:1px solid var(--divider-color);
        border-radius:12px;font:inherit;color:inherit;background:transparent}
      .source-tools > .filter-chip-group {display:flex;flex-wrap:wrap;gap:6px}
      :is(.source-settings,.agent-settings) > [role=status]:empty {display:none}
      .source-block {min-width:0;margin:0;border:1px solid var(--divider-color);border-radius:16px;padding:0 20px}
      .source-block[hidden] {display:none}
      .source-block[open] {padding-bottom:10px}
      .source-block > summary {display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;align-items:center;gap:2px 14px;padding:14px 0;
        list-style:none;cursor:pointer}
      .source-block > summary::-webkit-details-marker {display:none}
      .source-block > summary > ha-icon {grid-row:1 / span 2;--mdc-icon-size:22px;color:var(--topology-accent)}
      .source-block-title {grid-column:2;grid-row:1;font-size:var(--nc-font-l,16px);font-weight:500;overflow-wrap:break-word}
      .source-block-names {grid-column:2;grid-row:2;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-size:var(--nc-font-s);font-weight:400;color:var(--secondary-text-color)}
      .source-block-names[data-attention] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
      .source-block-share {grid-column:3;grid-row:1 / span 2;font-weight:400;color:var(--secondary-text-color);font-size:var(--nc-font-s);font-variant-numeric:tabular-nums}
      .source-block > summary::after {content:"";grid-column:4;grid-row:1 / span 2;width:8px;height:8px;margin-inline:4px;border:solid var(--secondary-text-color);
        border-width:0 2px 2px 0;transform:translateY(-2px) rotate(45deg)}
      .source-block[open] > summary::after {transform:translateY(2px) rotate(-135deg)}
      .source-block > summary:focus-visible {outline:2px solid var(--primary-color);outline-offset:4px;border-radius:8px}
      .source-caption {margin:12px 0 0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
      .source-caption[hidden] {display:none}
      /* Two sources per line where the width allows, each with its mark, its name, what it says, then its switch. */
      .source-rows {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(21rem,100%),1fr));gap:0 32px;margin:6px 0 0;padding:0;border:0;list-style:none}
      .source-rows:empty {display:none}
      .agent-settings > .source-rows > li {border:0}
      .source-rows > li {display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-content:start;align-items:center;gap:2px 12px;min-width:0;min-height:44px;margin:0;
        padding:10px 0;border-block-start:1px solid var(--divider-color);overflow-wrap:anywhere}
      .source-rows > li[hidden] {display:none}
      .source-rows > li > label {display:contents;cursor:pointer}
      .source-rows > li strong {grid-column:2;grid-row:1;font-weight:400;font-size:var(--nc-font-m);cursor:pointer}
      .source-rows > li .source-mark {grid-column:1;grid-row:1}
      .source-rows > li input[role=switch] {grid-column:3;grid-row:1 / span 2}
      .source-rows > li > :is(small,div) {grid-column:2;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
      .source-rows > li small[data-trouble] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
      .source-block-settings > :first-child {margin-top:6px}
      .source-block-settings > :not([hidden]) {border-block-start:1px solid var(--divider-color)}
      .source-block-settings > .wifi-inventory > summary {padding:12px 0;cursor:pointer}
      @container (max-width:520px) {
        .source-block {padding-inline:14px}
        .source-block > summary {column-gap:12px}
        .source-block-names {white-space:normal;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2}
      }
      /* One card per agent: who it is and whether it is there, how it reaches Network Center, then its functions, two per line. */
      .agent-cards {display:grid;grid-template-columns:minmax(0,1fr);gap:16px}
      .agent-cards:empty {display:none}
      .agent-card {min-width:0;margin:0;padding:14px 18px;border:1px solid var(--divider-color);border-radius:16px;overflow-wrap:anywhere}
      .agent-card[data-attention] {border-color:color-mix(in srgb,var(--warning-color,#b17822) 70%,transparent)}
      .agent-head {display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;align-items:center;gap:4px 14px;padding-bottom:12px}
      .agent-head > ha-icon {--mdc-icon-size:26px;color:var(--secondary-text-color)}
      .agent-head h4 {margin:0;font-size:var(--nc-font-l,16px);font-weight:500;line-height:1.3}
      .agent-head small {display:block;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
      .agent-head > .agent-state {grid-column:4}
      .agent-loud {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
      .agent-state {display:inline-flex;align-items:center;gap:8px;min-height:28px;padding:0 12px;border:1px solid var(--divider-color);border-radius:14px;font-size:var(--nc-font-s);white-space:nowrap}
      .agent-state::before {content:"";width:8px;height:8px;border-radius:50%;background:var(--success-color,#43a047)}
      .agent-state[data-state=away]::before {border-radius:1px;transform:rotate(45deg);background:var(--warning-color,#b17822)}
      .agent-link {display:flex;align-items:center;gap:4px 12px;margin:0;padding-bottom:10px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
      .agent-link > ha-icon {flex:none;--mdc-icon-size:20px}
      .agent-link > span {flex:1 1 auto;min-width:0}
      :is(.agent-link[data-attention],.agent-away) {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
      .agent-away {margin:0;padding:12px 0 4px;font-size:var(--nc-font-m);border-block-start:1px solid var(--divider-color);line-height:1.45}
      .agent-functions {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(21rem,100%),1fr));gap:0 32px;margin:0;padding:0;border:0;list-style:none}
      .agent-functions > li {margin:0;display:grid;grid-template-columns:minmax(0,1fr) auto auto;align-content:center;align-items:center;gap:2px 14px;min-width:0;min-height:44px;padding:10px 0;
        border-block-start:1px solid var(--divider-color)}
      .agent-functions > li[data-function=wifi] {grid-column:1 / -1}
      .agent-functions > li > label {display:contents;cursor:pointer}
      .agent-functions strong {grid-column:1;grid-row:1;font-weight:400;font-size:var(--nc-font-m);cursor:pointer}
      .agent-functions > li[data-impossible] strong {color:var(--secondary-text-color)}
      .agent-functions small {grid-column:1;grid-row:2;font-size:var(--nc-font-s);color:var(--secondary-text-color);line-height:1.4}
      .agent-functions small[data-trouble] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
      .agent-functions input[role=switch] {grid-column:3;grid-row:1 / span 2}
      .agent-functions .agent-command {grid-column:2;grid-row:1 / span 2}
      .agent-command {display:inline-flex;align-items:center;gap:6px;min-height:32px;padding:0;border:0;background:none;font:inherit;font-size:var(--nc-font-s);font-weight:500;
        text-align:start;color:var(--lt-accent-ink,var(--primary-color));cursor:pointer}
      .agent-command:hover {text-decoration:underline}
      .agent-command:focus-visible {outline:2px solid var(--topology-accent);outline-offset:2px;border-radius:6px}
      .agent-command ha-icon {--mdc-icon-size:18px}
      .agent-add {justify-self:start;min-height:36px;font-size:var(--nc-font-m)}
      .agent-none {display:grid;gap:8px}
      .agent-none > :is(h4,p) {margin:0}
      .agent-none > h4 {font-size:var(--nc-font-l,16px);font-weight:500}
      .agent-none > p {font-size:var(--nc-font-m);color:var(--secondary-text-color);line-height:1.45}
      .agent-none > a {justify-self:start;min-height:28px;line-height:28px;color:var(--lt-accent-ink,var(--primary-color))}
      @container (max-width:640px) {
        .agent-card {padding-inline:14px}
        .agent-head > .agent-command {grid-column:2 / -1;grid-row:2;justify-self:start}
        .agent-functions .agent-command {grid-column:1;grid-row:3;justify-self:start}
        .agent-functions input[role=switch] {grid-column:3;grid-row:1 / span 2}
        .agent-link {flex-wrap:wrap}
        .agent-link > span {flex-basis:calc(100% - 40px)}
        .agent-link > .agent-command {margin-inline-start:32px}
      }
      /* The listeners of a source, one block each. */
      .source-listeners {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(24rem,100%),1fr));gap:12px}
      .source-listener {display:grid;grid-template-columns:minmax(0,1fr);align-content:start;gap:4px;min-width:0;padding:8px 12px;border:1px solid var(--divider-color);border-radius:8px;overflow-wrap:anywhere}
      .source-listener-head {display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 8px}
      .source-listener-state {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
      .source-listener[data-attention] {border-color:var(--warning-color,#f0b429);background:var(--lt-warning-bg,rgba(240,180,41,.14))}
      .source-listener[data-attention] .source-listener-state {font-weight:500;color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
      .source-listener small {grid-column:auto}
      .source-listener small.source-listener-behind {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
      .source-listener[data-attention] small {color:var(--primary-text-color)}
      /* The radio a listener follows: its caption, then a list that takes the width left, whole on a phone. */
      .source-listener-follow {display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px;min-width:0;margin-top:4px}
      .source-listener-follow select {flex:1 1 14rem;min-width:0;max-width:100%;min-height:36px;padding:4px 8px;font:inherit;font-size:var(--nc-font-m);
        color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:6px}
      .display-switch input {width:18px;height:18px;accent-color:var(--topology-accent)}
      /* Immediate controls are drawn as Home Assistant switches: a track with a knob. */
      .display-switch input[role="switch"] {appearance:none;flex:none;position:relative;width:40px;height:24px;margin:0;
        border-radius:12px;background:var(--switch-unchecked-track-color,var(--disabled-color,#7a7a7a));cursor:pointer;transition:background .15s}
      .display-switch input[role="switch"]::after {content:"";position:absolute;top:2px;left:2px;width:20px;height:20px;border-radius:50%;
        background:var(--switch-unchecked-button-color,#fafafa);transition:transform .15s}
      .display-switch input[role="switch"]:checked {background:var(--switch-checked-track-color,var(--topology-accent))}
      .display-switch input[role="switch"]:checked::after {transform:translateX(16px);background:var(--switch-checked-button-color,#fff)}
      .display-switch input[role="switch"]:disabled {opacity:.5;cursor:default}
      .display-switch input[role="switch"]:focus-visible {outline:2px solid var(--topology-accent);outline-offset:2px}
      @media (prefers-reduced-motion:reduce) {.display-switch input[role="switch"], .display-switch input[role="switch"]::after {transition:none}}
      .display-hint {margin:0;color:var(--secondary-text-color);font-size:var(--nc-font-s)}
      .options-link {justify-self:start;margin-top:10px;min-height:34px;padding:0 16px;border:0;border-radius:17px;font:inherit;font-weight:500;cursor:pointer;
        color:var(--lt-accent-ink,var(--primary-color));background:color-mix(in srgb,var(--topology-accent) 14%,transparent)}
      /* Detection, then retention: one fieldset under the other, one setting per row. */
      .supervision-fields {display:grid;grid-template-columns:minmax(0,1fr);gap:16px;margin-top:10px}
      .options-link:disabled {opacity:.5;cursor:default}
      .options-link:hover {background:color-mix(in srgb,var(--topology-accent) 22%,transparent)}
      /* Open incidents: a red count on the Incidents tab, pulsing while animations are on. Its red is
         darkened: white figures fall under 4.5:1 on the theme's own red. */
      nav button[data-alert] {display:inline-flex;align-items:center;gap:6px}
      .tab-alert {min-width:18px;height:18px;padding:0 5px;box-sizing:border-box;border-radius:9px;
        background:color-mix(in srgb,var(--error-color,#b94444) 80%,#000);color:#fff;font-size:var(--nc-font-s);font-weight:600;line-height:18px;text-align:center}
      /* An orange badge carries dark figures: white falls under 4.5:1 on the theme's orange. */
      .tab-alert[data-severity="minor"] {background:var(--warning-color,#b26a00);color:#000}
      @media (prefers-reduced-motion:no-preference) {
        :host(:not([data-no-animation])) .tab-alert {animation:lt-alert 2.4s ease-out infinite}
      }
      .diagram-tools {display:flex; align-items:center; flex-wrap:wrap; gap:6px; margin-block:8px}
      .diagram-viewport {position:relative; overflow:auto; max-height:60vh; border:1px solid var(--divider-color); border-radius:8px}
      .diagram-frame, .diagram-surface {position:relative; transform-origin:top left}
      .diagram-frame {overflow:clip;margin-inline:auto}
      .diagram-node {position:absolute; transform:translateX(-50%); width:var(--diagram-node-width,108px); min-height:38px;
        display:grid; justify-items:center; color:inherit; gap:3px; padding:0 2px 3px;
        background:transparent; border:1px solid transparent; z-index:2}
      .diagram-kind {position:relative; display:grid; place-items:center; box-sizing:border-box;
        width:42px;height:42px;border-radius:50%;color:var(--topology-accent);
        background:color-mix(in srgb,var(--topology-surface) 86%,var(--topology-accent))}
      .diagram-kind > ha-icon {--mdc-icon-size:22px}
      .diagram-dot {position:absolute; right:0; bottom:0; width:9px; height:9px; border-radius:50%;
        border:2px solid var(--topology-surface);background:var(--topology-wire)}
      .diagram-node[data-state="online"] .diagram-dot {background:var(--topology-positive)}
      :host([data-no-animation]) .diagram-dot, :host([data-no-animation]) .diagram-edge {animation:none!important}
      @media (prefers-reduced-motion:reduce) {
        .diagram-dot, .diagram-edge {animation:none!important}
      }
      .diagram-node[data-state="offline"] .diagram-dot,
      .diagram-node[data-state="unreachable"] .diagram-dot {background:var(--topology-critical)}
      .diagram-node.labels-hidden {width:48px}
      /* Packed Wi-Fi clients: one-line chips with the status dot, centred on their wire row. */
      .diagram-node.diagram-chip {display:flex; align-items:center; gap:8px; width:var(--diagram-chip-width); height:32px; min-height:0;
        box-sizing:border-box; padding:0 12px 0 10px; border-radius:16px; border:1px solid var(--divider-color);
        background:var(--topology-surface); transform:translate(-50%,5px)}
      .diagram-chip .diagram-kind {position:static; width:auto; height:auto; background:none; outline:none}
      .diagram-chip .diagram-kind > :not(.diagram-dot) {display:none}
      .diagram-chip .diagram-dot {position:static; flex:none; width:8px; height:8px; border:0}
      /* One line cut between words with an ellipsis; the full name stays in the chip's accessible name. */
      .diagram-node.diagram-chip strong {display:block; font-size:.8rem; text-align:start; white-space:nowrap; overflow:hidden;
        text-overflow:ellipsis; overflow-wrap:normal; word-break:normal; min-width:0}
      .diagram-chip small {display:none}
      .diagram-chip[aria-pressed="true"] {border-color:var(--topology-accent); box-shadow:0 0 0 1px var(--topology-accent)}
      .diagram-chip.parent-highlight {border-radius:16px}
      .diagram-node strong,.diagram-node small {max-width:100%;overflow:hidden; text-overflow:ellipsis;white-space:nowrap;
        background:var(--topology-ground,var(--topology-surface));font-size:var(--nc-font-s)}
      .diagram-node:is(.diagram-group,.diagram-chip) :is(strong,small) {background:none}
      .diagram-node {border:0;padding:0}
      .diagram-node strong {white-space:normal;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;line-height:1.12}
      .diagram-toggle {position:absolute;z-index:3;border-radius:12px;min-width:22px;min-height:22px;padding:1px 5px}
      [data-orientation="rows"] .diagram-node {transform:none;right:5px;width:auto;height:56px;
        display:grid;grid-template-columns:30px auto minmax(0,1fr);grid-template-rows:auto auto;gap:0 6px;
        align-content:center;align-items:center;justify-items:start;text-align:start}
      [data-orientation="rows"] .diagram-node.has-branch {right:44px}
      [data-orientation="rows"] .diagram-kind {height:30px;width:30px;grid-area:1/1/3/2}
      [data-orientation="rows"] .diagram-kind > ha-icon {--mdc-icon-size:20px}
      [data-orientation="rows"] .diagram-node strong {grid-area:1/2/2/4;font-size:var(--nc-font-m);line-height:1.2}
      [data-orientation="rows"] .diagram-node small {grid-area:2/3;font-size:12px;text-overflow:ellipsis}
      [data-orientation="rows"] .diagram-node > .radio-band {grid-area:2/2;font-size:max(12px,.75rem)}
      [data-orientation="rows"] .diagram-toggle {min-width:36px;min-height:36px}
      .diagram-wires {position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
      .diagram-wires path {fill:none;stroke:var(--topology-wire);stroke-width:2;stroke-linecap:round;opacity:1}
      .diagram-wires [data-medium="wifi"],.diagram-wires [data-medium="mesh"] {stroke-dasharray:6 5}
      .diagram-wires [data-medium="unknown"] {stroke-dasharray:1 5}
      .diagram-wires path.path-active,.diagram-wires path[data-traffic="active"] {stroke:var(--topology-accent)}
      .diagram-wires path[data-traffic="active"] {animation:diagram-flow 2s linear infinite}
      .diagram-wires path[data-traffic="active"]:is([data-medium="wired"],[data-medium="mixed"]) {
        animation:lt-breathe 4s ease-in-out infinite
      }
      @keyframes diagram-flow {to{stroke-dashoffset:-22}}
      /* One disclosure style everywhere: the title, then a chevron at the end that turns when open. */
      details > summary {cursor:pointer;padding:10px 0;list-style:none;display:flex;align-items:center;gap:10px;min-height:24px;font-weight:500}
      details > summary::-webkit-details-marker {display:none}
      details > summary::after {content:"";flex:none;margin-inline:auto 4px;width:7px;height:7px;
        border-inline-end:2px solid var(--secondary-text-color);border-block-end:2px solid var(--secondary-text-color);
        transform:rotate(45deg);transition:transform .15s}
      details[open] > summary::after {transform:rotate(-135deg)}
      @media (prefers-reduced-motion:reduce) {details > summary::after {transition:none}}
      .wifi-badge ha-icon,.detached-group button > ha-icon {--mdc-icon-size:18px}
      .detached-group button > ha-icon {margin-inline-end:5px}
      .detached-group {display:flex;gap:6px;flex-wrap:wrap;margin:6px 0 12px}
      .diagram-node[aria-pressed="true"] .diagram-kind {outline:2px solid var(--topology-accent);outline-offset:2px}
      .diagram-node:focus-visible {outline:2px solid var(--topology-accent);outline-offset:1px}
      .diagram-node {z-index:2}
      :host([data-compact]) .diagram-node[data-state="online"] small {display:none}
      :host([data-compact]) .diagram-node[data-state="offline"] small,
      :host([data-compact]) .diagram-node[data-state="unreachable"] small {color:color-mix(in srgb,var(--error-color,#b94444) 70%,var(--primary-text-color,#212121));font-weight:700}
      :host([data-compact]) .diagram-node[data-kind="internet"] {opacity:1}
      :host([data-compact]) .diagram-viewport {border:0}
      section {margin:12px 0; padding:12px; border:1px solid var(--divider-color); border-radius:8px}
      h3 {margin:0 0 8px}
      dl {display:grid; grid-template-columns:minmax(0, 1fr) minmax(0, 2fr); gap:5px 12px}
      dd {margin:0; overflow-wrap:anywhere}
      textarea {display:block; box-sizing:border-box; width:100%; min-height:8em; margin:8px 0;
        color:inherit; background:var(--secondary-background-color); border:1px solid var(--divider-color)}
      select {font:inherit; margin-inline-end:8px}
      button[aria-pressed="true"], .search-match {border-color:var(--primary-color)}
      .search-match {font-weight:bold}
      .filter-context {color:var(--secondary-text-color)}
      ${statusStyles}
      /* The panel and its embedded views follow the theme's card variables on their own element. */
      :host {box-sizing:border-box;border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--divider-color));
        border-radius:var(--ha-card-border-radius,14px);box-shadow:var(--ha-card-box-shadow,none)}
      .card-header.sober {min-height:0}
      .card-header.sober .card-signal {display:none}
      .card-header {min-height:56px;margin:-16px -16px 12px;padding:12px 16px;border-bottom:1px solid var(--divider-color)}
      .card-header > p:not([hidden]) {display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:6px;max-width:100%}
      .card-header small {flex-basis:100%;text-align:end}
      .card-signal {width:40px;height:40px}
      nav {gap:4px}
      nav button {background:transparent;border:0;border-radius:20px;padding:7px 12px}
      nav button[aria-pressed="true"] {background:color-mix(in srgb,var(--topology-accent) 14%,var(--topology-surface))}
      .device-row {border:0;border-bottom:1px solid var(--divider-color);border-radius:0;padding:4px}
      .device-label {display:flex;align-items:center;gap:8px}
      .device-label > ha-icon {flex:none;--mdc-icon-size:19px;border-radius:50%;padding:5px;background:color-mix(in srgb,var(--topology-accent) 12%,var(--topology-surface))}
      .diagram-kind > ha-icon {--mdc-icon-size:29px;color:var(--primary-text-color)}
      .diagram-node[data-state="offline"] .diagram-kind {background:color-mix(in srgb,var(--topology-critical) 13%,var(--topology-surface))}
      .incident-row {display:flex;flex-wrap:wrap;align-items:center;gap:5px 10px;border-bottom:1px solid var(--divider-color);padding:8px}
      .incident-row button {font-weight:600;background:transparent;border:0;padding:2px 8px}
      .incident-row > button:first-child {margin-inline-start:-8px}
      .incident-meta {flex-basis:100%}
      .incident-actions-hint {margin:12px 4px 0;color:var(--secondary-text-color);font-size:var(--nc-font-s)}
      .incident-row .incident-action {font-weight:500;padding:6px 14px;border:1px solid color-mix(in srgb,var(--topology-accent) 55%,transparent)}
      [data-incident-state][aria-pressed="true"] {background:color-mix(in srgb,var(--topology-accent) 14%,var(--topology-surface))}
      .view-content {min-width:0}
      .source-row {display:flex;align-items:center;gap:8px;padding:8px;overflow-wrap:anywhere}
      .source-toolbar {display:flex;align-items:center;flex-wrap:wrap;gap:.75rem;padding:.4rem 0}
      .wifi-inventory input[type=checkbox] {width:1.1rem;height:1.1rem;margin:0;padding:0;flex:none;accent-color:var(--primary-color)}
      .wifi-inventory label {display:inline-flex;align-items:center;gap:.4rem}
      /* Touch: check boxes and radio buttons keep a target of at least 24 px. */
      @media (pointer:coarse),(max-width:600px) {
        input:is([type=checkbox]:not([role=switch]),[type=radio]) {min-width:24px;min-height:24px}
      }
      .source-toolbar p {margin:0;color:var(--secondary-text-color)}
      .wifi-inventory table {width:100%;border-collapse:separate;border-spacing:0;font:inherit;text-align:start}
      .wifi-inventory tr.source-row {display:table-row}
      .wifi-inventory th,.wifi-inventory td {text-align:start;padding:.55rem .45rem;border-bottom:1px solid var(--divider-color);overflow-wrap:anywhere}
      .wifi-inventory th {position:sticky;top:0;background:var(--card-background-color);z-index:1}
      .wifi-inventory th button {padding:.25rem 0;background:transparent;border:0;color:inherit;font:inherit;cursor:pointer}
      .wifi-inventory small {display:block;color:var(--secondary-text-color)}
      .wifi-inventory td details {margin:0;padding:0;border:0}
      .wifi-inventory td summary {cursor:pointer;font-weight:600}
      /* Too narrow for three columns: each source takes a block, its name over its value and its state. */
      @container (max-width:34rem) {
        .wifi-inventory :is(table,thead,tbody) {display:block}
        .wifi-inventory :is(thead tr,tr.source-row) {display:flex;flex-wrap:wrap;align-items:center;gap:4px 16px;padding:8px 0;border-bottom:1px solid var(--divider-color)}
        .wifi-inventory :is(th,td) {position:static;padding:0;border:0;overflow-wrap:normal}
        .wifi-inventory td:first-child {flex:1 1 100%;min-width:0;overflow-wrap:anywhere}
        .wifi-inventory td:nth-child(2) {flex:1 1 auto}
      }
      .scroll-list {max-block-size:clamp(12rem,48dvh,48rem);overflow:auto;overscroll-behavior:contain}
      /* The table of the Wi-Fi entities reads with its page: its header stays at the top of it. */
      .wifi-inventory .scroll-list {max-block-size:none;overflow:visible}
      /* On a phone the overview reads as one page: its blocks follow the page scroll instead of
         scrolling inside it. Lists of equipment keep their own scroll. */
      @media (max-width:600px) {.scroll-list.overview-list {max-block-size:none;overflow:visible}}
      .inspector {box-sizing:border-box;min-width:0}
      .inspector-body {max-block-size:48dvh;overflow:auto;overscroll-behavior:contain}
      .inspector {padding:0;border-radius:var(--ha-card-border-radius,14px);background:var(--card-background-color)}
      .inspector-heading {display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:5px 10px;padding:14px;
        background:color-mix(in srgb,var(--primary-color) 6%,transparent);border-radius:inherit;border-end-start-radius:0;border-end-end-radius:0}
      .inspector-heading h3 {margin:0;line-height:1.25;font-size:var(--nc-font-m);overflow-wrap:anywhere}
      .inspector-icon {display:grid;place-items:center;border-radius:12px;width:40px;height:40px;
        color:var(--primary-color);background:color-mix(in srgb,var(--primary-color) 12%,var(--card-background-color))}
      .inspector-badges {grid-column:1/-1;display:flex;align-items:center;flex-wrap:wrap;gap:6px}
      /* The labels of the header share one shape: the status keeps its dot and its colour. */
      .inspector-badges > * {display:inline-flex;align-items:center;gap:6px;box-sizing:border-box;min-height:24px;margin:0;padding:0 10px;
        border:1px solid var(--divider-color);border-radius:999px;background:transparent;
        font-size:var(--nc-font-s);font-weight:400;line-height:1.5;white-space:nowrap}
      .inspector-badges > :not(.status-pill) {color:var(--primary-text-color)}
      .inspector-close {width:36px;height:36px;display:grid;place-content:center;align-self:start;border:0;border-radius:50%;padding:0;background:transparent;font-size:var(--nc-font-xl);color:var(--secondary-text-color)}
      .inspector-close:hover {background:var(--secondary-background-color)}
      .inspector-body {padding:0 14px 12px}
      .inspector-body[hidden] {display:none}
      /* The record's tabs, under its header: they wrap in a narrow column, so none waits out of sight. */
      .record-tabs {display:flex;flex-wrap:wrap;gap:0;padding:0 4px;border-bottom:1px solid var(--divider-color)}
      .record-tabs[hidden] {display:none}
      .record-tabs button {flex:none;min-height:40px;padding:0 6px;border:0;border-bottom:2px solid transparent;border-radius:0;
        background:transparent;color:var(--secondary-text-color);font:inherit;font-size:var(--nc-font-m);cursor:pointer}
      .record-tabs button[aria-selected=true] {color:var(--primary-text-color);border-bottom-color:var(--topology-accent)}
      .record-tabs button:focus-visible {outline:2px solid var(--topology-accent);outline-offset:-2px}
      /* The body shows the parts of the tab in view: the diagnostics hold both their own tab
         and the last 24 hours, each without the other's parts. */
      .inspector-body[data-tab]:not([data-tab=overview]) > :not(.equipment-diagnostic,.record-impact,.equipment-life,.record-tracking) {display:none}
      .inspector-body:is([data-tab=overview],[data-tab=tracking],[data-tab=impact],[data-tab=life]) > .equipment-diagnostic {display:none}
      .inspector-body:not([data-tab=impact]) > .record-impact {display:none}
      .inspector-body:is([data-tab=diagnostic],[data-tab=history]) > .equipment-diagnostic {border:0;padding:0;background:transparent}
      .inspector-body:is([data-tab=diagnostic],[data-tab=history]) > .equipment-diagnostic > summary {display:none}
      .inspector-body[data-tab=diagnostic] > .equipment-diagnostic > :is(h4,ol,p) {display:none}
      .inspector-body[data-tab=history] > .equipment-diagnostic > :is(button,div,details) {display:none}
      /* Settings and reviews shown as a window over the tab that asked for them. */
      .settings-window .nc-dialog-body {display:grid;gap:16px}
      .settings-window .nc-dialog-body > details > summary {display:none}
      .settings-window .nc-dialog-body > details {padding:0;border:0;background:none}
      .settings-window .nc-dialog-body > details > button {margin:12px 8px 0 0}
      .nc-issue-list {display:grid;gap:8px}
      .nc-issue-row {display:grid;gap:2px;padding:10px 12px;border:1px solid var(--divider-color);border-radius:var(--lt-radius);font:inherit;
        color:inherit;text-align:start;background:none;cursor:pointer}
      .nc-issue-row:hover {background:var(--lt-raised)}
      .nc-finding {display:grid;gap:4px;padding:10px 12px;border:1px solid var(--divider-color);border-radius:var(--lt-radius);
        border-inline-start:3px solid var(--warning-color,#b17822);overflow-wrap:anywhere}
      .nc-finding[data-seen] {border-inline-start-color:var(--divider-color)}
      .nc-finding strong {font-weight:500}
      .nc-finding strong[data-state]:not([data-state=""])::after {content:" · " attr(data-state);font-weight:400;color:var(--secondary-text-color)}
      .nc-finding p {margin:0}
      .nc-finding small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
      .nc-finding-actions {display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:4px}
      .nc-finding-actions .link-action {min-height:24px;padding:2px 0;border:0;background:none;font:inherit;color:var(--lt-accent-ink,var(--topology-accent));
        text-decoration:underline;cursor:pointer}
      .nc-finding-actions .secondary-action {margin-inline-start:auto}
      .source-row + .nc-finding, .nc-finding + .source-row, .nc-finding + .nc-finding {margin-top:8px}
      .nc-issue-row strong {font-weight:500}
      .nc-issue-row small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
      /* The tracking of an equipment in its record: the parts of a window in the place of the tab. What
         waits to be saved stays in sight at the foot of the tab, whatever its length. */
      .record-tracking {display:flex;flex-direction:column;gap:14px;margin:0;padding:14px 0 0;border:0;border-radius:0}
      .record-tracking [hidden] {display:none!important}
      .record-tracking > .nc-dialog-body {flex:none;overflow:visible;padding:0;gap:20px}
      .record-tracking :is(.nc-dialog-banner,.nc-dialog-result,.nc-dialog-effect) {margin:0}
      .record-tracking .nc-dialog-effect {max-height:none;overflow:visible}
      .record-tracking-foot {position:sticky;bottom:-14px;z-index:1;display:grid;gap:10px;margin:0 -14px -14px;padding-inline:14px;background:var(--card-background-color)}
      .record-tracking-foot:has(> :not([hidden]):not(.nc-dialog-footer),button) {padding-block:10px;border-top:1px solid var(--divider-color)}
      .record-tracking-foot > .nc-dialog-footer {padding:0;border:0;background:none}
      /* One way to commit at a time: while a change waits, its Save takes the place of the commands of the record. */
      .inspector:has(.record-tracking-foot button[data-kind=primary]) > .inspector-actions {display:none}
      /* The facts read in groups: a title, then rows of one height, a line between two rows. */
      :is(.inspector-facts dl,dl.inspector-facts) {grid-template-columns:minmax(0,1fr) minmax(0,1.35fr);margin:0;gap:0}
      .inspector-facts:empty {display:none}
      .inspector-facts > .fact-group {margin:0;padding:12px 0 0;border:0;border-radius:0;background:none;box-shadow:none}
      .fact-group h4 {margin:0 0 4px;font-size:var(--nc-font-s);font-weight:500;letter-spacing:.04em;text-transform:uppercase;color:var(--secondary-text-color)}
      .inspector-facts dt,.inspector-facts dd {padding:9px 0;border-top:1px solid var(--divider-color);line-height:1.35}
      .inspector-facts dt {padding-inline-end:12px}
      .fact-note {display:block;margin-top:2px;font-size:var(--nc-font-s);font-weight:400;color:var(--secondary-text-color)}
      .inspector dt {font-size:var(--nc-font-s);color:var(--secondary-text-color);overflow-wrap:anywhere}
      .inspector dd {font-size:var(--nc-font-m)}
      .inspector-note {display:block;margin-top:2px;font-size:var(--nc-font-s);font-weight:400;color:var(--secondary-text-color)}
      /* What a radio equipment broadcasts: one column per radio, one row per network name. */
      .record-radios {display:flex;flex-direction:column;gap:8px;padding-block:10px;border-bottom:1px solid var(--divider-color);min-width:0}
      .record-radios-head {display:flex;align-items:center;gap:8px;flex-wrap:wrap}
      .record-radios-head strong {font-weight:500}
      .record-radios-role {font-size:var(--nc-font-s);padding:2px 8px;border:1px solid var(--divider-color);border-radius:999px;
        color:var(--secondary-text-color)}
      .record-radios table {width:100%;border-collapse:collapse;font-size:var(--nc-font-s);table-layout:fixed}
      .record-radios :is(th,td) {padding:6px 4px;text-align:start;vertical-align:top;border-top:1px solid var(--divider-color);overflow-wrap:anywhere}
      .record-radios thead :is(th,td) {border-top:0}
      .record-radios thead th strong {display:block;font-weight:500;font-size:var(--nc-font-m)}
      .record-radios th small {display:block;font-weight:400;color:var(--secondary-text-color)}
      .record-radios tbody th {font-weight:500}
      .record-radios td[data-empty] {color:var(--secondary-text-color)}
      .record-radios :is(.record-radios-load,.record-radios-security)[data-tone=warning] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
      .record-radios-roaming {display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 8px;margin:0;font-size:var(--nc-font-s)}
      .record-radios-roaming strong {font-weight:500}
      .record-radios-roaming small {flex-basis:100%;font-size:inherit;color:var(--secondary-text-color)}
      .record-radios .record-radios-note {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
      .record-radios :is(.record-radios-none,.record-radios-proposed) {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
      .record-radios .record-radios-proposed {color:var(--lt-accent-ink,var(--topology-accent))}
      .record-radios > button {align-self:flex-start}
      :is(.record-ports,.record-path-rate) {display:flex;flex-direction:column;gap:8px;padding-block:10px;border-bottom:1px solid var(--divider-color);min-width:0}
      :is(.record-ports,.record-path-rate) .record-radios-none {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
      .record-ports > button {align-self:flex-start}
      /* On its tinted background the tag keeps the body text colour, which holds 4.5:1 in both themes. */
      .record-radios-role[data-tone=warning] {border-color:transparent;color:var(--primary-text-color);background:var(--lt-warning-bg,rgba(240,180,41,.22))}
      .record-ports-grid {display:grid;grid-template-columns:repeat(auto-fill,minmax(7.5rem,1fr));gap:6px;margin:0;padding:0;list-style:none}
      .record-ports-grid li {display:flex;flex-direction:column;gap:1px;min-width:0;padding:6px 8px;border:1px solid var(--divider-color);
        border-radius:10px;font-size:var(--nc-font-s);overflow-wrap:anywhere}
      .record-ports-grid li small {color:var(--secondary-text-color)}
      .record-ports-grid li[data-kind=used] {border-color:var(--topology-accent)}
      .record-ports-grid li[data-kind=uplink] {border-style:double;border-width:3px;border-color:var(--topology-accent)}
      .record-ports-grid li[data-kind=free] {border-style:dashed;color:var(--secondary-text-color)}
      .record-path-rate ol {display:flex;flex-direction:column;margin:0;padding:0;list-style:none}
      .record-path-rate li {display:flex;align-items:center;justify-content:space-between;gap:12px;padding:6px 8px;
        border-inline-start:3px solid var(--divider-color);font-size:var(--nc-font-s)}
      .record-path-rate li > span:first-child {display:flex;flex-direction:column;min-width:0;overflow-wrap:anywhere}
      .record-path-rate li > span:first-child > span {font-size:var(--nc-font-m)}
      .record-path-rate li small {color:var(--secondary-text-color)}
      .record-path-rate li > span:last-child {flex:none;font-variant-numeric:tabular-nums}
      .record-path-rate li[data-limit] {border-inline-start-color:var(--warning-color,#f0b429);background:var(--lt-warning-bg,rgba(240,180,41,.14))}
      .record-path-rate li[data-limit] > span:last-child {font-weight:500}
      .inspector-services {padding-block:12px 8px;border-bottom:1px solid var(--divider-color)}
      .inspector-services h4 {margin:0 0 4px;font-size:var(--nc-font-s);font-weight:500;letter-spacing:.04em;text-transform:uppercase;color:var(--secondary-text-color)}
      .inspector-services > div {display:flex;align-items:center;justify-content:space-between;gap:8px;padding:3px 0;overflow-wrap:anywhere}
      .equipment-diagnostic {overflow-wrap:anywhere}
      .equipment-diagnostic ol {padding-inline-start:1.3rem}
      .equipment-diagnostic li {margin-block:.45rem}
      .equipment-diagnostic li > :is(span,small) {display:block}
      .equipment-diagnostic li > small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
      .equipment-diagnostic li[data-routine=true] {opacity:.8}
      .equipment-diagnostic .diagnostic-group {border:0;border-radius:0;padding:0;margin:0;background:transparent;box-shadow:none}
      .equipment-diagnostic ol > li > time {margin-inline-end:8px}
      .diagnostic-group h5 {margin:10px 0 4px;font-size:var(--nc-font-s);color:var(--secondary-text-color);text-transform:none}
      .diagnostic-group p {margin:2px 0}
      /* The trackers read for the presence: one row each, the one that decides marked. */
      .diagnostic-trackers {width:100%;margin:6px 0 2px;border-collapse:collapse;table-layout:fixed;font-size:var(--nc-font-s)}
      .diagnostic-trackers caption {text-align:start;color:var(--secondary-text-color);padding-bottom:4px}
      .diagnostic-trackers th,.diagnostic-trackers td {padding:6px 6px 6px 0;border-top:1px solid var(--divider-color);text-align:start;vertical-align:top;overflow-wrap:anywhere;font-weight:400}
      .diagnostic-trackers thead th {color:var(--secondary-text-color);border-top:0}
      .diagnostic-trackers th:first-child {width:46%}
      .diagnostic-trackers th:last-child {width:24%}
      .diagnostic-trackers small {display:block;color:var(--secondary-text-color)}
      .diagnostic-trackers button {all:unset;cursor:pointer;color:var(--primary-color);overflow-wrap:anywhere;min-height:24px;display:inline-block}
      .diagnostic-trackers button:focus-visible {outline:2px solid var(--primary-color);outline-offset:2px}
      .diagnostic-trackers tr[data-decides] td:last-child {font-weight:500;color:var(--primary-color)}
      .equipment-diagnostic time {font-variant-numeric:tabular-nums}
      .diagnostic-fold {margin-block:6px}
      .diagnostic-fold summary {font-size:var(--nc-font-s);font-weight:600;color:var(--secondary-text-color)}
      .diagnostic-fold dl {grid-template-columns:minmax(0,1fr) minmax(0,1.4fr);margin:2px 0 12px;gap:7px 10px}
      /* One row of commands of one height: More on the left, the two commands always in view on the right. */
      .inspector-actions {display:flex;align-items:center;justify-content:flex-end;gap:8px;padding:10px 14px;border-top:1px solid var(--divider-color);
        position:sticky;bottom:0;z-index:1;background:var(--card-background-color,Canvas);border-end-start-radius:inherit;border-end-end-radius:inherit}
      .inspector-actions[hidden],.inspector-extras {display:none}
      .inspector-actions > button {flex:0 1 auto;min-width:0;box-sizing:border-box;height:36px;min-height:36px;padding-block:0;
        white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      /* A record too narrow for three commands keeps its row: Maintenance joins the menu behind More. */
      .inspector-actions[data-narrow] > .record-maintenance {display:none}
      .inspector-actions > .primary-action {border:1px solid transparent}
      .inspector-actions > .inspector-more {margin-inline-end:auto}
      a.issue-settings {font-size:var(--nc-font-s);color:var(--primary-color);text-decoration:none}
      a.issue-settings:hover {text-decoration:underline}
      a.issue-settings {display:inline-block;margin:0 0 8px}
      .detail-dialog {width:min(32rem,calc(100vw - 2rem));max-height:90dvh;box-sizing:border-box;
        color:var(--primary-text-color);background:var(--card-background-color,Canvas);border:1px solid var(--divider-color);
        border-radius:var(--ha-card-border-radius,14px);padding:0}
      .detail-dialog::backdrop {background:rgba(0,0,0,.45)}
      /* On a phone the details rise from the bottom of the screen, actions kept in reach. */
      @media (max-width:600px) {
        .detail-dialog {margin:auto 0 0;width:100vw;max-width:100vw;max-height:88dvh;border-radius:24px 24px 0 0;border-bottom:0}
        .detail-dialog .inspector-actions > button {height:44px;min-height:44px}
      }
      /* Shown as a window over a page of the panel, the record has the room its tabs take on one line. */
      @media (min-width:601px) {:host([data-record-window]) .detail-dialog {width:min(45rem,calc(100vw - 2rem))}}
      .detail-dialog[open] {display:flex;flex-direction:column}
      .detail-dialog .inspector {margin:0;border:0;min-height:0;display:flex;flex-direction:column}
      .detail-dialog .inspector-body {flex:0 1 auto;min-height:5rem;max-block-size:none}
      .network-group summary {cursor:pointer;color:var(--secondary-text-color);padding:6px}
      #lan-node-details {scroll-margin-block:80px}
      @container(max-width:739px) {.inspector[data-empty] {display:none}}
      @container(min-width:740px) {
        .workspace,.panel-workspace {--wide-inspector:1}
        :is(.panel-workspace,.workspace):has(> .inspector:not([hidden])) {display:grid;
          grid-template-columns:minmax(0,1fr) minmax(240px,32%);gap:16px;align-items:start}
        .inspector {margin:0}
      }
      /* Overview and infrastructure on a wide view: the blocks on the left, the record of the
         selected equipment on the right, over the whole height, so selecting never moves a block.
         The overview puts the information sources in the panel, then the access points under their routers,
         then what needs attention; the infrastructure is one table. Where the view has a height of
         its own, the lower block takes what is left of it and scrolls under its title, and the
         record scrolls under its tabs. */
      @container(min-width:740px) {
        .workspace:has(> .view-content > :is(.overview-list,.infrastructure-list)) {display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,32%);
          gap:16px;align-items:start;overflow:auto;overscroll-behavior:contain}
        /* A card without a set height: the blocks and the record are the cells of one grid, whose rows give the card its height. */
        :host(:not([data-embedded],[data-sized])) .workspace:has(> .view-content > .overview-list) {grid-template-rows:auto minmax(22rem,1fr)}
        :host(:not([data-embedded],[data-sized])) .workspace:has(> .view-content > .infrastructure-list) {grid-template-rows:minmax(22rem,1fr)}
        :host(:not([data-embedded],[data-sized])) .workspace:has(> .view-content > .overview-list) :is(.view-content,.overview-list,.overview),
        :host(:not([data-embedded],[data-sized])) .workspace:has(> .view-content > .infrastructure-list) :is(.view-content,.infrastructure-list) {display:contents}
        :host(:not([data-embedded],[data-sized])) .workspace:has(> .view-content > .overview-list) .overview-list > :not(.overview) {grid-column:1 / -1}
        .workspace .overview-access-points {grid-area:1 / 1;align-self:stretch}
        .workspace .overview-watch {grid-area:2 / 1;align-self:stretch}
        .workspace .infrastructure {grid-area:1 / 1;align-self:stretch}
        .workspace:has(> .view-content > .overview-list) > .inspector:not([hidden]) {grid-area:1 / 2 / 3 / 3;align-self:stretch}
        .workspace:has(> .view-content > .infrastructure-list) > .inspector:not([hidden]) {grid-area:1 / 2;align-self:stretch}
        /* A view with a height of its own: the blocks are one column beside the record, each side
           with a scroll of its own, so a record opens in view whatever the length of the list. The
           last block takes what is left of the height, and its list scrolls inside it. */
        :host(:is([data-embedded],[data-sized])) .workspace:has(> .view-content > :is(.overview-list,.infrastructure-list)) {grid-template-rows:minmax(0,1fr);overflow:hidden}
        :host(:is([data-embedded],[data-sized])) .workspace > .view-content:has(> :is(.overview-list,.infrastructure-list)) {grid-area:1 / 1}
        :host(:is([data-embedded],[data-sized])) .workspace:has(> .view-content > :is(.overview-list,.infrastructure-list)) > .inspector:not([hidden]) {grid-area:1 / 2}
        :host(:is([data-embedded],[data-sized])) .workspace :is(.overview,.infrastructure) {box-sizing:border-box;height:100%}
        :host(:is([data-embedded],[data-sized])) .workspace .overview > * {flex:none;order:0}
        :host(:is([data-embedded],[data-sized])) .workspace :is(.overview-watch,.infrastructure) {display:flex;flex-direction:column}
        :host(:is([data-embedded],[data-sized])) .workspace .overview > .overview-watch {flex:1 1 0;min-height:17rem}
        :host(:is([data-embedded],[data-sized])) .workspace .infrastructure {min-height:22rem}
        :host(:is([data-embedded],[data-sized])) .workspace :is(.overview-watch-lines,.infrastructure-rows) {flex:1 1 auto;min-height:0;overflow:auto;overscroll-behavior:contain}
        /* Too little height is left for that list (see fitColumn): its block grows with its lines and the column scrolls as a whole. */
        :host(:is([data-embedded],[data-sized])) .workspace .scroll-list[data-short] :is(.overview,.infrastructure) {height:auto;min-height:100%}
        :host([data-sized]) .workspace .scroll-list[data-short] .overview:not(:last-child) {min-height:0}
        :host(:is([data-embedded],[data-sized])) .workspace .scroll-list[data-short] .overview > .overview-watch {flex:1 0 auto;min-height:0}
        :host(:is([data-embedded],[data-sized])) .workspace .scroll-list[data-short] :is(.overview-watch-lines,.infrastructure-rows) {flex:none;overflow:visible}
        :host(:is([data-embedded],[data-sized])) .workspace:has(> .view-content > :is(.overview-list,.infrastructure-list)) > .inspector:not([hidden]) {max-height:100%;
          display:flex;flex-direction:column;overflow:hidden}
        :host(:is([data-embedded],[data-sized])) .workspace:has(> .view-content > :is(.overview-list,.infrastructure-list)) > .inspector .inspector-body {flex:1 1 auto;min-height:0;max-block-size:none}
        /* The place of the record, kept while nothing is selected. */
        :host .workspace:has(> .view-content > :is(.overview-list,.infrastructure-list)) > .inspector[data-empty] {display:flex;flex-direction:column;
          justify-content:center;background:none;border:1px dashed var(--divider-color)}
        .workspace:has(> .view-content > :is(.overview-list,.infrastructure-list)) > .inspector[data-empty] > :not(.inspector-body) {display:none}
        :host .workspace:has(> .view-content > :is(.overview-list,.infrastructure-list)) > .inspector[data-empty] .inspector-body {flex:none}
      }
      @container(max-width:480px) {.card-header > p:not([hidden]) {justify-content:flex-start}.card-header small {text-align:start}}
      :host(:not(ha-network-center-panel)) {display:flex;flex-direction:column;height:100%;min-height:0;min-width:0;overflow:auto}
      .workspace {flex:1;min-height:0}
      .workspace .view-content {height:100%;display:flex;flex-direction:column;min-height:0}
      .workspace .scroll-list,.workspace .diagram-viewport {min-height:0;flex:1 1 auto}
      :host([data-sized]) .scroll-list,:host([data-sized]) .diagram-viewport {max-block-size:none}
      .workspace .view-content > .view-settings {flex:none;overflow:visible}
      :host([data-embedded]) .workspace:has(.view-settings[open]) {overflow:auto}
      :host([data-embedded]) .view-content:has(.view-settings[open]) {min-height:min-content}
      :host(ha-network-center-panel) {height:var(--panel-height,100dvh);max-height:100dvh;display:flex;flex-direction:column;overflow:hidden}
      :host(ha-network-center-panel) > nav,:host(ha-network-center-panel) > .card-header {flex:none}
      :host(ha-network-center-panel) > :is(.administration,.changes-area) {flex:1;min-height:0;overflow:auto}
      :host([data-embedded]) {height:auto;min-height:0;flex:1;border:none;padding:0;overflow:hidden}
      /* What scrolls or cuts leaves room for the frame of a control that stands at its edge. Nothing
         above nor below in what scrolls: the lines would show past a bar that stays in view. */
      :host([data-embedded]:not([data-record-window])) {margin:-4px;padding:4px}
      :host(ha-network-center-panel) > :is(.administration,.changes-area) {margin-inline:-4px;padding-inline:4px}
      :host([data-embedded]) .workspace :is(.scroll-list,.diagram-viewport) {max-block-size:none}
      /* In the panel a drawing keeps a useful height on a short window: the view then
         scrolls as a whole instead of squeezing the drawing into what is left. */
      :host([data-embedded]) .workspace[data-drawing] {overflow:auto}
      :host([data-embedded]) .workspace :is(.constellation-view,.diagram-viewport) {flex:1 0 min(30rem,62dvh)}
      :host([data-embedded]) .workspace .graph-stage {flex:1 0 min(18rem,44dvh)}
      :host([data-embedded]) .workspace :is(.scroll-list:has(> :is(.constellation-frame,.graph-frame)),.constellation-frame,.graph-frame,.diagram-stage) {flex:1 0 auto}
      /* The legend of the constellation closes its block in the panel, and says beside it that the view is partial. */
      .constellation-foot {display:flex;align-items:flex-end;gap:16px}
      :host([data-embedded]) .workspace[data-drawing] .constellation-foot > :is(.constellation-legend,.constellation-partial) {margin:0;padding:0;background:none}
      .constellation-foot > .constellation-legend {flex:1 1 auto;min-width:0}
      .constellation-foot > .constellation-partial {flex:none;margin-inline-start:auto;color:var(--lt-accent-ink)}
      .constellation-foot > .constellation-partial::first-letter {text-transform:uppercase}
      /* On a wide panel a drawing has the whole width and all the height: its controls stand on the
         line of the views (panel-drawing.ts), its legend closes the same block, and the record of
         the selection opens over its right side. */
      @container(min-width:740px) {
        :host([data-embedded]) .workspace[data-drawing] {display:block;position:relative}
        :host([data-embedded]) .workspace[data-drawing] :is(.constellation-view,.graph-stage) {flex:1 0 min(16rem,44dvh);background:none}
        :host([data-embedded]) .workspace[data-drawing] .diagram-viewport {flex:1 0 min(16rem,44dvh);display:flex;border-radius:0}
        :host([data-embedded]) .workspace[data-drawing] .diagram-viewport[hidden] {display:none}
        :host([data-embedded]) .workspace[data-drawing] .diagram-frame {flex:none;margin:auto}
        :host([data-embedded]) .workspace[data-drawing] :is(.scroll-list:has(> .constellation-frame),.graph-frame,.diagram-stage) {gap:0;overflow:hidden;
          border-radius:var(--lt-radius);background:var(--lt-raised)}
        :host([data-embedded]) .workspace[data-drawing] .diagram-stage {--topology-ground:var(--lt-raised)}
        :host([data-embedded]) .workspace[data-drawing] .diagram-stage > .stage-edge {--stage-ground:var(--lt-raised)}
        :host([data-embedded]) .workspace[data-drawing] :is(.constellation-foot,.diagram-legend) {flex:none;margin:0;padding:8px 14px 10px}
        :host([data-embedded]) .workspace[data-drawing] .graph-legend {padding:8px 12px 10px}
        :host([data-embedded]) .workspace[data-drawing] > .inspector:not([hidden]) {position:absolute;z-index:8;inset:12px 12px auto auto;width:min(23.75rem,calc(100% - 24px));
          max-height:calc(100% - 24px);box-shadow:0 8px 30px rgb(0 0 0 / .2)}
      }
      /* Only what a record says scrolls: its header, its tabs and its commands stay in place. The
         record scrolls as a whole only where the window is too short for them and a few lines. */
      :host(:is([data-embedded],[data-sized])) .workspace .inspector:not([hidden]) {max-height:100%;overflow:auto}
      :host(:is([data-embedded],[data-sized])) .workspace .inspector:not([hidden],[data-empty]) {display:flex;flex-direction:column}
      :host(:is([data-embedded],[data-sized])) .workspace .inspector-body {flex:0 1 auto;min-height:5rem;max-block-size:none}
      :host(:is([data-embedded],[data-sized])) .workspace > .inspector[data-short]:not([hidden],[data-empty]) .inspector-body,
      .detail-dialog .inspector[data-short] .inspector-body {flex:none;overflow:visible}
      .inspector > :not(.inspector-body) {flex:none}
      /* The overview is a stack of blocks, not one long list: a card without a set height
         grows with it, as Lovelace cards do, and scrolls inside only once its rows are
         fixed. Lists and drawings keep their own scrolling under a fixed header. */
      :host(:not(ha-network-center-panel):not([data-embedded]):not([data-sized])) .scroll-list.overview-list {max-block-size:none;overflow:visible}
      :host(network-center-conflicts-card[data-embedded]) {min-height:8rem}
      /* A Lovelace card leaves its surface to the ha-card it holds: the element only keeps the
         place and the size Lovelace gives it, and lets the card's shadow show around it. */
      :host([data-card]) {padding:0;border:0;border-radius:0;box-shadow:none;background:none;overflow:visible;
        /* The blocks inside take the radius of the card around them, native default included,
           and the scrollbars leave their track to the card: a translucent theme shows through. */
        --lt-radius:var(--ha-card-border-radius,var(--ha-border-radius-lg,12px));
        scrollbar-color:var(--scrollbar-thumb-color,color-mix(in srgb,var(--primary-text-color,CanvasText) 32%,transparent)) transparent}
      ha-card {display:flex;flex-direction:column;flex:1 1 auto;min-height:0;min-width:0;box-sizing:border-box}
      /* Where Home Assistant's ha-card is not defined, the same theme variables draw the surface;
         the rule carries no weight, so any rule a theme adds for ha-card comes first. */
      :where(ha-card:not(:defined)) {background:var(--topology-surface);box-shadow:var(--ha-card-box-shadow,none);
        border:var(--ha-card-border-width,1px) solid var(--ha-card-border-color,var(--divider-color));
        border-radius:var(--lt-radius)}
      /* The frame scrolls in place of the card, so that a layer a theme paints on the card
         (a tint, a blur) stays where it is while the content moves. */
      .card-frame {display:flex;flex-direction:column;flex:1 1 auto;min-height:0;min-width:0;box-sizing:border-box;
        padding:16px;overflow:auto;border-radius:inherit}
      .node-role {color:var(--secondary-text-color);font-size:var(--nc-font-s);line-height:1.35}
      .device-row {border-bottom:0;border-radius:12px;background:color-mix(in srgb,var(--topology-wire) 5%,var(--topology-surface))}
      nav button,.administration > details {border-radius:14px}
      nav button:focus-visible,.explorer button:focus-visible,.constellation-docked:focus-visible {outline:2px solid var(--primary-color);outline-offset:-2px}
      .diagram-node.parent-highlight {outline:2px solid var(--topology-accent);border-radius:18px}
      .diagram-viewport {border-radius:18px}
      :host([data-density="compact"]) .diagram-kind{padding:2px 4px}
      :host([data-no-badges]) :is(.explorer,.diagram-node) :is(.status-pill,.radio-band,.diagram-dot){display:none}
      @media(prefers-reduced-motion:no-preference){
        :host(:not([data-no-animation]):not([data-no-navigation])) .nav-enter {animation:branch-in .18s ease-out}
      }
      .view-settings {margin:2px 0 6px;padding:0 6px;color:var(--secondary-text-color)}
      .view-settings summary {cursor:pointer;width:fit-content;padding:6px 10px;border-radius:16px;font-size:var(--nc-font-s)}
      .view-settings[open] summary {background:color-mix(in srgb,var(--topology-accent) 8%,var(--topology-surface))}
      .full-view[data-kind="words"]:not([hidden]) {border-radius:24px;justify-self:end;color:var(--topology-accent)}
      /* Full screen has nothing behind the card: the dashboard background takes that place,
         so a theme with translucent cards stays readable. The view covers the page the same way
         where the browser gives no full screen, clear of a phone's notch and home bar. */
      :host(:is(:fullscreen,[data-covering])) {box-sizing:border-box;position:fixed;inset:0;z-index:10;margin:0;border:0;border-radius:0;
        width:100vw;max-width:none;height:100dvh;max-height:none;overflow:auto;overscroll-behavior:contain;
        color:var(--primary-text-color);background:var(--lovelace-background,var(--primary-background-color,Canvas));
        padding:max(12px,var(--safe-area-inset-top,env(safe-area-inset-top,0px))) max(12px,var(--safe-area-inset-right,env(safe-area-inset-right,0px)))
          max(12px,var(--safe-area-inset-bottom,env(safe-area-inset-bottom,0px))) max(12px,var(--safe-area-inset-left,env(safe-area-inset-left,0px)))}
      /* On the whole screen a drawing gets the room: the title, the settings, the clients to
         place and, on a small screen, the legend come back with the page. */
      :host([data-full-drawing]) {background-image:linear-gradient(var(--topology-surface),var(--topology-surface))}
      :host([data-full-drawing]) :is(.card-header,.view-settings,.device-controls,.constellation-banner) {display:none}
      @media(max-width:700px),(max-height:500px) {:host([data-full-drawing]) .constellation-legend {display:none}}
      @keyframes port-activity {50%{box-shadow:inset 0 -3px var(--topology-accent),0 0 0 3px color-mix(in srgb,var(--topology-accent) 15%,transparent)}}
      @keyframes branch-in {from{opacity:.65;translate:0 4px}}
      @keyframes wire-glow {50%{stroke:var(--topology-accent);stroke-width:3}}
      :host([data-no-status]) .diagram-dot,:host([data-no-traffic]) .diagram-edge {animation:none!important}
      button[data-tree-control^="branch:"] {padding-inline:7px; min-width:2em}
      ${scrollbarStyles}
      ${designStyles}
      ${dialogShellStyles}
      ${workshopStyles}
      ${settingsStyles}
      ${alertStyles}
      ${weekStyles}
      ${lifeStyles}
      /* What concerns the whole panel stands above every tab. */
      .panel-notices {display:grid;gap:8px;margin:0 0 12px;flex:none}
      .panel-notices[hidden] {display:none}
      .panel-notice {display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;padding:12px 16px;border-radius:14px;font-size:var(--nc-font-m);line-height:20px;
        background:color-mix(in srgb,var(--topology-accent) 12%,var(--card-background-color,Canvas))}
      .panel-notice[data-tone=warning] {background:color-mix(in srgb,var(--warning-color,#b17822) 18%,var(--card-background-color,Canvas))}
      .panel-notice > div {display:grid;gap:2px;flex:1 1 16rem;min-width:0}
      .panel-notice strong {font-weight:500}
`;
