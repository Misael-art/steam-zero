# SPDX-License-Identifier: GPL-3.0-or-later
import json
import subprocess
from pathlib import Path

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


def test_image_build_uses_locked_runtime_and_remeasures_packages() -> None:
    workflow = (LOCK.parents[2] / ".github/workflows/qml-visual-image.yml").read_text()
    recipe = (LOCK.parent / "Containerfile").read_text()
    refresh, final = recipe.split("FROM ${QML_RUNTIME}")
    assert "ARG QML_RUNTIME=refresh" in refresh
    assert " AS refresh" in refresh and "pacman -Syu" in refresh
    assert "pacman -S" not in final
    assert "pacman -Q " in final and "sha256sum " in final and "qml6 --version" in final
    assert 'if [[ "$GITHUB_EVENT_NAME" == push ]]' in workflow
    assert ".github/workflows/ci.yml" in workflow
    assert 'docker build --build-arg "QML_RUNTIME=$runtime"' in workflow


def test_runtime_selection_fails_closed_on_invalid_push_digest(tmp_path: Path) -> None:
    workflow = (LOCK.parents[2] / ".github/workflows/qml-visual-image.yml").read_text()
    build = workflow.split("      - name: Construir", 1)[1].split("run: |", 1)[1]
    selection = build.split("docker build", 1)[0]
    ci = tmp_path / ".github/workflows/ci.yml"
    ci.parent.mkdir(parents=True)
    image = "ghcr.io/misael-art/steamzero-qml-visual"
    pinned = image + "@sha256:" + "a" * 64

    def select(event: str, images: list[str]) -> subprocess.CompletedProcess[str]:
        ci.write_text("".join(f"      image: {entry}\n" for entry in images))
        return subprocess.run(
            ["bash", "-ec", selection + 'echo "$runtime"'],
            cwd=tmp_path,
            env={"IMAGE": image, "GITHUB_EVENT_NAME": event},
            capture_output=True,
            text=True,
            check=False,
        )

    assert select("push", [pinned]).stdout.strip() == pinned
    assert select("workflow_dispatch", []).stdout.strip() == "refresh"
    for invalid in ([], [image + ":latest"], [pinned[:-1]], [pinned, pinned], ["other/" + pinned]):
        assert select("push", invalid).returncode != 0
