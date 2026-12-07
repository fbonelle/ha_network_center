# ha_network_center

Read [SPECIFICATION.md](SPECIFICATION.md) before changing behavior. Its linked schemas and field tables define exact types, defaults and limits. Update the contract and its regression evidence together.

- Use synthetic test data and keep private topology, credentials and diagnostics outside Git.
- Keep the supervision engine independent of Home Assistant and the frontend. Calculate health on the backend.
- Use English identifiers and localize all user-facing text, including labels, errors, status messages and accessible names. Maintain English, French, Spanish, Italian, German, Catalan and Dutch, with English as the fallback. Follow the user's Home Assistant locale and use its number, date and plural conventions in the frontend. Keep frontend strings in the bundled locale catalogs and native strings in the Home Assistant translation catalogs. Keep runtime resources local.
- Read from existing HA entities and registries. Any internal ICMP must target configured hosts only. Never modify network equipment.
- Qualify every release on its exact Home Assistant Core version. Keep the minimum aligned and append the integration revision as a fourth component. Start at revision 0 or 1 for each new exact Core version, then increment within that Core series.
- Before the first version for a new Home Assistant Core series, handle what the `deprecation` issue lists: what Home Assistant attributes to the integration and what the libraries it imports itself report. Qualification refuses that version while the issue is open.
- Keep direct and transitive dependencies reproducible and audited. Require security, license, coverage, compatibility and artifact checks before release.
- Instrument new and changed flows as part of the implementation. Use DEBUG for decisions, aggregate counts and state transitions, INFO for meaningful lifecycle events and applied operations, WARNING for actionable rejections or degradations, and ERROR for failures that prevent operation. Keep idle polls and unchanged snapshots quiet.
- Log only allowlisted operational facts. Keep device names, entity and registry identifiers, IP/MAC addresses, credentials, confirmation tokens, document contents and raw external exceptions out of logs, including browser traces. Use parameterized Python logging, and verify useful output and redaction on affected paths.
- Write project and contributor documentation in English. Maintain the user-facing integration, Lovelace card and sidebar guides in English and French as GitHub-rendered Markdown. Keep the language links, installation steps and screenshots in sync. Use synthetic data for screenshots and refresh them when the documented interface changes.
- When adding or changing a supported source, update the English and French README catalogues in the same change. Group entries by use case, describe what the integration actually consumes, and keep setup links current. Link to the catalogues from user guides.
