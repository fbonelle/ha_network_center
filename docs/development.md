# Development and release qualification

[Repository home](../README.md) · [User guide](user-guide.md)

See the [network source contract](network-sources.md) for router and access point adapters, and [Adding a connector](connectors.md) to support a new box, router, supervision tool or performance test.

The [architecture page](architecture.md) maps the source files, and the [specification](../SPECIFICATION.md) decides what ships. The tests follow the same folders as the code: `tests/model/` tests `model/`, `tests/platforms/` the platforms and the setup at the root, and `tests/tooling/` the scripts, the package and the order of the folders. Add `-k <word>` to the test command below to run a part of them.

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

The agent in `agent/` is a separate program with its own tests, which need neither Home Assistant, a network, a broker nor a Wi-Fi card (the frames are built by Scapy; the card, the capture, the broker and the devices that answer are stand-ins). Every message it sends in these tests is checked against [its contract](agent-contract.md). [How it is arranged](architecture.md#the-agent)

```sh
python3 -m venv /tmp/agent-tests
/tmp/agent-tests/bin/pip install --require-hashes -r agent/requirements.lock -r agent/requirements-test.lock
cd agent
# The tests and the share of the service they run (statements and branches, 90 % at least).
PYTHONPATH=src:tests /tmp/agent-tests/bin/python -m coverage run -m unittest discover -s tests -p "test_*.py"
/tmp/agent-tests/bin/python -m coverage report
```

One check replaces nothing by a stand-in: `agent/tests/real_network.py` makes a small network inside the kernel (a bridge, and a machine of its own for a router, a printer, a television, a computer, a switch, a machine that answers no ping and a phone that arrives), runs the agent on it and calls it over the direct connection. What the agent finds is compared with who is there, and every frame it sends with what [its guide](../agent/README.md) says it sends. Run it after a change of a function. It takes root on Linux, half a minute, and sends nothing outside the machine:

```bash
cd agent
sudo PYTHONPATH=src /tmp/agent-tests/bin/python tests/real_network.py
```

`node frontend/tests/compose-check.mjs` has Docker Compose read each compose file the panel can give for a new agent, and compares what it finds with what was answered. It needs Node and Docker Compose, starts no container, and the **Agent** workflow runs it.

The **Agent** workflow runs the same tests, then that check, while it builds the test image, on a PC (amd64) and on an ARM machine (arm64), both hosted by GitHub, then checks the types of the service inside the image with the repository's `mypy.ini`. The base image of `agent/Dockerfile` is named by its tag and pinned by its digest, and the workflow refuses one that is not; Dependabot proposes the next digest and the next pins. The tag of that base image is the one place the Python version of the agent is written: the workflow reads it there, compiles the lock files and checks the types for that version. `requires-python` of `agent/pyproject.toml` is a floor: the workflow refuses an image whose Python is older, and accepts a later one, so a base image Dependabot proposes with the next Python stays green. Both machines keep their images in the containerd store (`scripts/containerd_image_store.sh`) and build the runtime one in the OCI format, layers compressed, which the workflow checks in the archive it keeps: publication pushes that archive byte for byte, then says of the list of its processors what the labels of `agent/Dockerfile` say, since GitHub reads the description of an image made for several processors there only. The two Debian packages of the image (`libpcap`, `iw`) carry no version, because Debian withdraws a replaced version from its archive and a pinned one would break the build; the digest of the base image fixes what it holds, and the scan watches the rest. The workflow then inventories and scans the runtime image with `scripts/scan_agent_image.sh`, the script release qualification runs: a fixed HIGH or CRITICAL vulnerability is refused there, each listed with the file of the image that brings its package, so a base image or a pin that carries one never reaches `main`. The **Nightly** workflow calls the Agent workflow too, so an image that did not change is scanned again against the advisories of the day. The runtime image is labelled with the four-part version (`org.opencontainers.image.version`, a build argument the workflow gives and checks). The runtime image carries no pip: the service installs nothing once built, and pip embeds parts of other packages (a part of setuptools among them) that a scanner reports with their vulnerabilities. After a change of the pins (`agent/pyproject.toml`, `agent/requirements-test.in`), compile the two lock files again, or the workflow fails on their difference:

```sh
cd agent
python=$(sed -n 's/^FROM python:\([0-9]*\.[0-9]*\)-.* AS base$/\1/p' Dockerfile)
uv pip compile pyproject.toml --python-version "$python" --generate-hashes --no-header -o requirements.lock
uv pip compile requirements-test.in --python-version "$python" --generate-hashes --no-header -o requirements-test.lock
```

See the [user guide](user-guide.md#troubleshooting) for diagnostic logging.

## Performance and long runs

Three scripts start a real Home Assistant Core on synthetic topologies through `scripts/bench_harness.py`; each takes its own free HTTP port, so two of them can run on one machine at once.

```sh
# The quiet refresh: median at 300 equipment under 60 ms, with 41 and 1,000 equipment reported.
PYTHONPATH=. python scripts/profile_refresh.py --max-ms 60
# Under load: steady refreshes (p50, p95, p99), bursts of state changes with 0, 1 and 10
# subscribers (coalesced refreshes, delay of the event loop, bytes sent per revision) and
# ten subscribers reconnecting at once, at 300 and 1,000 equipment.
# With --require-budgets, as on main, a missing budgets file is an error instead of a measure alone.
PYTHONPATH=. python scripts/load_bench.py --budgets benchmarks/budgets/trigkey.json
# Reloads and hours of activity: what an unload leaves behind, memory and processor use.
PYTHONPATH=. python scripts/soak.py --cycles 50 --hours 1
```

Budgets belong to one machine. CI runs the load bench on `main` only, for a push and for release qualification, on the self-hosted runner with its budgets; other branches, pull requests and the daily run skip it. The runner gets its budgets from the repository: `benchmarks/budgets/trigkey.json` is a committed file, copied into the container with the rest of the checkout, and nothing else gives the runner a budget.

A size above its budget fails the job; a time above its budget is a warning. The runner also hosts other services, so the same code gives times that move with its neighbours: on 2026-12-23, two runs of the same commit exceeded different time budgets, one of them by twice, and refused a release without a regression. The four sizes (bytes per published revision and bytes of a reconnection, at 300 and 1,000 equipment) depend on the code alone: over five runs on that runner, before and after it became busier, none moved by more than 0.03 %. Read the warnings as a trend: a time that stays above its budget from one run to the next, on several figures, deserves a comparison with the previous version on the same machine. The median refresh at 300 equipment keeps its bound of 60 ms on every run (`scripts/profile_refresh.py`), about twice what the runner measures.

A run of the bench says how it ended, on its error output, in its exit code and in the Markdown it writes with `--summary` (`scripts/bench_budgets.py`, tested by `tests/tooling/test_bench_budgets.py`):

| Conclusion | Meaning | Exit code |
| --- | --- | --- |
| Measured only | Nothing was compared: no budgets were asked for, or the machine has none yet and the run did not require them. | 0 |
| Compared | Every checked figure is within its budget. | 0 |
| Slower | Every size is within its budget and at least one time is above its own; each is named, and shown as a warning on the page of the run with `--annotate`. | 0 |
| Exceeded | At least one size is above its budget; each is named, with the times above theirs. | 1 |
| Not compared, budgets missing | The run requires budgets (`--require-budgets`) and their file is absent. | 2 |
| Not compared, budgets unusable | The file exists and is not a budgets document, lacks a checked figure, or holds a figure the bench no longer checks. | 2 |

The job of `main` promises a comparison, so it passes `--require-budgets`: without the budgets file it fails instead of passing on a measure alone. The summary of its `performance` part shows the conclusion and each checked figure with its budget, and the `load-bench` artifact carries the report and that summary. A machine without budgets can still be measured by hand, without `--require-budgets`: the run then says that it only measured and prints the budgets it would give.

Calibrate the runner from the Actions tab: run **CI** by hand on the branch to calibrate with **Calibrate the load budgets of the runner** ticked. That run keeps the `performance` part alone, runs the bench five times under the conditions of the comparison (same runner, same image, alone), compares with nothing, and hands the budgets over as the `load-budgets` artifact: commit that file as `benchmarks/budgets/trigkey.json`. Another machine is calibrated on a quiet host with `--calibrate 5 --write benchmarks/budgets/<machine>.json --machine <machine>`. Budgets are the highest value of the five runs plus 50 % for times, at least 5 ms more, and plus 10 % for bytes. Calibrate again after a deliberate change of what is measured, and say why in the commit.

The **Soak** workflow, started by hand, runs `soak.py` on the self-hosted runner for the hours, reload cycles and size given (12 hours at most). After every unload nothing of the integration may remain (its listeners, its timers, a pending write of one of its stores, its tasks); during the run the slope of the resident memory, after a warm-up, must stay under 8 MB per hour, and the report lists the lines of the integration whose memory grew. A long delay of the event loop at 1,000 equipment comes mostly from Python's full garbage collections over the whole Home Assistant heap, not from one refresh: compare `steady.p99_ms` with `steady.p95_ms` before reading it as a regression of the code.

`scripts/refresh_trace.py` checks that a reorganisation of the supervision publishes exactly what it published before. It drives a synthetic topology through a fixed scenario on a controlled clock (quiet polls, a failure through its grace, an upstream outage, maintenance, a presence setting, a pause and a resume, recoveries) and records, step by step, the snapshot, its delta, the incident events and the Journal changes. Run `--write before.json` on the code before the change and `--compare before.json` after it; it names the first step and field that differ. A change that alters deltas on purpose compares with `--ignore delta`.

## Where the workflows run

CI, Security and Validate run once per commit: a branch through its pull request, `main` through its push; a new commit of a pull request cancels the runs of the one before. The **Nightly** workflow runs CI, Security, Validate, Compatibility and the deprecation inventory once a night, one after the other, each even when the one before failed. Release qualification calls the same workflows, the tests, the stable Core comparison and its deprecation inventory one after the other. Pull requests always run on GitHub-hosted Ubuntu runners, so code proposed from a fork never reaches the maintainer's machine; every other trigger (push, schedule, manual run, release qualification) runs on the maintainer's self-hosted runners. The one labelled `trigkey` takes every job but one, with a Docker daemon of its own. The one labelled `nas` takes the `frontend` part of CI alone: it has no Docker daemon, so a job that starts a container never targets it. Each job chooses with `runs-on: ${{ github.event_name == 'pull_request' && 'ubuntu-latest' || fromJSON('["self-hosted", "trigkey"]') }}`; a reusable workflow called by another sees the caller's event. Steps that need a pinned image call `scripts/in_image.sh`, which copies the repository into the container and copies the requested outputs back.

The heavy checks of CI run in five parts, `frontend` (build, unit tests, Chrome interactions and coverage), `dependencies` (audits, inventories and licences), `backend` (tests and smoke test with coverage, types on exact Core), `package` (native discovery on an isolated bridge, package build and test, cold boot) and `performance` (the quiet refresh, and the load bench on `main`, which fails without the budgets of the runner): in parallel on the hosted runners of a pull request; otherwise `frontend` on the `nas` runner, beside the four others, one at a time on the `trigkey` runner, so that its measurements are never shared. While the `nas` runner is stopped, `frontend` waits for it. The `core-and-frontend` job, the check `main` requires, collects their results. A pull request that changes only Markdown outside `custom_components/`, or pictures under `docs/`, skips them: the package build checks every file of the integration, Markdown included. Chrome for Testing 153.0.8010.12 is installed for the browser checks. Python advisories come from the OSV database.

## Release qualification

Run **Qualify release** on `main` from the Actions tab with the four-component version from the integration manifest. `frontend/package.json` carries the three-part Core series only, because npm accepts no fourth component; the four-part version lives in the manifest, `const.py` and the bundle. The workflow runs the package on the digest-pinned Core image, compares it with the latest stable Core, checks the Chrome scenarios, requires at least 90% combined backend statement and branch coverage, and applies the [security and licence gates](../SECURITY.md). From revision 2 onwards, the previous revision of the same Core series must appear in the manifest history of the branch; no tag is required.

The packaged cold-boot test starts two independent Core processes against one synthetic configuration and restores an incident before its sensor becomes available. The same test advances a synthetic NAS and mower through five-minute and 24-hour absence rules, checks native notifications and verifies both transitions in Recorder across processes. Browser verification requires at least 65% frontend function coverage.

The browser fixtures answer the panel with the backend's own threshold catalogue: `frontend/tests/threshold-catalogue.js` is written from `model/thresholds.py` by `tests/model/test_thresholds.py`, which fails when the file is out of date; run that test with `UPDATE_FIXTURES=1` after changing a threshold, and commit the file. The panel itself keeps no copy of the defaults.

The Chrome runner checks visual baselines in wide light and narrow dark layouts and records screenshots and V8 function coverage for the card and panel scenarios. Set `CHROME_BIN` if Chrome is installed outside the executable search path.

Most of its pages check themselves: each draws one screen of `tests/doc-screenshots.html`, plays the journey its address names (`check`) and leaves its answer in the page. `tests/page-checks.mjs` lists them and draws three at a time, each in a window of its own, because such a page spends most of its time waiting for a drawing to settle: one after the other they left the processor idle for 70 % of a run of 25 minutes. Every page that fails is named at the end, with its language, its width and its scheme, so one run tells everything there is to correct. To add one, write its journey in the fixture and one line in the list; it must share nothing with the others. The gestures, the drawings on the whole screen and the visual references come after them, in one tab, because they measure times and places.

The same run compares the information sources of the first page with one that fails, the address plan, the declaration windows (radios, switch ports, address ranges, address assignment), the network sources, the agents with their Wi-Fi listeners, the link quality and the thresholds with their references, at both layouts. Use `--update-visual-baselines` only when a change intentionally modifies the rendered fixtures, after looking at the pictures the run writes beside its report; the baselines are kept per platform. Linux is the reference platform, the one CI runs: every fixture has a Linux reference, and a fixture without one fails there. On another platform, macOS for instance, the references that platform has are compared the same way, a fixture it has none for is named at the end of the run (`Visual references: 28 compared, 4 without a darwin reference…`) and does not fail, and the same option records that platform's own. At phone width the fonts of two Linux hosts can break one line of a full screen at a different word, which moves a whole band of the sample: the references of the address plan and of its range window at 390 px are the mean of the CI host's measurement (printed in its log when a comparison fails) and the development host's, so both stay within the tolerance. `node tests/doc-screenshots.mjs` renders the synthetic panel of `tests/doc-screenshots.html` and the card fixtures of `tests/topology-browser.html` in English and French, over a loopback HTTP server, and rewrites the panel, configuration, journal, quality, inventory, filter, incident, source and equipment record screenshots of the user guides, together with the Lovelace card gallery (overview card, diagram card, compact diagram, phone-width dark diagram, constellation, explorer, device tree, Wi-Fi, network inconsistencies, household summary and the dashboard pairing a diagram with the summary), each cropped to its cards. The fixture draws the equipment icons from the `@mdi/js` development package. `SHOTS=quality,diagram` limits a run to those views.

`python scripts/architecture_picture.py` draws the architecture of the README, in English and in French: change its words or its parts there, never in the pictures, which a test compares with what the script draws.

`PYTHONPATH=. python scripts/editor_screenshots.py` writes the `editor-*` screenshots of the card guides. The visual editors are drawn by Home Assistant's own form component, so the script starts a Home Assistant Core on a synthetic topology, with the frontend of the exact Core version, and renders each editor inside it in English and French. Run both scripts when the documented interface changes.

The build writes two archives with the same entries: `ha_network_center-<version>.zip` keeps the `custom_components/ha_network_center/` path for a manual installation, and `ha_network_center.zip` holds them at its root for the Marketplace, which `hacs.json` points to with `zip_release` and `filename`. Write `docs/releases/<version>.md` before qualifying: a summary of the fixes and improvements of the version for its users, in English then in French, under the headings of the earlier files. Qualification refuses a version without it, and publication opens the GitHub release with it, followed by GitHub's generated list of merged changes. By default the workflow only qualifies and stores the bundle. **Publish the verified bundle as a GitHub release** creates the version tag and uploads the verified ZIPs, checksums, frontend dependency inventory, and coverage reports.

The image of the agent ships with each version, under the same number: `agent/src/hnc_agent/__init__.py` and `agent/pyproject.toml` carry the four-part version of the manifest, and qualification refuses a version where they differ. The tests run inside the image (`docker build --target test -f agent/Dockerfile .`, from the root of the repository, since the image carries a copy of `probes/`) and measure what they run: the build fails under 90 % of the service's statements and branches, counted together as for the backend (`[tool.coverage]` in `agent/pyproject.toml`), outside `capture.py` and `radio.py`, the raw socket and the commands of the card, which need a real Wi-Fi card and are given to the service as a capture and a card that are not real, and outside `probes/`, tested and measured with the integration. Qualification calls the Agent workflow, which builds the image for each processor on a machine of its kind, runs its tests, inventories its packages (`agent-sbom-<processor>.cdx.json`, CycloneDX, with Trivy) and refuses a fixed HIGH or CRITICAL vulnerability (`scripts/scan_agent_image.sh`), and keeps both images in the qualified bundle (`agent-image-<processor>.tar.gz`): what is published is what was tested, never a new build. Publication loads these archives, checked against `SHA256SUMS`, pushes them, lists both under `ghcr.io/<owner>/ha-network-center-agent:<version>` with the workflow token, and attaches `agent-image.txt`, the image and the digest the registry gave it, to the release. The `SHA256SUMS` attached to the release names only the files it carries: the lines of the image archives, which stay in the qualified bundle, are left out. It also pushes the same image as `latest` when the version is the highest one released (the four-part tags of the releases, compared number by number): an older series published after a newer one leaves `latest` where it is, and `agent-image.txt` names the tags pushed before the digest. The first push creates the package private on the GitHub registry: make it public once, in the package settings, so that a host pulls it without signing in. A failed check gates bundle qualification and release publication.

## Deprecations

The **Track deprecations** workflow runs each day on the stable Home Assistant Core, whether or not it is the pinned one. `scripts/deprecations.py` runs the unit tests and the Home Assistant test on that Core and keeps two kinds of report, and nothing else:

- what Home Assistant attributes to this integration: its log lines that name `ha_network_center` and say that a use is deprecated or will stop working;
- what a library the integration imports itself reports: a Python `DeprecationWarning`, `PendingDeprecationWarning` or `FutureWarning` raised at a line of `custom_components/ha_network_center`, and a package named in `frontend/package.json` that the npm registry marks as deprecated.

A warning raised inside Home Assistant or inside a library on its own account, a package that is only out of date and a dependency of a dependency are not listed: Dependabot follows the versions, and the security gate follows the advisories.

The workflow keeps one issue labelled `deprecation`. It opens or rewrites it while something is reported, closes it once a complete inventory reports nothing, and reopens it if something comes back, so closing it by hand does not last: handle what it lists. An inventory that could not finish (a check that stops on the new Core, a registry that does not answer) proves nothing: the issue is opened or kept, and says which checks did not finish.

The summary of each run names the image it read with its digest: when a version moves to a new Core, that digest is the one `.github/qualification-images.json` pins, beside the Core version in `hacs.json`, `MIN_CORE` and the two README files.

**Qualify release** refuses the first version of a new Core series while that issue is open. It also takes the inventory itself, on the exact Core image the version is qualified on, and refuses the version when something is reported or when that inventory could not finish: the daily issue describes the stable Core of the day it ran, which may not be the new one yet. A series counts as released once one of its versions is published as a GitHub release; a later revision of a released series is not held back, so a fix can still ship on the Core in use.

Run the inventory on a workstation with `PYTHONPATH=. python scripts/deprecations.py collect-python --out reports/deprecations-python.json`, then `collect-npm` and `render`; `--help` describes each command.

## Add a setting or a field of an equipment

The full settings backup has to carry it, and the tests say so when it does not. For an option of the configuration entry, add it with what a restore accepts to `CARRIED_OPTIONS` in `panel/backup.py`, or to `LOCAL_OPTIONS` with the reason why a backup leaves it out. A backup writes every option of that list, `null` for one that is not set, and a restore leaves alone what a backup does not name: a new option needs nothing more for the backups made before it. For a field of an equipment, add it to `NODE_FIELDS` (`model/document.py`) and to `PATHS` (`model/tree_yaml.py`). Then give it a value other than its default in `tests/panel/backup_samples.py`: that configuration is written, read back and compared by `tests/panel/test_backup_dictionary.py`, and restored whole on the exact Core by `scripts/smoke_ha.py`. The same test reads the code of the integration: an option it uses that no list names, or a new private file, fails with its name and its module.

## Add a language

Add the native Home Assistant locale to `custom_components/ha_network_center/translations/`. Add the matching frontend catalog under `frontend/src/i18n/` (`messages-<language>.ts`), list it in `frontend/tsconfig.json`, name the language in `topologyCatalogLanguages` (`localization.ts`) and in `CATALOG_LANGUAGES` (`const.py`), which serves its script. Use the English catalogs as templates and preserve named placeholders. Each counted sentence has a `_one` and an `_other` form in English; add beside them the `_few` form when the locale counts with it (Polish, Czech, Romanian, Ukrainian do), and keep in `_other` the form of the larger numbers. Where the locale's singular also tells other numbers (21 in Ukrainian), write the number in it. The build writes one `catalog-<language>.js` per language beside the bundle and fails when a native translation has no frontend catalog. Run the build and localization tests before committing the generated bundle and language scripts. The Wi-Fi listener names its entities itself: add the language to `agent/src/hnc_agent/strings.py`, whose tests check that every language names every entity.

To correct a wording, change it in the language's `messages-<language>.ts` or `translations/<language>.json` and rebuild; an issue that names the language, the text as shown and the better one is just as welcome.
