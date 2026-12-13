#!/usr/bin/env python3
"""Copy shared/ modules into every skill that carries them, so each installs on its own."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "shared" / "reviewer_transport.py"
SKILLS = ("review-plan", "review-impl", "consultant")


def targets():
    return [ROOT / "skills" / skill / "scripts" / SOURCE.name for skill in SKILLS]


if __name__ == "__main__":
    for target in targets():
        shutil.copyfile(SOURCE, target)
        print(f"synced {target.relative_to(ROOT)}")
