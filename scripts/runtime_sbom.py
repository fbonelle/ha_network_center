"""Inventory the integration's Python dependency pins inside the target Core image."""

from importlib.metadata import distribution
import json
from pathlib import Path

from packaging.requirements import Requirement

manifest = json.loads(Path("custom_components/ha_network_center/manifest.json").read_text())
lock = json.loads(Path(".github/python-runtime-lock.json").read_text())
pending = list(manifest["requirements"])
components = {}
while pending:
    req = Requirement(pending.pop())
    if req.marker and not req.marker.evaluate():
        continue
    if req.extras or req.url:
        raise ValueError("Review dependency extras or direct URLs before qualification")
    name = req.name.lower().replace("_", "-")
    dist = distribution(name)
    pin = lock[name]
    if dist.version != pin["version"] or dist.version not in req.specifier:
        raise ValueError(f"Dependency pin mismatch: {name} is {dist.version} in the image, {pin['version']} in the lock")
    if name in components:
        continue
    license_id = dist.metadata.get("License-Expression") or dist.metadata.get("License")
    if license_id != pin["license"]:
        raise ValueError(f"Dependency licence mismatch: {name} is under {license_id}, not {pin['license']}")
    components[name] = {"type": "library", "name": name, "version": dist.version,
                        "purl": f"pkg:pypi/{name}@{dist.version}",
                        "licenses": [{"license": {"id": license_id}}]}
    pending.extend(dist.requires or [])
if components.keys() != lock.keys():
    raise ValueError("Python dependency lock contains unused entries")
print(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
                  "components": [components[key] for key in sorted(components)]}, indent=2))
