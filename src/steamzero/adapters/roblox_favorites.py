# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Roblox public links stored in the canonical favorites collection."""

from __future__ import annotations

import configparser
import fcntl
import os
import re
import shutil
import stat
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self
from urllib.parse import parse_qs, urlsplit

from steamzero.adapters.launcher_process import spawn_supervised
from steamzero.core import fs, ids, paths
from steamzero.core.errors import SteamZeroError
from steamzero.domain.collections import CollectionManager

_PLACE = r"[1-9][0-9]{0,19}"
_PLACE_PAGE = re.compile(rf"/(?:[a-z]{{2}}(?:-[a-z]{{2}})?/)?games/({_PLACE})(?:/[^/]+)?/?")
_SHARE = r"[0-9a-fA-F]{32}"
_JOIN = r"[A-Za-z0-9]{1,32}"
_DIRECT = re.compile(rf"roblox://placeId=({_PLACE})\Z")
_PRIVATE_TARGET_FIELDS = frozenset(
    {"accesscode", "linkcode", "privateserverlinkcode", "gameinstanceid", "userid", "launchdata"}
)
_ROBLOX_REF = re.compile(
    rf"port:roblox-(?:place-({_PLACE})|share-({_SHARE})|affiliate-({_SHARE})|join-({_JOIN}))\Z"
)
_SOBER_APP = "org.vinegarhq.Sober"
_SOBER_REF = re.compile(rf"app/{re.escape(_SOBER_APP)}/([a-z0-9_]+)/([a-zA-Z0-9_.-]+)")
_FLATPAK_COMMIT = re.compile(r"[0-9a-f]{64}")
_FLATPAK_INFO_BYTES = 32 * 1024
_INSTANCE_ID = re.compile(r"[0-9]{1,16}")
_PROCESS_ID = re.compile(r"[1-9][0-9]{0,9}")
_STARTUP_TIMEOUT = 0.5
_ATTEMPT_MAX_AGE = 30 * 60
_ATTEMPT_BYTES = 512
_PENDING_OPENING = "pending-opening"


@dataclass(frozen=True)
class RobloxLink:
    ref: str
    page: str
    label: str
    uri: str | None = None

    @classmethod
    def from_ref(cls, ref: str) -> Self | None:
        match = _ROBLOX_REF.fullmatch(ref)
        if match is None:
            return None
        place, share, affiliate, join = match.groups()
        if place is not None:
            return cls(
                ref,
                f"https://www.roblox.com/games/{place}",
                f"Experiência {place}",
                f"roblox://placeId={place}",
            )
        if join is not None:
            return cls(
                ref, f"https://www.roblox.com/join/{join}", f"Experiência compartilhada · {join}"
            )
        code = share or affiliate
        link_type = "ExperienceDetails" if share is not None else "ExperienceAffiliate"
        target = f"code={code}&type={link_type}"
        # The public share redirect publishes this URI for opening the app.
        uri = f"roblox://navigation/share_links?{target}" if share is not None else None
        return cls(
            ref,
            f"https://www.roblox.com/share?{target}",
            f"Experiência compartilhada · {code[-8:]}",
            uri,
        )

    @classmethod
    def parse(cls, value: str) -> Self:
        if not value or len(value) > 1024 or any(not char.isprintable() for char in value):
            raise SteamZeroError(
                "E-API-SCHEMA", detail="Cole um link público de experiência do Roblox."
            )
        try:
            candidate = value.strip()
            direct = _DIRECT.fullmatch(candidate)
            if direct is not None:
                link = cls.from_ref(f"port:roblox-place-{direct[1]}")
                if link is not None:
                    return link
            url = urlsplit(candidate)
            if (
                url.scheme == "https"
                and url.hostname in {"roblox.com", "www.roblox.com"}
                and url.username is None
                and url.password is None
                and url.port in {None, 443}
            ):
                match = _PLACE_PAGE.fullmatch(url.path)
                query = parse_qs(url.query, max_num_fields=16, keep_blank_values=True)
                if match is not None and _PRIVATE_TARGET_FIELDS.isdisjoint(
                    key.casefold() for key in query
                ):
                    link = cls.from_ref(f"port:roblox-place-{match[1]}")
                    if link is not None:
                        return link
                if url.path == "/games/start" and set(query) == {"placeId"}:
                    places = query["placeId"]
                    if len(places) == 1:
                        link = cls.from_ref(f"port:roblox-place-{places[0]}")
                        if link is not None:
                            return link
                join = re.fullmatch(rf"/join/({_JOIN})/?", url.path)
                if join is not None and not query and not url.fragment:
                    link = cls.from_ref(f"port:roblox-join-{join[1]}")
                    if link is not None:
                        return link
                if url.path == "/share":
                    codes = query.get("code", [])
                    stamp = query.get("stamp", ["0"])
                    link_type = query.get("type")
                    if (
                        query.keys() <= {"code", "type", "stamp"}
                        and link_type in (["ExperienceDetails"], ["ExperienceAffiliate"])
                        and len(codes) == 1
                        and len(stamp) == 1
                        and re.fullmatch(r"[0-9]{1,16}", stamp[0])
                    ):
                        kind = "share" if link_type == ["ExperienceDetails"] else "affiliate"
                        link = cls.from_ref(f"port:roblox-{kind}-{codes[0].lower()}")
                        if link is not None:
                            return link
        except ValueError:
            pass
        raise SteamZeroError(
            "E-API-SCHEMA", detail="Cole um link público de experiência do Roblox."
        )


