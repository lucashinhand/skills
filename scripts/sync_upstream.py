#!/usr/bin/env python3
"""Copy the latest grilling skills from mattpocock/skills into skills/, so one install covers them.

Never edit the copies: the next run replaces them. Review the diff before merging it.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = "https://github.com/mattpocock/skills"
SKILLS = ("productivity/grilling", "engineering/domain-modeling", "productivity/grill-me", "engineering/grill-with-docs")
NOTICES = ROOT / "THIRD-PARTY-NOTICES.md"


def copies():
    return [ROOT / "skills" / Path(skill).name for skill in SKILLS]


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, encoding="utf-8").stdout.strip()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as checkout:
        # Links check out as text files, so a planted one can't copy a private local file in here.
        git("clone", "--quiet", "--depth", "1", "-c", "core.symlinks=false", UPSTREAM, checkout)
        commit = git("-C", checkout, "rev-parse", "HEAD")
        sources = [Path(checkout) / "skills" / skill for skill in SKILLS]
        missing = [str(source.relative_to(checkout)) for source in sources if not (source / "SKILL.md").is_file()]
        if missing:
            raise SystemExit(f"Not in {UPSTREAM} any more, nothing copied: {', '.join(missing)}")
        for source, target in zip(sources, copies()):
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(source, target)
            print(f"synced {target.relative_to(ROOT)}")
        names = ", ".join(f"`{target.name}`" for target in copies())
        licence = (Path(checkout) / "LICENSE").read_text(encoding="utf-8")
        NOTICES.write_text(f"# Third-party notices\n\n{names} are unmodified copies from [mattpocock/skills]({UPSTREAM}) "
                           f"at commit `{commit}`, made by `scripts/sync_upstream.py`.\n\n```text\n{licence.strip()}\n```\n",
                           encoding="utf-8")
