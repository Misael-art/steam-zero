# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the package inventory of the pinned QML runner before rendering."""

import argparse
import json
import sys
from pathlib import Path

LOCK = Path(__file__).resolve().parents[1] / "ci/qml-visual/environment.lock.json"


def check(inventory: str, lock_path: Path = LOCK) -> list[str]:
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    qt = lock["qt"]
    expected = {
        "qml": qt["runtimeVersion"],
        "qmlPath": qt["qmlPath"],
        "qmlSha256": qt["qmlSha256"],
        "qt6-declarative": qt["qt6Declarative"],
        "qt6-base": qt["qt6Base"],
        "qt6-svg": qt["qt6Svg"],
        "fontconfig": lock["textStack"]["fontconfig"],
        "freetype2": lock["textStack"]["freetype2"],
        "harfbuzz": lock["textStack"]["harfbuzz"],
        "python": lock["python"],
    }
    actual: dict[str, str] = {}
    errors = []
    for line in inventory.splitlines():
        # The Containerfile emits key=value and pacman's "package version".
        name, _, value = line.partition("=" if "=" in line else " ")
        if name in actual:
            errors.append(f"{name}: registro duplicado")
        actual[name] = value
    for name, version in expected.items():
        if actual.get(name) != version:
            errors.append(f"{name}: esperado {version!r}, observado {actual.get(name)!r}")
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    problems = check(args.inventory.read_text(encoding="utf-8"))
    if problems:
        sys.exit("QML-VISUAL-ENVIRONMENT-001: inventário divergente\n" + "\n".join(problems))
    print("Ambiente QML conferido")
