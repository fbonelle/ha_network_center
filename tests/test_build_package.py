"""Archive entries are dated from the version, so an update never reuses stale compiled modules."""

import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location("build_package", Path(__file__).resolve().parents[1] / "scripts" / "build_package.py")
assert SPEC and SPEC.loader
build_package = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_package)


class EntryDateTests(unittest.TestCase):
    def test_each_release_is_later_than_the_previous_one(self):
        versions = ["2026.12.0.49", "2026.12.0.50", "2026.12.1.0", "2027.1.0.1"]
        dates = [build_package.entry_date(version) for version in versions]
        self.assertEqual(dates, sorted(dates))
        self.assertEqual(len(set(dates)), len(dates))

    def test_the_date_is_valid_for_a_zip_entry(self):
        self.assertEqual(build_package.entry_date("2026.12.0.50"), (2026, 12, 1, 0, 50, 0))
        self.assertGreaterEqual(build_package.entry_date("2026.12.0.0")[0], 1980)


class CompressedScriptTests(unittest.TestCase):
    def test_each_script_ships_with_an_identical_gzip_copy(self):
        import gzip
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from zipfile import ZipFile

        with TemporaryDirectory() as folder, patch("builtins.print"):
            package = build_package.build(Path(folder))
            with ZipFile(package) as archive:
                names = set(archive.namelist())
                scripts = [name for name in names if name.endswith(".js")]
                self.assertTrue(scripts)
                for name in scripts:
                    self.assertIn(name + ".gz", names)
                    self.assertEqual(gzip.decompress(archive.read(name + ".gz")), archive.read(name))


class MarketplaceArchiveTests(unittest.TestCase):
    def test_the_marketplace_archive_holds_the_same_files_at_its_root(self):
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from zipfile import ZipFile

        manifest = json.loads((Path(__file__).resolve().parents[1] / "hacs.json").read_text())
        self.assertTrue(manifest["zip_release"])
        with TemporaryDirectory() as folder, patch("builtins.print"):
            package = build_package.build(Path(folder))
            marketplace = Path(folder) / manifest["filename"]
            with ZipFile(package) as archive, ZipFile(marketplace) as release:
                prefix = "custom_components/ha_network_center/"
                self.assertEqual({prefix + name for name in release.namelist()}, set(archive.namelist()))
                self.assertIn("manifest.json", release.namelist())
                for name in release.namelist():
                    self.assertEqual(release.read(name), archive.read(prefix + name))
                    self.assertEqual(release.getinfo(name).date_time, archive.getinfo(prefix + name).date_time)
            self.assertTrue(marketplace.with_suffix(".zip.sha256").read_text().endswith("  " + marketplace.name + "\n"))


if __name__ == "__main__":
    unittest.main()