@dataclass(frozen=True)
class _SoberDeployment:
    command: tuple[str, ...]
    identity: str | None = None
    running: tuple[tuple[str, str], ...] = field(default=(), compare=False)


def _sober_instance_matches(instance: str, arch: str, branch: str, commit: str) -> bool:
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    if not runtime.is_absolute():
        return False
    directory = runtime / ".flatpak" / instance
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    config = configparser.ConfigParser(interpolation=None)
    try:
        fd = os.open(directory, flags | os.O_DIRECTORY)
        try:
            with os.fdopen(os.open("info", flags | os.O_NONBLOCK, dir_fd=fd), "rb") as handle:
                info = os.fstat(handle.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o022
                    or info.st_size > _FLATPAK_INFO_BYTES
                ):
                    return False
                content = handle.read(_FLATPAK_INFO_BYTES + 1)
        finally:
            os.close(fd)
        if len(content) > _FLATPAK_INFO_BYTES:
            return False
        config.read_string(content.decode("utf-8"))
    except (OSError, ValueError, configparser.Error):
        return False
    return config.get("Application", "name", fallback=None) == _SOBER_APP and all(
        config.get("Instance", key, fallback=None) == value
        for key, value in (
            ("instance-id", instance),
            ("arch", arch),
            ("branch", branch),
            ("app-commit", commit),
        )
    )


def _sober_running_instances(
    flatpak: str, arch: str, branch: str, commit: str
) -> tuple[tuple[str, str], ...] | None:
    try:
        running = subprocess.run(  # noqa: S603 -- consulta local do Flatpak
            (flatpak, "ps", "--columns=application,arch,branch,commit:full,instance,pid"),
            capture_output=True,
            text=True,
            check=False,
            timeout=1,
        )
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return None
    if running.returncode != 0:
        return None
    expected = [_SOBER_APP, arch, branch]
    instances = []
    for line in running.stdout.splitlines():
        entry = line.split()
        if entry[:1] != [_SOBER_APP]:
            continue
        if len(entry) != 6 or entry[:3] != expected:
            return None
        reported_commit, instance, pid = entry[3:]
        if not _INSTANCE_ID.fullmatch(instance) or not _PROCESS_ID.fullmatch(pid):
            return None
        # Flatpak 1.18 abbreviates commits in ps even with the :full formatter.
        if reported_commit != commit and (
            reported_commit != commit[:12]
            or not _sober_instance_matches(instance, arch, branch, commit)
        ):
            return None
        instances.append((instance, pid))
    return tuple(instances)


