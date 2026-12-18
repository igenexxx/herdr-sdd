"""Tests for Variant B Herdr sidebar config.toml updater."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from herdr_hud.config import load_config
from herdr_hud.sidebar import apply_sidebar_config


class SidebarSetupTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config()

    def test_appends_tokens_idempotently_with_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.toml"
            cfg_file.write_text('onboarding = false\n[theme]\nname = "one-dark"\n', encoding="utf-8")

            res = apply_sidebar_config(cfg_file, self.cfg, verify_cmd=["python3", "-c", "print('config: ok')"])
            self.assertEqual(res["status"], "updated")
            self.assertIsNotNone(res["backup_path"])

            content = cfg_file.read_text(encoding="utf-8")
            self.assertIn("[ui.sidebar.agents]", content)
            self.assertIn("$task", content)
            self.assertIn("[ui.sidebar.spaces]", content)
            self.assertIn("$goal", content)
            self.assertIn("$progress", content)

            # Re-running is a no-op
            res2 = apply_sidebar_config(cfg_file, self.cfg, verify_cmd=["python3", "-c", "print('config: ok')"])
            self.assertEqual(res2["status"], "already_configured")

    def test_reverts_backup_if_validation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config.toml"
            original = 'onboarding = false\n'
            cfg_file.write_text(original, encoding="utf-8")

            res = apply_sidebar_config(cfg_file, self.cfg, verify_cmd=["python3", "-c", "import sys; sys.exit(1)"])
            self.assertEqual(res["status"], "reverted_invalid_config")
            self.assertEqual(cfg_file.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
