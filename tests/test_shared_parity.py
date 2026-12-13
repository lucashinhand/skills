import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("sync_shared", ROOT / "scripts" / "sync_shared.py")
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)


class SharedParityTests(unittest.TestCase):
    def test_every_skill_copy_matches_the_source(self):
        """Run scripts/sync_shared.py after editing shared/; copies are never edited."""
        for target in sync.targets():
            with self.subTest(target=target.relative_to(ROOT)):
                self.assertEqual(target.read_bytes(), sync.SOURCE.read_bytes())


if __name__ == "__main__":
    unittest.main()