def _sober_deployment(which: Callable[[str], str | None]) -> _SoberDeployment | None:
    flatpak = which("flatpak")
    if flatpak is None:
        return None
    for scope in ("--user", "--system"):
        try:
            deployment = subprocess.run(  # noqa: S603 -- consulta local de um ref conhecido
                (flatpak, "info", scope, "--show-ref", "--show-commit", _SOBER_APP),
                capture_output=True,
                text=True,
                check=False,
                timeout=1,
            )
        except (OSError, UnicodeError, subprocess.TimeoutExpired):
            continue
        reference, _, commit = deployment.stdout.strip().partition(" ")
        if deployment.returncode == 0 and (ref := _SOBER_REF.fullmatch(reference)):
            arch, branch = ref.groups()
            options: tuple[str, ...] = (
                flatpak,
                "run",
                scope,
                f"--arch={arch}",
                f"--branch={branch}",
            )
            identity = None
            running = None
            if _FLATPAK_COMMIT.fullmatch(commit):
                options = (*options, f"--commit={commit}")
                running = _sober_running_instances(flatpak, arch, branch, commit)
                if running is not None:
                    identity = f"{scope} {reference} {commit}"
            return _SoberDeployment((*options, _SOBER_APP), identity, running or ())
    return None


def _launch_link(argv: tuple[str, ...]) -> int:
    child = spawn_supervised(argv, stdout=subprocess.DEVNULL)
    try:
        status = child.wait(timeout=_STARTUP_TIMEOUT)
    except subprocess.TimeoutExpired:
        return child.pid
    if status != 0:
        raise ChildProcessError("O programa recusou a abertura.")
    return child.pid


def _opening_directory() -> Path | None:
    root = paths.state_home()
    if (root / "roblox-direct").exists():
        return fs.ensure_private_child(root, "roblox-direct")
    return None


@contextmanager
def _opening_lock() -> Iterator[Path]:
    root = paths.state_home()
    if not root.exists():
        fs.ensure_dir(root)
    folder = fs.ensure_private_child(root, "roblox-direct")
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="Já há uma abertura do Roblox em curso."
            ) from exc
        yield folder
    finally:
        os.close(fd)


def _private_record(path: Path, limit: int, *, max_age: int | None = None) -> str:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), "rb") as handle:
        info = os.fstat(handle.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_size > limit
            or (max_age is not None and not 0 <= time.time() - info.st_mtime <= max_age)
        ):
            return ""
        return handle.read(limit + 1).decode("ascii")


@dataclass(frozen=True)
class _OpeningAttempt:
    reference: str
    nonce: str
    deployment: str
    launched_pid: str
    running_instances: tuple[str, ...]

    def serialized(self) -> str:
        fields = (self.reference, self.nonce, self.deployment, self.launched_pid)
        return "\n".join((*fields, *self.running_instances))

    def has_running_client(self, deployment: _SoberDeployment) -> bool:
        return any(
            pid == self.launched_pid or instance in self.running_instances
            for instance, pid in deployment.running
        )


def _read_attempt(folder: Path | None) -> _OpeningAttempt | None:
    if folder is not None:
        with suppress(OSError, UnicodeError, ValueError):
            reference, nonce, deployment, pid, *instances = _private_record(
                folder / _PENDING_OPENING, _ATTEMPT_BYTES, max_age=_ATTEMPT_MAX_AGE
            ).split("\n")
            if (
                RobloxLink.from_ref(reference) is not None
                and ids.is_ulid(nonce)
                and (bool(instances) if not pid else _PROCESS_ID.fullmatch(pid))
                and all(_INSTANCE_ID.fullmatch(instance) for instance in instances)
            ):
                return _OpeningAttempt(reference, nonce, deployment, pid, tuple(instances))
    return None


