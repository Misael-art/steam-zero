# SPDX-License-Identifier: GPL-3.0-or-later
"""Contrato das opções de sessão do HD Pack do Mesen."""

from steamzero.domain.nes_famicom import MesenHdPack, mesen_hd_pack_model


def test_hd_pack_session_transports_options_without_claiming_live_frames() -> None:
    model = mesen_hd_pack_model(MesenHdPack.ORIGINAL, state="ready", reason="Pacote encontrado.")

    assert model["options"] == ['mesen_hdpacks = "disabled"']
    assert model["applyMode"] == "next-launch"
    comparison = model["comparison"]
    assert comparison["liveReload"] is False
    assert comparison["frames"] == "unavailable"
    assert comparison["selected"] == "original"
    assert comparison["modes"] == [
        {"id": "original", "options": ['mesen_hdpacks = "disabled"']},
        {"id": "enhanced", "options": ['mesen_hdpacks = "enabled"']},
    ]
    assert "não é recarregado" in comparison["reason"]
    assert "quadros reais" in comparison["reason"]


def test_inherited_hd_pack_keeps_explicit_options_for_the_next_launch() -> None:
    model = mesen_hd_pack_model(MesenHdPack.INHERIT, state="missing", reason="Sem pacote.")

    assert model["options"] == []
    assert model["selected"] == "inherit"
    assert [choice["id"] for choice in model["choices"]] == ["inherit", "original"]
    assert model["comparison"]["modes"][1]["options"] == ['mesen_hdpacks = "enabled"']


def test_enhanced_choice_stays_visible_when_the_pack_is_no_longer_ready() -> None:
    model = mesen_hd_pack_model(MesenHdPack.ENHANCED, state="invalid", reason="Pacote inválido.")

    assert [choice["id"] for choice in model["choices"]] == ["inherit", "original", "enhanced"]
    assert model["options"] == ['mesen_hdpacks = "enabled"']


def _frame(digest: str, path: str) -> dict[str, object]:
    return {
        "source": "observed-launch",
        "width": 256,
        "height": 240,
        "sha256": digest,
        "image": path,
    }


def test_observed_frames_compose_without_reloading_the_running_game() -> None:
    original = "a" * 64
    enhanced = "b" * 64
    model = mesen_hd_pack_model(
        MesenHdPack.ORIGINAL,
        state="ready",
        reason="Pacote encontrado.",
        frames={
            "original": _frame(original, "/library/media/original.png"),
            "enhanced": {
                **_frame(enhanced, "/library/media/enhanced.png"),
                "width": 512,
                "height": 480,
            },
        },
    )

    comparison = model["comparison"]
    assert comparison["liveReload"] is False
    assert comparison["applyMode"] == "next-launch"
    assert comparison["frames"] == [
        {
            "id": "original",
            "label": "Original",
            "width": 256,
            "height": 240,
            "sha256": original,
            "imageUrl": "file:///library/media/original.png",
            "source": "observed-launch",
        },
        {
            "id": "enhanced",
            "label": "HD Pack",
            "width": 512,
            "height": 480,
            "sha256": enhanced,
            "imageUrl": "file:///library/media/enhanced.png",
            "source": "observed-launch",
        },
    ]
    assert "lançamentos anteriores" in comparison["reason"]
    assert "não é recarregado" in comparison["reason"]


def test_incomplete_or_identical_frames_stay_unavailable() -> None:
    digest = "c" * 64
    same = {
        "original": _frame(digest, "/library/media/same.png"),
        "enhanced": _frame(digest, "/library/media/other.png"),
    }
    partial = {"original": _frame(digest, "/library/media/original.png")}
    unsafe = {
        "original": _frame("d" * 64, "/library/../secret.png"),
        "enhanced": _frame("e" * 64, "https://example.invalid/frame.png"),
    }
    live = {
        "original": {**_frame("d" * 64, "/library/media/original.png"), "source": "live"},
        "enhanced": _frame("e" * 64, "/library/media/enhanced.png"),
    }

    for frames in (None, same, partial, unsafe, live):
        comparison = mesen_hd_pack_model(
            MesenHdPack.ENHANCED, state="ready", reason="Pacote encontrado.", frames=frames
        )["comparison"]
        assert comparison["frames"] == "unavailable"
        assert comparison["liveReload"] is False
        assert "ainda não foi capturada" in comparison["reason"]
