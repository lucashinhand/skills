import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent


def listed(skill):
    return json.loads((ROOT / "skills" / skill / "package.json").read_text(encoding="utf-8"))["skills"]


class ExternalSkillTests(unittest.TestCase):
    def test_the_skills_pickup_starts_are_required(self):
        pickup = (ROOT / "skills/pickup/SKILL.md").read_text(encoding="utf-8")
        for name in ("grilling", "domain-modeling"):
            with self.subTest(skill=name):
                self.assertIn(f"`{name}`", pickup)
                self.assertIn(f"mattpocock/skills@{name}", listed("setup-lucashinhand-skills"))

    def test_the_readme_commands_match_the_lists(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for skill in ("setup-lucashinhand-skills", "lucashinhand-picked"):
            by_source = {}
            for entry in listed(skill):
                source, name = entry.split("@")
                by_source.setdefault(source, []).append(name)
            for source, names in by_source.items():
                with self.subTest(list=skill, source=source):
                    self.assertIn(f"npx skills add {source} -g -s {' '.join(names)} -a", readme)


if __name__ == "__main__":
    unittest.main()
