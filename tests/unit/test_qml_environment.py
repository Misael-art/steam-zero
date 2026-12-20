# SPDX-License-Identifier: GPL-3.0-or-later
import json

import pytest

from check_qml_environment import LOCK, check


def inventory() -> str:
    contract = json.loads(LOCK.read_text(encoding="utf-8"))
    qt = contract["qt"]
    return "\n".join(
        [
            f"qml={qt['runtimeVersion']}",
            f"qmlPath={qt['qmlPath']}",
            f"qmlSha256={qt['qmlSha256']}",
            f"qt6-declarative {qt['qt6Declarative']}",
            f"qt6-base {qt['qt6Base']}",
            f"qt6-svg {qt['qt6Svg']}",
            f"python {contract['python']}",
            *(f"{name} {value}" for name, value in contract["textStack"].items()),
        ]
    )


def test_image_inventory_matches_each_named_package() -> None:
    assert check(inventory()) == []


@pytest.mark.parametrize(
    "key",
    [
        "qml=",
        "qmlPath=",
        "qmlSha256=",
        "qt6-declarative ",
        "qt6-base ",
        "qt6-svg ",
        "fontconfig ",
        "freetype2 ",
        "harfbuzz ",
        "python ",
    ],
)
def test_rejects_missing_duplicate_or_partial_match(key: str) -> None:
    source = inventory()
    line = next(row for row in source.splitlines() if row.startswith(key))
    assert check(source.replace(line, "other-" + line))
    assert check(source + "\n" + line)
    assert check(source.replace(line, line + "0"))


def test_registry_writes_require_manual_dispatch_after_lock_check() -> None:
    workflow = LOCK.parents[2] / ".github/workflows/qml-visual-image.yml"
    steps = workflow.read_text().split("      - name: ")
    check_index = next(i for i, step in enumerate(steps) if "check_qml_environment.py" in step)
    assert "if:" not in steps[check_index]
    for action in ("docker login", "docker push"):
        indices = [i for i, step in enumerate(steps) if action in step]
        assert len(indices) == 1
        assert indices[0] > check_index
        assert "        if: github.event_name == 'workflow_dispatch'\n" in steps[indices[0]]
