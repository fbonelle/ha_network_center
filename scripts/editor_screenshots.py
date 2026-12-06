"""Write the guide screenshots of the cards' visual editors.

The editors are drawn by Home Assistant's own form component, which only exists inside
its frontend. This script starts a Home Assistant Core in this process on a synthetic
topology, opens its frontend in headless Chrome and renders each editor in English and
French:

    PYTHONPATH=. python scripts/editor_screenshots.py [output directory]

CHROME_BIN names the browser (default ``google-chrome``). The default output directory is
``docs/screenshots``.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import aiohttp
from homeassistant import loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.ha_network_center.const import DOMAIN

# The default port: another one makes Home Assistant ask to confirm its HTTP settings, over the page.
HA_PORT, CHROME_PORT = 8123, 19224
ORIGIN = f"http://127.0.0.1:{HA_PORT}"
# Card type suffix and screenshot name.
EDITORS = (("diagram", "editor"), ("overview", "editor-overview"), ("tree", "editor-list"),
           ("wifi", "editor-wifi"), ("incidents", "editor-incidents"), ("summary", "editor-summary"))
WIDTH = 652


def synthetic_nodes() -> list[dict[str, object]]:
    """A small network that carries no real name or address."""
    gateway, switch, access_point = (str(UUID(int=value)) for value in (1, 2, 3))
    return [
        {"node_id": gateway, "name": "Synthetic gateway", "node_type": "gateway", "is_root": True},
        {"node_id": switch, "name": "Synthetic switch", "node_type": "switch", "parent_id": gateway, "link": "wired"},
        {"node_id": access_point, "name": "Synthetic access point", "node_type": "access_point",
         "parent_id": switch, "link": "wired"},
        {"node_id": str(UUID(int=4)), "name": "Synthetic laptop", "parent_id": access_point, "link": "wifi"},
        {"node_id": str(UUID(int=5)), "name": "Synthetic printer", "parent_id": switch, "link": "wired"},
    ]


class Browser:
    """One page of a headless Chrome, driven through its debugging WebSocket."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self.session = session
        self.socket: aiohttp.ClientWebSocketResponse | None = None
        self.sequence = 0

    async def open(self) -> None:
        for _ in range(100):
            try:
                async with self.session.put(f"http://127.0.0.1:{CHROME_PORT}/json/new?about:blank") as response:
                    target = await response.json()
                break
            except aiohttp.ClientError:
                await asyncio.sleep(0.1)
        else:
            raise RuntimeError("Chrome did not open its debugging port")
        self.socket = await self.session.ws_connect(target["webSocketDebuggerUrl"], max_msg_size=0)

    async def command(self, method: str, **params: object) -> dict[str, object]:
        assert self.socket is not None
        self.sequence += 1
        await self.socket.send_json({"id": self.sequence, "method": method, "params": params})
        async for message in self.socket:
            answer = json.loads(message.data)
            if answer.get("id") == self.sequence:
                if "error" in answer:
                    raise RuntimeError(f"{method}: {answer['error'].get('message')}")
                return answer["result"]
        raise RuntimeError("Chrome closed the connection")

    async def evaluate(self, expression: str) -> object:
        result = await self.command("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError(json.dumps(result["exceptionDetails"])[:600])
        return result["result"].get("value")


# Loads Home Assistant's form component the way a card editor does, then waits for it.
LOAD_FORM = """(async () => {
  for (let i = 0; i < 400 && !window.loadCardHelpers; i++) await new Promise(r => setTimeout(r, 50));
  const helpers = await window.loadCardHelpers();
  const card = await helpers.createCardElement({type: "entities", entities: []});
  await card.constructor.getConfigElement();
  await customElements.whenDefined("ha-form");
  await customElements.whenDefined("ha-network-center-editor");
  return document.querySelector("home-assistant").hass.language;
})()"""

# Mounts one editor alone on the page and returns its height once its forms have settled.
# The stage lives inside the frontend's root element, as the card dialog does: Home
# Assistant's pickers ask that root for their data.
MOUNT = """(async type => {
  const root = document.querySelector("home-assistant");
  root.shadowRoot.querySelector("#editor-stage")?.remove();
  const stage = document.createElement("div");
  stage.id = "editor-stage";
  stage.style.cssText = "position:absolute;inset:0 auto auto 0;z-index:99999;box-sizing:border-box;padding:16px;" +
    "width:STAGE_WIDTHpx;background:var(--card-background-color,#fff);color:var(--primary-text-color)";
  const editor = document.createElement("ha-network-center-editor");
  editor.hass = root.hass;
  editor.setConfig({type});
  stage.append(editor);
  for (const other of root.shadowRoot.children) if (other instanceof HTMLElement) other.style.visibility = "hidden";
  root.shadowRoot.append(stage);
  let height = 0;
  for (let steady = 0; steady < 20;) {
    await new Promise(r => setTimeout(r, 150));
    const now = Math.ceil(stage.getBoundingClientRect().height);
    steady = now === height && now > 80 ? steady + 1 : 0;
    height = now;
  }
  return height;
})""".replace("STAGE_WIDTH", str(WIDTH))


async def shoot(browser: Browser, tokens: dict[str, object], language: str, output: Path) -> None:
    """Sign the page in as the synthetic owner, in one language, and write its six editors."""
    seed = (f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))});"
            f"localStorage.setItem('selectedLanguage', {json.dumps(json.dumps(language))});")
    await browser.command("Page.enable")
    await browser.command("Emulation.setDeviceMetricsOverride", width=WIDTH, height=900, deviceScaleFactor=1, mobile=False)
    await browser.command("Emulation.setEmulatedMedia", features=[
        {"name": "prefers-color-scheme", "value": "light"}, {"name": "prefers-reduced-motion", "value": "reduce"}])
    script = await browser.command("Page.addScriptToEvaluateOnNewDocument", source=seed)
    await browser.command("Page.navigate", url=f"{ORIGIN}/lovelace/0")
    shown = await browser.evaluate(LOAD_FORM)
    if shown != language:
        raise RuntimeError(f"the frontend opened in {shown}, not {language}")
    for suffix, name in EDITORS:
        height = await browser.evaluate(f"{MOUNT}({json.dumps(f'custom:network-center-{suffix}-card')})")
        shot = await browser.command("Page.captureScreenshot", format="jpeg", quality=86, captureBeyondViewport=True,
                                     clip={"x": 0, "y": 0, "width": WIDTH, "height": height, "scale": 1})
        (output / f"{name}-{language}.jpg").write_bytes(base64.b64decode(str(shot["data"])))
        print(f"{name}-{language}.jpg {WIDTH}x{height}")
    await browser.command("Page.removeScriptToEvaluateOnNewDocument", identifier=script["identifier"])


