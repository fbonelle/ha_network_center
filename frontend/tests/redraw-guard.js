// Evaluated in the panel fixture by the Chrome bench. Each tab of the panel is drawn again
// several times, its inner tab lists walked each time: a view must replace what it drew, so an
// element whose count grows from one rendering to the next is reported, with its view.
(async () => {
  const settle = (ms = 80) => new Promise(resolve => setTimeout(resolve, ms));
  const panel = document.querySelector("ha-network-center-panel");
  const root = panel.shadowRoot;
  const walk = (from, visit) => { for (const element of from.querySelectorAll("*")) { visit(element); if (element.shadowRoot) walk(element.shadowRoot, visit); } };
  const census = () => {
    const seen = new Map();
    walk(root, element => {
      const key = element.tagName.toLowerCase() + (typeof element.className === "string" && element.className.trim() ? "." + element.className.trim().split(/\s+/).join(".") : "");
      seen.set(key, (seen.get(key) ?? 0) + 1);
    });
    return seen;
  };
  const redraw = async () => {
    panel.hass = {...panel.current};
    await settle();
    panel.render();
    await settle();
    for (const list of root.querySelectorAll('[role="tablist"]')) {
      if (list.closest("nav")) continue;
      const tabs = [...list.querySelectorAll('[role="tab"]')];
      const selected = tabs.find(tab => tab.getAttribute("aria-selected") === "true");
      for (const tab of tabs) { tab.click(); await settle(40); }
      selected?.click();
      await settle(40);
    }
  };
  const grown = [];
  for (const tab of [...root.querySelectorAll("nav button[data-view]")]) {
    tab.click();
    await settle(250);
    await redraw();
    const before = census();
    for (let pass = 0; pass < 3; pass++) await redraw();
    for (const [key, count] of census()) if (count > (before.get(key) ?? 0)) grown.push(tab.dataset.view + ": " + key + " " + (before.get(key) ?? 0) + " > " + count);
  }
  return grown;
})()
