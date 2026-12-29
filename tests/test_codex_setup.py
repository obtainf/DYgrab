"""Exercise only isolated directories. Never write a real user skill."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json
import subprocess
import sys

import _support
sys.path.insert(0, str(_support.PROJECT))
import install


class CodexSetup(TestCase):
    def setUp(self):
        tmp = _support.temporary_files()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        root = self.home.parent / "project"
        self.source = root / ".agents" / "skills" / "dygrab" / "SKILL.md"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("sample", "utf8")
        self.target = self.home / ".agents" / "skills" / "dygrab"
        for setting in (patch.object(install, "ROOT", root),
                        patch.object(Path, "home", return_value=self.home)):
            setting.start()
            self.addCleanup(setting.stop)

    def test_repeat_install_and_locate(self):
        install.register_skill()
        install.register_skill()
        cfg = json.loads((self.target / "workspace.json").read_text("utf8"))
        self.assertEqual(Path(cfg["root"]), install.ROOT)
        self.assertEqual(Path(cfg["python"]), Path(sys.executable).resolve())
        self.assertEqual((self.target / "SKILL.md").read_bytes(), self.source.read_bytes())

    def test_update_only_unmodified_skill(self):
        install.register_skill()
        self.source.write_text("updated", "utf8")
        install.register_skill()
        skill = self.target / "SKILL.md"
        self.assertEqual(skill.read_text("utf8"), "updated")
        skill.write_text("custom", "utf8")
        with self.assertRaises(ValueError):
            install.register_skill()
        self.assertEqual(skill.read_text("utf8"), "custom")

    def test_unmanaged_files_retained(self):
        self.target.mkdir(parents=True)
        config = self.target / "workspace.json"
        config.write_text("{}", "utf8")
        with self.assertRaises(ValueError):
            install.register_skill()
        self.assertEqual(config.read_text("utf8"), "{}")
        self.assertFalse((self.target / "SKILL.md").exists())

    def test_failed_gpu_check_does_not_register(self):
        with (patch.object(install, "CACHE", install.ROOT / "cache"),
              patch.object(install, "install_wheels"), patch.object(install, "fetch"),
              patch.object(sys, "argv", ["install.py", "--codex", "--gpu"]),
              patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "doctor")) as run,
              self.assertRaises(subprocess.CalledProcessError)):
            install.main()
        self.assertEqual(run.call_args.args[0][-3:], ["doctor", "--smoke", "--gpu"])
        self.assertFalse(self.target.exists())