async def main() -> None:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd() / "docs" / "screenshots"
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as config, TemporaryDirectory() as profile:
        Path(config, "custom_components").symlink_to(Path.cwd() / "custom_components", target_is_directory=True)
        # An instance already set up: the frontend then opens on the dashboard, not on onboarding.
        Path(config, ".storage").mkdir()
        Path(config, ".storage", "onboarding").write_text(json.dumps({
            "version": 4, "minor_version": 1, "key": "onboarding",
            "data": {"done": ["user", "core_config", "analytics", "integration"]}}), encoding="utf-8")
        hass = HomeAssistant(config)
        loader.async_setup(hass)
        await async_from_config_dict({"frontend": {}, "lovelace": {}, "http": {"server_port": HA_PORT}}, hass)
        await hass.async_start()
        chrome = None
        try:
            result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            entry = result["result"]
            hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": synthetic_nodes()})
            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            owner = await hass.auth.async_create_user("Synthetic owner")
            owner = await hass.auth.async_get_owner() or owner
            refresh = await hass.auth.async_create_refresh_token(owner, f"{ORIGIN}/")
            tokens = {"access_token": hass.auth.async_create_access_token(refresh), "token_type": "Bearer",
                      "expires_in": 1800, "hassUrl": ORIGIN, "clientId": f"{ORIGIN}/", "expires": 4102444800000,
                      "refresh_token": refresh.token}
            chrome = await asyncio.create_subprocess_exec(
                os.environ.get("CHROME_BIN", "google-chrome"), "--headless", "--no-first-run", "--disable-gpu",
                "--disable-background-networking", f"--remote-debugging-port={CHROME_PORT}", f"--user-data-dir={profile}",
                *(("--no-sandbox", "--disable-dev-shm-usage") if os.getuid() == 0 else ()), "about:blank",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            async with aiohttp.ClientSession() as session:
                for language in ("en", "fr"):
                    browser = Browser(session)
                    await browser.open()
                    await shoot(browser, tokens, language, output)
        finally:
            if chrome is not None:
                chrome.terminate()
                await chrome.wait()
            await hass.async_stop()


if __name__ == "__main__":
    asyncio.run(main())
