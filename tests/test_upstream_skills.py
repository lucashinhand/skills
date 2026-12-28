import importlib.util
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("sync_upstream", ROOT / "scripts" / "sync_upstream.py")
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)


def skill_text(name):
    return (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


class UpstreamSkillTests(unittest.TestCase):
    def test_pickup_can_start_the_skills_it_names(self):
        """A user-invoked skill (disable-model-invocation) can't be started by /pickup."""
        for name in ("grilling", "domain-modeling"):
            with self.subTest(skill=name):
                self.assertIn(f"`{name}`", skill_text("pickup"))
                self.assertNotIn("disable-model-invocation: true", skill_text(name))

    def test_every_skill_a_copy_calls_is_here_too(self):
        for copy in sync.copies():
            for line in skill_text(copy.name).splitlines():
                if "Skill tool" not in line:
                    continue
                for called in re.findall(r'"([a-z-]+)"', line):
                    with self.subTest(skill=copy.name, calls=called):
                        self.assertTrue((ROOT / "skills" / called / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
