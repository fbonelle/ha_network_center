# Security policy

Find published versions, checksums and qualification records in the [GitHub releases](https://github.com/fbonelle/ha_network_center/releases).

Report vulnerabilities privately with **Report a vulnerability** in the repository's [Security tab](https://github.com/fbonelle/ha_network_center/security), not in a public issue. Include the integration and Home Assistant versions, the affected component, the impact and synthetic reproduction data. Triage identifies affected versions and exposure, validates a fix on the exact Home Assistant version, and publishes remediation information with the verified fix.

Keep network configuration and credentials inside Home Assistant. Release checks must include security and licence reviews, a software bill of materials, and checksums for the tested package.

The Network Center qualification workflow checks committed history for secrets and blocks on high or critical vulnerability findings in frontend dependencies. It checks that frontend dependencies declare licences and blocks unknown, high or critical licence findings. The CI workflow checks the Python runtime dependency inventory against OSV and blocks publication on a reported vulnerability. Home Assistant Core is an external prerequisite. Its digest-pinned image is used for compatibility testing.

Use the [qualification workflow](.github/workflows/release.yml) to collect the tested ZIP and its checksum, the frontend and Python runtime CycloneDX inventories, and the frontend and backend coverage reports. Qualification runs without publishing by default. The optional publication job runs from `main` after every check succeeds and verifies that the release tag points at the qualified commit.
