"""Build the reproducible archives of the integration.

`ha_network_center-<version>.zip` keeps the `custom_components/ha_network_center/` path, for a
manual installation. `ha_network_center.zip` holds the same entries at its root: hacs.json names
it, and the Marketplace extracts it into `custom_components/ha_network_center/`, so the
Marketplace installs exactly the qualified files, compressed scripts included.
"""

import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "ha_network_center"
# The release asset hacs.json names for the Marketplace: one fixed name for every version.
MARKETPLACE_ARCHIVE = "ha_network_center.zip"


def entry_date(version: str) -> tuple[int, int, int, int, int, int]:
    """The date every archive entry carries: the same on every build, later for each new release.

    Files unpacked with their archive dates then always look newer to Python than the compiled
    copies of the previous release, which it would otherwise reuse for a module whose size did
    not change.
    """
    year, month, patch, revision = (int(part) for part in version.split("."))
    return year, month, min(patch + 1, 28), revision // 60 % 24, revision % 60, 0


def add(archive: ZipFile, name: str, data: bytes, stamp: tuple[int, int, int, int, int, int]) -> None:
    """Write one archive entry with the release's date and ordinary file permissions."""
    info = ZipInfo(name, date_time=stamp)
    info.compress_type = ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data)


def build(output: Path = ROOT / "dist") -> Path:
    minimum = json.loads((ROOT / "hacs.json").read_text())["homeassistant"]
    version = json.loads((COMPONENT / "manifest.json").read_text())["version"]
    if not re.fullmatch(r"20[0-9]{2}\.[1-9][0-9]?\.[0-9]+\.[0-9]+", version):
        raise ValueError("Expected a four-component integration version")
    if version.rsplit(".", 1)[0] != minimum:
        raise ValueError("Core target and minimum must match the integration version")
    constants = (COMPONENT / "const.py").read_text()
    javascript = (COMPONENT / "frontend" / "ha_network_center.js").read_text()
    if f'MIN_CORE = "{minimum}"' not in constants or f'VERSION = "{version}"' not in constants:
        raise ValueError("Backend version constants are out of sync")
    if not re.search(r'integrationVersion\s*=\s*"' + re.escape(version) + '"', javascript):
        raise ValueError("Frontend version is out of sync")

    stamp = entry_date(version)

    output.mkdir(exist_ok=True)
    package = output / f"ha_network_center-{version}.zip"
    marketplace = output / MARKETPLACE_ARCHIVE
    with ZipFile(package, "w") as archive, ZipFile(marketplace, "w") as release:
        for file in sorted(COMPONENT.rglob("*")):
            if not file.is_file() or "__pycache__" in file.parts:
                continue
            # Brand images are the only binary assets: PNG files in brand/.
            brand = file.suffix == ".png" and file.parent.name == "brand"
            if (file.suffix not in {".py", ".json", ".js"} and not brand) or file.is_symlink():
                raise ValueError(f"Unexpected package asset: {file.name}")
            data = file.read_bytes()
            entries = [(file.relative_to(ROOT).as_posix(), data)]
            if file.suffix == ".js":
                # Home Assistant serves a script's ".gz" sibling to browsers that accept gzip.
                # Fixed header time: the same script always gives the same bytes.
                compressed = gzip.compress(data, compresslevel=9, mtime=0)
                if gzip.decompress(compressed) != data:
                    raise ValueError(f"Compressed copy differs from {file.name}")
                entries.append((entries[0][0] + ".gz", compressed))
            for name, content in entries:
                add(archive, name, content, stamp)
                add(release, name.removeprefix("custom_components/ha_network_center/"), content, stamp)
    for built in (package, marketplace):
        digest = sha256(built.read_bytes()).hexdigest()
        built.with_suffix(".zip.sha256").write_text(f"{digest}  {built.name}\n")
        print(built)
    return package


if __name__ == "__main__":
    build()
