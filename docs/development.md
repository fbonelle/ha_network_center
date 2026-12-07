# Development and release qualification

[Repository home](../README.md) · [User guide](user-guide.md)

See the [network source contract](network-sources.md) for router and access point adapters, and [Adding a connector](connectors.md) to support a new box, router, supervision tool or performance test.

The [architecture page](architecture.md) maps the source files, and the [specification](../SPECIFICATION.md) decides what ships.

## Development checks

```sh
npm --prefix frontend ci --ignore-scripts
# Builds the panel bundle and the quality chart module (ECharts, bundled with esbuild).
npm --prefix frontend run build
npm --prefix frontend test
# Use the Chrome for Testing build pinned in the CI workflow (CHROME_BIN).
node frontend/tests/browser-coverage.mjs reports/browser
HA_IMAGE=$(jq -er .core .github/qualification-images.json)
scripts/in_image.sh --entrypoint python "$HA_IMAGE" -m unittest discover -s tests -v
scripts/in_image.sh --entrypoint python "$HA_IMAGE" scripts/smoke_ha.py
```

Static checks use the tools pinned with hashes in `.github/python-lint-requirements.txt`:

```sh
python3 -m venv /tmp/lint
/tmp/lint/bin/pip install --require-hashes --no-deps -r .github/python-lint-requirements.txt
/tmp/lint/bin/ruff check custom_components scripts tests
/tmp/lint/bin/mypy custom_components/ha_network_center
```

Rules are in `ruff.toml` and `mypy.ini`. `ruff.toml` caps cyclomatic complexity at 20 (C901): split a function rather than raise the cap. `mypy.ini` sets `disallow_untyped_defs` for the whole integration: every new or changed function needs parameter and return types. Regenerate the lock file from `.github/python-lint-requirements.in` with `pip-compile --generate-hashes --allow-unsafe`.

The lint job checks annotations without Home Assistant, whose types then read as `Any`. CI also runs the same mypy configuration inside the exact Core image, against Core's real types, with the type checker pinned in `.github/core-typing-requirements.txt` (the same versions and hashes as the lint lock, without ruff):

```sh
scripts/in_image.sh --network bridge --entrypoint sh "$HA_IMAGE" -ec '
  python -m pip install --quiet --no-deps --require-hashes --target /tmp/typing -r .github/core-typing-requirements.txt
  PYTHONPATH=/tmp/typing python -m mypy --config-file mypy.ini custom_components/ha_network_center
'
```

Schemas use `probatio`, the validation library of Core 2026.12, under the usual `vol` name.

The build compiles the scripts with the locked TypeScript compiler and assembles them in the order listed in `frontend/tsconfig.json`. Home Assistant serves one local JavaScript file. Node.js and TypeScript are development dependencies.

The **Validate** workflow runs hassfest and the HACS action, the two checks the Home Assistant Marketplace requires, and the static checks above. Native strings live only in `custom_components/ha_network_center/translations/`, entity icons in `icons.json`, and the integration's icon and logo in `brand/`.

See the [user guide](user-guide.md#troubleshooting) for diagnostic logging.

## Where the workflows run

The workflows in `.github/workflows` run on GitHub-hosted Ubuntu runners: CI, Security and Validate on every push and pull request and once a day, Compatibility on a schedule. Steps that need a pinned image call `scripts/in_image.sh`, which copies the repository into the container and copies the requested outputs back. Chrome for Testing 153.0.8010.12 is installed for the browser checks. Python advisories come from the OSV database.

## Release qualification

Run **Qualify release** on `main` from the Actions tab with the four-component version from the integration manifest. `frontend/package.json` carries the three-part Core series only, because npm accepts no fourth component; the four-part version lives in the manifest, `const.py` and the bundle. The workflow runs the package on the digest-pinned Core image, compares it with the latest stable Core, checks the Chrome scenarios, requires at least 90% combined backend statement and branch coverage, and applies the [security and licence gates](../SECURITY.md). From revision 2 onwards, the previous revision of the same Core series must appear in the manifest history of the branch; no tag is required.

The packaged cold-boot test starts two independent Core processes against one synthetic configuration and restores an incident before its sensor becomes available. The same test advances a synthetic NAS and mower through five-minute and 24-hour absence rules, checks native notifications and verifies both transitions in Recorder across processes. Browser verification requires at least 65% frontend function coverage.

The Chrome runner checks visual baselines in wide light and narrow dark layouts and records screenshots and V8 function coverage for the card and panel scenarios. Set `CHROME_BIN` if Chrome is installed outside the executable search path. Use `--update-visual-baselines` only when a change intentionally modifies the rendered fixtures. `node tests/doc-screenshots.mjs` renders the synthetic panel of `tests/doc-screenshots.html` and the card fixtures of `tests/topology-browser.html` in English and French, over a loopback HTTP server, and rewrites the panel, configuration, journal, quality, inventory, filter, incident and source screenshots of the user guides, together with the Lovelace card gallery (overview card, diagram card, compact diagram, phone-width dark diagram, constellation, explorer, device tree, Wi-Fi, network inconsistencies, household summary and the dashboard pairing a diagram with the summary), each cropped to its cards. The fixture draws the equipment icons from the `@mdi/js` development package. `SHOTS=quality,diagram` limits a run to those views.

`PYTHONPATH=. python scripts/editor_screenshots.py` writes the `editor-*` screenshots of the card guides. The visual editors are drawn by Home Assistant's own form component, so the script starts a Home Assistant Core on a synthetic topology, with the frontend of the exact Core version, and renders each editor inside it in English and French. Run both scripts when the documented interface changes.

The build writes two archives with the same entries: `ha_network_center-<version>.zip` keeps the `custom_components/ha_network_center/` path for a manual installation, and `ha_network_center.zip` holds them at its root for the Marketplace, which `hacs.json` points to with `zip_release` and `filename`. Write `docs/releases/<version>.md` before qualifying: a summary of the fixes and improvements of the version for its users, in English then in French, under the headings of the earlier files. Qualification refuses a version without it, and publication opens the GitHub release with it, followed by GitHub's generated list of merged changes. By default the workflow only qualifies and stores the bundle. **Publish the verified bundle as a GitHub release** creates the version tag and uploads the verified ZIPs, checksums, frontend dependency inventory, and coverage reports. A failed check gates bundle qualification and release publication.

## Add a language

Add the native Home Assistant locale to `custom_components/ha_network_center/translations/`. Add the matching frontend catalog under `frontend/src/`, register it in `localization.ts`, and list it in `frontend/tsconfig.json`. Use the English catalogs as templates and preserve named placeholders. Provide the locale's plural forms and include `other` as the fallback. Run the build and localization tests before committing the generated frontend bundle.
