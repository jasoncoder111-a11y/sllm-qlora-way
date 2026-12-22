"""Holdout (test15) registry switch must not change pilot defaults and must block QLoRA builds."""
import importlib
import os
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"


def _run(code: str, registry: str | None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("OPIS_REGISTRY", None)
    if registry:
        env["OPIS_REGISTRY"] = registry
    return subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, env=env, capture_output=True, text=True)


class HoldoutSetTests(unittest.TestCase):
    def test_default_paths_unchanged(self):
        r = _run("import common as c; print(c.IS_HOLDOUT, c.SET_INDEX_DIR == c.INDEX_DIR, c.SET_GOLD_DIR == c.GOLD_DIR, len(c.load_drive_sources()['cases']))", None)
        self.assertEqual(r.stdout.split(), ["False", "True", "True", "38"], r.stderr)

    def test_holdout_paths(self):
        r = _run("import common as c; print(c.IS_HOLDOUT, c.SET_NAME, c.SET_GOLD_DIR.name, len(c.load_drive_sources()['cases']))", "drive_sources_test15.json")
        self.assertEqual(r.stdout.split(), ["True", "test15", "test15", "15"], r.stderr)

    def test_is_holdout_case(self):
        sys.path.insert(0, str(SCRIPTS))
        common = importlib.import_module("common")
        self.assertTrue(common.is_holdout_case("ROOT-101"))
        self.assertFalse(common.is_holdout_case("ROOT-038"))

    def test_qlora_build_refuses_holdout(self):
        r = _run("import build_qlora_dataset as b; b.build_all_qlora()", "drive_sources_test15.json")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Refusing", r.stderr + r.stdout)


if __name__ == "__main__":
    unittest.main()
