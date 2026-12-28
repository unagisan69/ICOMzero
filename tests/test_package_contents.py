"""Exercise the real Debian staging script on Linux, including isolated imports."""

import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest


class PackageContents(unittest.TestCase):
    @unittest.skipUnless(
        platform.system() == "Linux", "Debian staging needs GNU install"
    )
    def test_every_application_module_is_staged_and_new_screens_import(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp) / "stage"
            stage.mkdir()
            env = {
                **os.environ,
                "STAGE": str(stage),
                "APP_INSTALL_DIR": "/usr/lib/icomzero",
                "INSTALL_PREFIX": "/usr",
            }
            subprocess.run(["sh", "packaging/stage.sh"], cwd=root, env=env, check=True)
            installed = stage / "usr/lib/icomzero"
            helper = stage / "usr/lib/icomzero/wifi-power"
            policy = stage / "usr/share/doc/icomzero/icomzero-wifi-power.sudoers"
            self.assertEqual(
                helper.read_bytes(), (root / "app/wifi_power.py").read_bytes()
            )
            self.assertFalse((stage / "etc/sudoers.d").exists())
            self.assertEqual(helper.stat().st_mode & 0o777, 0o755)
            self.assertEqual(policy.stat().st_mode & 0o777, 0o644)
            self.assertIn('/usr/lib/icomzero/wifi-power ""', policy.read_text())
            self.assertEqual(
                subprocess.run(
                    [sys.executable, "-I", str(helper), "--unexpected"],
                    capture_output=True,
                    check=False,
                ).returncode,
                2,
            )
            for source in (root / "app").glob("*.py"):
                self.assertEqual(
                    (installed / source.name).read_bytes(),
                    source.read_bytes(),
                    source.name,
                )
            env.update(
                PYTHONPATH=str(installed), XDG_CONFIG_HOME=str(Path(temp) / "config")
            )
            subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import diagnostics, desktop_log, desktop_theme, log_management, ft8log; print('Staged application imports passed')",
                ],
                cwd=temp,
                env=env,
                check=True,
            )