class RobloxFavorites:
    def __init__(
        self,
        *,
        collections: CollectionManager | None = None,
        which: Callable[[str], str | None] = shutil.which,
        spawn: Callable[[tuple[str, ...]], int] | None = None,
        client_command: Callable[[], tuple[str, ...] | None] | None = None,
        discovery: Any | None = None,
    ) -> None:
        self._collections = collections if collections is not None else CollectionManager()
        self._discovery = discovery
        self._which = which
        self._spawn = spawn or _launch_link
        self._client_command = client_command

    def _deployment(self) -> _SoberDeployment | None:
        if self._client_command is None:
            return _sober_deployment(self._which)
        command = self._client_command()
        return _SoberDeployment(command) if command else None

    def view(self) -> dict[str, Any]:
        return self._view(self._deployment())

    def _view(self, deployment: _SoberDeployment | None) -> dict[str, Any]:
        opener = self._which("xdg-open") is not None
        attempt = None
        with suppress(OSError):
            attempt = _read_attempt(_opening_directory())
        discovery: dict[str, Any] = (
            self._discovery.view()
            if self._discovery is not None
            else {"state": "unavailable", "shelves": []}
        )
        names = {
            str(item["id"]): str(item["label"])
            for shelf in discovery.get("shelves", [])
            for item in shelf.get("items", [])
            if isinstance(item, dict) and "id" in item and "label" in item
        }
        saved = {link.ref for link in self._saved_links()}
        for shelf in discovery.get("shelves", []):
            for item in shelf.get("items", []):
                if isinstance(item, dict):
                    item["favorite"] = item.get("id") in saved
                    item["canOpenClient"] = deployment is not None
        favorites = [
            {
                "id": link.ref,
                # A favorite saved from a link gets its public name once a list shows it.
                "label": names.get(link.ref, link.label),
                "canOpenClient": deployment is not None and link.uri is not None,
                "opensDirectly": (
                    deployment is not None
                    and deployment.identity is not None
                    and link.uri is not None
                    and self._matches_observation(link, deployment.identity)
                ),
            }
            for link in self._saved_links()
        ]
        result = {"favorites": favorites, "canOpenPage": opener, "discovery": discovery}
        if (
            attempt is not None
            and deployment is not None
            and attempt.deployment == deployment.identity
            and (
                any(row["id"] == attempt.reference for row in favorites)
                or attempt.reference in names
            )
        ):
            result["pendingOpening"] = {"id": attempt.reference, "attemptId": attempt.nonce}
            result["openingReady"] = attempt.has_running_client(deployment)
        return result

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = payload.get("action")
        if (
            action == "save"
            and set(payload) == {"action", "url"}
            and isinstance(payload["url"], str)
        ):
            self._set(RobloxLink.parse(payload["url"]), True)
            return self.view()
        reference = payload.get("id")
        fields = {"action", "id"}
        if action == "record-opening":
            fields.update(("attemptId", "opened"))
        if set(payload) != fields or not isinstance(reference, str):
            raise SteamZeroError("E-API-SCHEMA", detail="Escolha um favorito do Roblox.")
        link = next((item for item in self._saved_links() if item.ref == reference), None)
        if link is None and self._discovery is not None and self._discovery.entry(reference):
            # Listed experiences can be opened or saved without pasting a link.
            link = RobloxLink.from_ref(reference)
        if link is None:
            raise SteamZeroError("E-API-SCHEMA", detail="Favorito do Roblox indisponível.")
        if action == "favorite":
            self._set(link, True)
            return self.view()
        if action == "record-opening":
            return self._record_opening(link, payload["attemptId"], payload["opened"])
        if action == "remove":
            with _opening_lock() as folder:
                self._forget_observation(link)
                self._set(link, False)
                if (attempt := _read_attempt(folder)) is not None and attempt.reference == link.ref:
                    fs.remove_file(folder / _PENDING_OPENING)
            return self.view()
        if action not in ("page", "client"):
            raise SteamZeroError("E-API-SCHEMA", detail="Ação Roblox desconhecida.")
        if action == "client" and link.uri is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="Use Abrir página para esta experiência."
            )
        with _opening_lock() as folder:
            fs.remove_file(folder / _PENDING_OPENING)
            if action == "client" and link.uri is not None:
                result = self._open_client(folder, link, link.uri)
                if result is not None:
                    return result
            page = self._open_page(link, after_client=action == "client")
        return {**page, **self.view()} if action == "client" else page

    def _open_page(self, link: RobloxLink, *, after_client: bool) -> dict[str, str]:
        opener = self._which("xdg-open")
        if opener is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail=(
                    "Não foi possível iniciar o cliente Roblox."
                    if after_client
                    else "Abridor de links do desktop indisponível."
                ),
            )
        try:
            self._spawn((opener, link.page))
        except OSError as exc:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="Não foi possível abrir a página do Roblox."
            ) from exc
        return {"status": "requested", "route": "page"}

    def _open_client(
        self, folder: Path, link: RobloxLink, uri: str
    ) -> dict[str, str | bool] | None:
        deployment = self._deployment()
        if deployment is None:
            return None
        try:
            pid = str(self._spawn((*deployment.command, uri)))
        except OSError:
            with suppress(OSError):
                self._forget_observation(link)
            return None
        result: dict[str, str | bool] = {"status": "requested", "route": "client"}
        if deployment.identity is not None:
            # A running Sober can receive the URI from another Flatpak invocation.
            after = self._deployment()
            if after is None or after != deployment:
                return {**result, "opensDirectly": False}
            if _PROCESS_ID.fullmatch(pid):
                registered = {instance for instance, wrapper in after.running if wrapper == pid}
                existing = {instance for instance, _ in deployment.running}
                attempt = _OpeningAttempt(
                    link.ref,
                    ids.new_ulid(),
                    deployment.identity,
                    "" if registered else pid,
                    tuple(sorted(existing | registered)),
                )
                document = attempt.serialized()
                if len(document) <= _ATTEMPT_BYTES:
                    with suppress(OSError):
                        fs.write_atomic_text(folder / _PENDING_OPENING, document)
                        result["attemptId"] = attempt.nonce
                        result["openingReady"] = attempt.has_running_client(after)
            result["opensDirectly"] = self._matches_observation(link, deployment.identity)
        return result

    def _record_opening(self, link: RobloxLink, attempt: object, opened: object) -> dict[str, Any]:
        if not isinstance(attempt, str) or not ids.is_ulid(attempt) or not isinstance(opened, bool):
            raise SteamZeroError("E-API-SCHEMA", detail="Resultado de abertura inválido.")
        with _opening_lock() as folder:
            deployment = self._deployment()
            pending = _read_attempt(folder)
            if (
                deployment is None
                or deployment.identity is None
                or pending is None
                or pending.reference != link.ref
                or pending.nonce != attempt
                or pending.deployment != deployment.identity
                or link not in self._saved_links()
            ):
                raise SteamZeroError(
                    "E-TX-STALE-PLAN",
                    detail="A tentativa mudou. Abra o favorito e confira novamente.",
                )
            if opened:
                if not pending.has_running_client(deployment):
                    raise SteamZeroError(
                        "E-TX-STALE-PLAN",
                        detail=(
                            "A sessão do cliente não corresponde à tentativa. "
                            "Abra o favorito novamente."
                        ),
                    )
                fs.write_atomic_text(folder / link.ref, deployment.identity)
            else:
                self._forget_observation(link)
            fs.remove_file(folder / _PENDING_OPENING)
        return self._view(deployment)

    def _matches_observation(self, link: RobloxLink, identity: str) -> bool:
        try:
            receipt = self._observation_path(link)
            if receipt is None:
                return False
            return _private_record(receipt, len(identity)) == identity
        except (OSError, UnicodeError):
            return False

    @staticmethod
    def _observation_path(link: RobloxLink) -> Path | None:
        folder = _opening_directory()
        return folder / link.ref if folder is not None else None

    def _forget_observation(self, link: RobloxLink) -> None:
        receipt = self._observation_path(link)
        if receipt is not None:
            fs.remove_file(receipt)

    def _saved_links(self) -> list[RobloxLink]:
        return [
            link
            for ref in self._collections.state()["favorites"]
            if (link := RobloxLink.from_ref(ref)) is not None
        ]

    def _set(self, link: RobloxLink, favorite: bool) -> None:
        if favorite == (link in self._saved_links()):
            return
        plan = self._collections.plan(
            {"actionId": "favorite.set", "gameRef": link.ref, "value": favorite}
        )
        self._collections.apply(plan["planId"], plan["confirmToken"])
