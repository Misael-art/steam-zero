# SPDX-License-Identifier: GPL-3.0-or-later
"""Read an opted-in local RetroFE collection for Studio previews."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from steamzero.adapters.journey_public import project_game_row, project_public_media
from steamzero.adapters.journey_studio import MAX_PREVIEW_ROWS, MAX_PUBLIC_RECORDS
from steamzero.adapters.scene_studio import read_portable_file
from steamzero.domain.media_registry import IMAGE_ASSIGNMENT_KINDS, MEDIA_ROLE_URL_FIELDS
from steamzero.domain.scene_authoring import SceneAuthoringError, validate_collection

_MAX_CATALOG_BYTES = 512 * 1024
_MAX_WALK_ENTRIES = MAX_PUBLIC_RECORDS
_MAX_DEPTH = 6
_PLATFORM_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}")
_PLATFORM_SETTING = re.compile(
    r"^\s*list\.path\s*=\s*%BASE_ITEM_PATH%/([a-zA-Z0-9_-]+)\s*$", re.MULTILINE
)
_IMAGE_SUFFIXES = (".png", ".webp", ".jpg", ".jpeg", ".avif")
_VIDEO_SUFFIXES = (".mp4", ".webm", ".m4v", ".mkv")
_MEDIA_ROLES = {
    "coverUrl": (("cover-front", "cover", "covers", "box"), _IMAGE_SUFFIXES),
    **{
        MEDIA_ROLE_URL_FIELDS[role]: (aliases, _IMAGE_SUFFIXES)
        for role, aliases in IMAGE_ASSIGNMENT_KINDS.items()
        if role != "cover"
    },
    "videoUrl": (("video", "videos"), _VIDEO_SUFFIXES),
}
_AUXILIARY_DIRS = {"bios", "dlc", "patches", "updates"}


class _PreviewBudgetExceeded(ValueError):
    pass


def _contained(path: Path, root: Path) -> Path | None:
    try:
        resolved = path.resolve(strict=True)
        return resolved if resolved.is_relative_to(root) else None
    except (OSError, RuntimeError, ValueError):
        return None


def _file(path: Path, root: Path, suffixes: tuple[str, ...]) -> Path | None:
    resolved = _contained(path, root)
    if (
        resolved is None
        or not resolved.as_posix().isprintable()
        or resolved.suffix.casefold() not in suffixes
    ):
        return None
    try:
        info = resolved.stat()
        return resolved if stat.S_ISREG(info.st_mode) and info.st_size else None
    except OSError:
        return None


def _platforms(root: Path) -> dict[str, tuple[str, tuple[str, ...]]]:
    catalog = _contained(root / "frontend/RetroFE/Config/platform-catalog.json", root)
    if catalog is None:
        return {}
    try:
        fd = os.open(catalog, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_CATALOG_BYTES:
                return {}
            data = stream.read(_MAX_CATALOG_BYTES + 1)
        if len(data) > _MAX_CATALOG_BYTES:
            return {}
        entries = json.loads(data)
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(entries, dict) or entries.get("schema_version") != 1:
        return {}
    systems = entries.get("systems")
    if not isinstance(systems, list) or len(systems) > 512:
        return {}
    platforms: dict[str, tuple[str, tuple[str, ...]]] = {}
    for row in systems:
        if not isinstance(row, dict):
            continue
        name, system, extensions = row.get("display_name"), row.get("id"), row.get("extensions")
        if not isinstance(system, str) or not _PLATFORM_ID.fullmatch(system):
            continue
        if (
            row.get("rom_subdir") != system
            or not isinstance(name, str)
            or not name.strip()
            or not name.isprintable()
        ):
            continue
        if not isinstance(extensions, list) or len(extensions) > 96:
            continue
        suffixes = tuple(
            "." + ext.casefold()
            for ext in extensions
            if isinstance(ext, str) and re.fullmatch("[a-zA-Z0-9]{1,12}", ext)
        )
        if suffixes:
            platforms[system] = (name.strip()[:160], suffixes)
    return platforms


def _paths(root: Path, suffixes: tuple[str, ...]) -> list[Path]:
    files: list[Path] = []
    scanned = 0
    for folder, dirs, names in os.walk(root, followlinks=False):
        relative = Path(folder).relative_to(root)
        scanned += len(dirs) + len(names)
        if scanned > _MAX_WALK_ENTRIES:
            raise _PreviewBudgetExceeded
        dirs[:] = [
            name
            for name in dirs
            if len(relative.parts) < _MAX_DEPTH
            and not name.startswith(".")
            and name.casefold() not in _AUXILIARY_DIRS
        ]
        for name in names:
            file = relative / name
            if (
                name.isprintable()
                and not name.startswith(".")
                and file.suffix.casefold() in suffixes
            ):
                files.append(file)
    return files


def _media_index(root: Path, suffixes: tuple[str, ...]) -> dict[str, list[Path]]:
    result: dict[str, list[Path]] = defaultdict(list)
    for path in _paths(root, suffixes):
        result[path.stem].append(path)
    return result


def _matched_media(
    rom: Path, paths: list[Path], suffixes: tuple[str, ...], *, unique_stem: bool
) -> list[Path]:
    exact = rom.with_suffix("")
    candidates = [path for path in paths if path.with_suffix("") == exact]
    if not candidates and unique_stem and len({path.with_suffix("") for path in paths}) == 1:
        candidates = paths
    return sorted(candidates, key=lambda path: (suffixes.index(path.suffix.casefold()), path))


def _collection_members(
    root: Path, collection: str, platforms: dict[str, tuple[str, tuple[str, ...]]]
) -> dict[str, dict[str, int]]:
    collections = root / "frontend/RetroFE/collections"
    directory = _contained(collections / collection, collections / collection)
    if directory is None or not directory.is_dir():
        return {}
    names = Counter(name for name, _ in platforms.values())
    id_by_name = {name: key for key, (name, _) in platforms.items() if names[name] == 1}
    members: dict[str, dict[str, int]] = defaultdict(dict)
    count = 0
    for index, entry in enumerate(sorted(directory.glob("*.sub"))):
        if index >= 512:
            raise _PreviewBudgetExceeded
        if entry.name.startswith(".") or entry.is_symlink():
            continue
        platform_id = _platform_for_alias(collections, entry.stem, id_by_name)
        if platform_id not in platforms:
            continue
        try:
            content = read_portable_file(entry, 256 * 1024).decode("utf-8-sig")
        except (OSError, UnicodeError, SceneAuthoringError):
            continue
        selected = members[platform_id]
        for line in content.splitlines():
            title = line.strip()
            if 0 < len(title) <= 512 and not title.startswith("#") and title.isprintable():
                if title in selected:
                    continue
                count += 1
                if count > MAX_PUBLIC_RECORDS:
                    raise _PreviewBudgetExceeded
                selected[title] = len(selected)
    return members


def _platform_for_alias(collections: Path, name: str, id_by_name: dict[str, str]) -> str:
    try:
        alias = _contained(collections / name / "settings.conf", collections)
        setting = (
            _PLATFORM_SETTING.search(read_portable_file(alias, 64 * 1024).decode("utf-8-sig"))
            if alias is not None
            else None
        )
    except (OSError, UnicodeError, SceneAuthoringError):
        setting = None
    return setting[1] if setting else id_by_name.get(name, "")


def _menu_file(directory: Path, name: str) -> list[str] | None:
    path = directory / name
    try:
        text = read_portable_file(path, 256 * 1024).decode("utf-8-sig")
    except (OSError, UnicodeError, SceneAuthoringError):
        return None
    labels = {
        label: None
        for line in text.splitlines()
        if (label := line.strip())
        and label.isprintable()
        and not label.startswith("#")
        and len(label) <= 160
    }
    if len(labels) > MAX_PUBLIC_RECORDS:
        raise _PreviewBudgetExceeded
    return list(labels)


def _menu_rows(
    root: Path, collection: str, platforms: dict[str, tuple[str, tuple[str, ...]]]
) -> list[dict[str, Any]] | None:
    collections = root / "frontend/RetroFE/collections"
    directory = _contained(collections / collection, collections / collection)
    if directory is None or not directory.is_dir():
        return None
    names = Counter(name for name, _ in platforms.values())
    id_by_name = {name: key for key, (name, _) in platforms.items() if names[name] == 1}
    entries = _menu_file(directory, "menu.txt")
    can_navigate = entries is not None
    if entries is None:
        # Include lists for options are labels. Settings and their launchers
        # stay outside the scene; a collection of games uses the .sub adapter.
        if next(directory.glob("*.sub"), None) is not None:
            return None
        entries = _menu_file(directory, "include.txt")
    if entries is None:
        return None
    rows: list[dict[str, Any]] = []
    for name in entries:
        identity = hashlib.sha256(os.fsencode(name)).hexdigest()[:24]
        row: dict[str, Any] = {"id": f"retrofe-menu:{identity}", "name": name, "title": name}
        if can_navigate:
            try:
                label = validate_collection(name)
            except SceneAuthoringError:
                label = ""
            target = _contained(collections / label, collections / label) if label else None
            if target is not None and target.is_dir():
                platform = _platform_for_alias(collections, label, id_by_name)
                has_collection = (target / "menu.txt").is_file() or (
                    platform not in platforms
                    and (
                        next(target.glob("*.sub"), None) is not None
                        or (target / "include.txt").is_file()
                    )
                )
                if has_collection:
                    row["previewRoute"] = {"kind": "collection", "name": label}
                elif platform in platforms:
                    row["previewRoute"] = {"kind": "platform", "name": platform}
                    row["platformId"] = platform
        rows.append(row)
    return rows


def _page(rows: list[dict[str, Any]], page: int, answer: dict[str, Any]) -> dict[str, Any]:
    page = min(max(0, page), max(0, len(rows) - 1) // MAX_PREVIEW_ROWS)
    start = page * MAX_PREVIEW_ROWS
    groups: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        initial = unicodedata.normalize("NFD", row["title"].strip())[:1].upper()[:1]
        letter = initial if initial.isalnum() else "#"
        if not groups or groups[-1]["letter"] != letter:
            groups.append({"letter": letter, "index": index})
    answer.update(
        items=rows[start : start + MAX_PREVIEW_ROWS],
        total=len(rows),
        indexGroups=groups,
        state="ready" if rows else "empty",
        page=page,
    )
    return answer


def _rows(
    rom_root: Path,
    media_root: Path | None,
    platform: str,
    name: str,
    suffixes: tuple[str, ...],
    members: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    roms = _paths(rom_root, suffixes)
    stems = Counter(path.stem for path in roms)
    media = [
        (field, folder, extensions, _media_index(folder, extensions))
        for field, (roles, extensions) in _MEDIA_ROLES.items()
        for role in roles
        if media_root is not None
        if (folder := _contained(media_root / role, media_root / role)) is not None
        if folder.is_dir()
    ]
    rows: list[dict[str, Any]] = []
    for rom in roms:
        if members is not None and rom.stem not in members:
            continue
        artwork: dict[str, str] = {}
        for field, folder, extensions, index in media:
            if field in artwork:
                continue
            candidates = _matched_media(
                rom, index.get(rom.stem, []), extensions, unique_stem=stems[rom.stem] == 1
            )
            for candidate in candidates:
                if (asset := _file(folder / candidate, folder, extensions)) is not None:
                    artwork[field] = asset.as_uri()
                    break
        if (not artwork and members is None) or _file(rom_root / rom, rom_root, suffixes) is None:
            continue
        game_id = hashlib.sha256(os.fsencode(f"{platform}/{rom.as_posix()}")).hexdigest()[:24]
        row = project_game_row(
            {"id": game_id, "title": rom.stem, "platformId": platform, "platformName": name},
            source="retrofe-local",
        )
        if row is not None:
            row.update(project_public_media(artwork))
            rows.append(row)
    return sorted(
        rows,
        key=lambda row: (
            members[row["title"]]
            if members is not None
            else not ("coverUrl" in row and "videoUrl" in row),
            row["title"].casefold(),
            row["id"],
        ),
    )


def preview_retrofe_library(
    root: Path,
    *,
    platform: str = "",
    preferred_platform: str = "",
    page: int = 0,
    collection: str = "",
) -> dict[str, Any]:
    """Resolve one page without copying masters or publishing launch entries."""
    options: list[dict[str, str]] = []
    answer: dict[str, Any] = {
        "items": [],
        "total": 0,
        "state": "unavailable",
        "platforms": options,
        "page": 0,
        "platformId": "",
        "pageSize": MAX_PREVIEW_ROWS,
        "source": "retrofe-local",
    }
    collection = validate_collection(collection)
    if collection:
        answer["collection"] = collection
    if not root.is_absolute():
        return answer
    try:
        resolved = root.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return answer
    platforms = _platforms(resolved)
    try:
        if collection and (entries := _menu_rows(resolved, collection, platforms)) is not None:
            answer["menu"] = True
            return _page(entries, page, answer)
        members = _collection_members(resolved, collection, platforms) if collection else {}
    except _PreviewBudgetExceeded:
        answer["state"] = "budget-exceeded"
        return answer
    roms = _contained(resolved / "roms", resolved / "roms")
    media = _contained(resolved / "media", resolved / "media")
    if roms is None or (media is None and not collection):
        return answer
    available: dict[str, tuple[Path, Path | None, tuple[str, ...], str]] = {}
    for key, (name, extensions) in platforms.items():
        if collection and not members.get(key):
            continue
        rom_dir = _contained(roms / key, roms / key)
        media_dir = _contained(media / key, media / key) if media is not None else None
        if media_dir is not None and not media_dir.is_dir():
            media_dir = None
        if rom_dir is not None and rom_dir.is_dir() and (collection or media_dir is not None):
            available[key] = (rom_dir, media_dir, extensions, name)
            options.append({"id": key, "name": name})
    options.sort(key=lambda option: (option["name"].casefold(), option["id"]))
    if not options:
        if collection and platforms:
            answer["state"] = "empty"
        return answer
    selected = platform or (
        preferred_platform if preferred_platform in available else options[0]["id"]
    )
    answer["platformId"] = selected
    if selected not in available:
        return answer
    rom_dir, media_dir, extensions, name = available[selected]
    try:
        rows = _rows(rom_dir, media_dir, selected, name, extensions, members.get(selected))
    except _PreviewBudgetExceeded:
        answer["state"] = "budget-exceeded"
        return answer
    return _page(rows, page, answer)
