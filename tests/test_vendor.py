import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = '[package]\nname = "consumer"\nversion = "0.1.0"\n'


class VendorTest(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.producer = base / "producer"
        self.consumer = base / "consumer"
        self.consumer.mkdir()
        self.manifest = self.consumer / "Cargo.toml"
        self.clippy = self.consumer / "clippy.toml"
        shutil.copytree(ROOT / "policy", self.producer / "policy")
        (self.producer / "scripts").mkdir()
        self.script = self.producer / "scripts" / "vendor.py"
        shutil.copyfile(ROOT / "scripts" / "vendor.py", self.script)
        self.git("init", "--quiet")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", self.producer, "-c", "user.name=Fixture",
             "-c", "user.email=fixture@example.test", *args], text=True,
        ).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "Policy fixture")

    def run_export(self, *args, status=0, error=None):
        result = subprocess.run(
            [sys.executable, self.script, self.consumer, *args],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        if error is not None:
            self.assertIn(error, result.stderr)

    def test_adopt_and_update_without_changing_local_config(self):
        lints = (self.producer / "policy/lints.toml").read_text()
        config_path = self.producer / "policy/clippy.toml"
        config = config_path.read_text()
        local = '\n[lints.rust.missing_docs]\nlevel = "warn"\n'
        metadata = "\n[package.metadata]\nmetric = nan\n"
        self.manifest.write_text(PACKAGE + metadata + "\n" + lints + local)
        self.clippy.write_text(config + '\ndoc-valid-idents = ["Local", ".."]\n')
        old_manifest = tomllib.loads(self.manifest.read_text().replace(metadata, ""))
        old_config = tomllib.loads(self.clippy.read_text())

        self.run_export()
        self.run_export("--check")
        actual = self.manifest.read_text()
        self.assertIn(metadata, actual)
        self.assertEqual(tomllib.loads(actual.replace(metadata, "")), old_manifest)
        self.assertEqual(tomllib.loads(self.clippy.read_text()), old_config)
        before = self.clippy.read_bytes()

        config_path.write_text(config.replace(" = 100", " = 101"))
        self.run_export(status=1, error="differs")
        self.assertEqual(self.clippy.read_bytes(), before)
        self.commit()
        commit = self.git("rev-parse", "HEAD")
        self.run_export("--check", status=1, error="Cargo.toml, clippy.toml")
        self.assertEqual(self.clippy.read_bytes(), before)
        self.run_export()
        self.run_export("--check")
        self.assertIn(f"commit={commit}", self.manifest.read_text())
        self.assertTrue(self.manifest.read_text().endswith(local))
        old_config["too-many-lines-threshold"] = 101
        self.assertEqual(tomllib.loads(self.clippy.read_text()), old_config)

    def test_workspace_scope_preserves_members_and_package_lints(self):
        local = PACKAGE + '\n[workspace]\nmembers = ["member"]\n\n[lints]\nworkspace = true\n'
        self.manifest.write_text(local)
        self.run_export("--workspace")
        self.run_export("--workspace", "--check")
        actual = tomllib.loads(self.manifest.read_text())
        shared = tomllib.loads((self.producer / "policy/lints.toml").read_text())
        self.assertEqual(actual["workspace"], {"members": ["member"], **shared})
        self.assertEqual(actual["lints"], {"workspace": True})
        self.run_export(status=1, error="package inherits lints")

    def test_refuse_local_conflict_before_touching_other_file(self):
        self.manifest.write_text(PACKAGE)
        local = "too-many-lines-threshold = 90\n"
        self.clippy.write_text(local)
        self.run_export(status=1, error="overlaps the policy")
        self.assertEqual(self.manifest.read_text(), PACKAGE)
        self.assertEqual(self.clippy.read_text(), local)

    def test_refuse_edited_region_and_symlink(self):
        self.manifest.write_text(PACKAGE)
        self.run_export()
        snapshot = self.clippy.read_text()
        indented = snapshot.replace("# BEGIN", " # BEGIN").replace("# END", " # END")
        self.clippy.write_text(indented)
        self.run_export(status=1, error="malformed")
        self.assertEqual(self.clippy.read_text(), indented)
        edited = snapshot.replace(" = 100", " = 90")
        self.clippy.write_text(edited)
        self.run_export("--check", status=1, error="edited policy region")
        self.run_export(status=1, error="edited policy region")
        self.assertEqual(self.clippy.read_text(), edited)
        target = self.clippy.with_suffix(".local")
        self.clippy.rename(target)
        self.clippy.symlink_to(target)
        self.run_export(status=1, error="symlink")
        self.assertEqual(target.read_text(), edited)


if __name__ == "__main__":
    unittest.main()
