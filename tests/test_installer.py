import json
from pathlib import Path
from unittest.mock import patch

import build_release
import installer

from .support import WidgetTest


class InstallerTests(WidgetTest):
    def setUp(self):
        super().setUp()
        build_release.write_manifest()

    def test_install_autostart_and_uninstall_preserve_user_data(self):
        self.assertEqual(installer.main(["install"]), 0)

        base = self.root / "data/linux-desktop-widgets"
        launcher = self.root / ".local/bin/linux-desktop-widgets"
        desktop = self.root / "data/applications/linux-desktop-widgets.desktop"
        service = self.root / "config/systemd/user/linux-desktop-widgets.service"
        enabled = service.parent / "graphical-session.target.wants" / service.name

        self.assertTrue((base / ".widgets-managed").is_file())
        self.assertTrue(launcher.is_file())
        self.assertTrue(launcher.stat().st_mode & 0o111)
        self.assertIn("-m', 'desktop_widgets'", launcher.read_text(encoding="utf-8"))
        self.assertIn("StartupWMClass=linux-desktop-widgets-studio", desktop.read_text(encoding="utf-8"))
        self.assertIn(installer.DESKTOP_MARKER, desktop.read_text(encoding="utf-8"))
        self.assertIn(f"ExecStart={launcher} --runner", service.read_text(encoding="utf-8"))
        self.assertIn("After=graphical-session.target", service.read_text(encoding="utf-8"))

        manifest = json.loads((installer.SOURCE / "MANIFEST.json").read_text(encoding="utf-8"))
        versions = list((base / "versions").iterdir())
        self.assertEqual(len(versions), 1)
        for rel in manifest["files"]:
            self.assertTrue((versions[0] / rel).is_file(), rel)

        self.assertEqual(installer.main(["autostart-on"]), 0)
        self.assertTrue(enabled.is_symlink())
        self.assertEqual(enabled.resolve(), service.resolve())

        self.assertEqual(installer.main(["autostart-off"]), 0)
        self.assertFalse(enabled.exists() or enabled.is_symlink())

        self.assertEqual(installer.main(["autostart-on"]), 0)
        cfg_file = self.root / "config/linux-desktop-widgets/widgets.json"
        state_file = self.root / "state/linux-desktop-widgets/widget-quota-cache.json"
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text('{"enabled": true}\n', encoding="utf-8")
        state_file.write_text('{"gemini_5h": {"remaining": 90}}\n', encoding="utf-8")

        self.assertEqual(installer.main(["uninstall"]), 0)
        self.assertFalse(launcher.exists())
        self.assertFalse(desktop.exists())
        self.assertFalse(service.exists())
        self.assertFalse(enabled.is_symlink())
        self.assertFalse(base.exists())
        self.assertTrue(cfg_file.is_file())
        self.assertTrue(state_file.is_file())

    def test_refuses_to_overwrite_unrelated_launcher(self):
        launcher = self.root / ".local/bin/linux-desktop-widgets"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        launcher.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            installer.main(["install"])

    def test_verified_manifest_rejects_checksum_mismatch(self):
        src = self.root / "repo"
        (src / "desktop_widgets").mkdir(parents=True)
        (src / "desktop_widgets/__init__.py").write_text("__version__ = '0.1.0'\n", encoding="utf-8")
        (src / "MANIFEST.json").write_text(
            json.dumps({"version": "0.1.0", "files": {"desktop_widgets/__init__.py": "0" * 64}}),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            installer.verified_manifest(src)

    def test_rejects_root_user(self):
        with patch.object(installer.os, "geteuid", return_value=0):
            with self.assertRaises(SystemExit):
                installer.main(["install"])
