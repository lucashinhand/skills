import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
LISTED = json.loads((ROOT / "skills/sync-external-skills/package.json").read_text(encoding="utf-8"))["skills"]


class ExternalSkillTests(unittest.TestCase):
    def test_the_skills_pickup_starts_are_listed(self):
        pickup = (ROOT / "skills/pickup/SKILL.md").read_text(encoding="utf-8")
        for name in ("grilling", "domain-modeling"):
            with self.subTest(skill=name):
                self.assertIn(f"`{name}`", pickup)
                self.assertIn(f"mattpocock/skills@{name}", LISTED)

    def test_the_readme_matches_the_list(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        by_source = {}
        for entry in LISTED:
            self.assertIn(f'"{entry}"', readme)
            source, name = entry.split("@")
            by_source.setdefault(source, []).append(name)
        for source, names in by_source.items():
            self.assertIn(f"npx skills add {source} -g -s {' '.join(names)} -a", readme)


if __name__ == "__main__":
    unittest.main()
