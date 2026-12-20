# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the SteamZero Minecraft touch companion using a supplied Java toolchain."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src/steamzero/adapters/minecraft_touch_bridge"
SMOKE = ROOT / "tests/fixtures/TouchBridgeSmoke.java"
MIXIN_SHA256 = "1f0ae44db7295f8626f33b1dc0ad7f043d8954a8d6847247875fcc5dfcecc934"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination for the companion JAR.")
    parser.add_argument(
        "--jdk",
        type=Path,
        required=True,
        help="Java home containing bin/java and normally bin/javac.",
    )
    parser.add_argument("--ecj", type=Path, help="Use this Eclipse compiler JAR with bin/java.")
    parser.add_argument(
        "--mixin-jar", type=Path, required=True, help="Fabric Loader 0.19.5 Mixin compile-time JAR."
    )
    args = parser.parse_args()
    mixin_jar = args.mixin_jar.resolve()
    try:
        with mixin_jar.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        parser.error(f"Mixin JAR unavailable: {mixin_jar}")
    if digest != MIXIN_SHA256:
        parser.error("Mixin JAR does not match Fabric Loader 0.19.5")
    jdk = args.jdk.resolve()
    for program in ("java",) if args.ecj else ("java", "javac"):
        if shutil.which(jdk / "bin" / program) is None:
            parser.error(f"{jdk} does not provide bin/{program}")
    java = str(jdk / "bin/java")
    if args.ecj:
        compiler_jar = args.ecj.resolve()
        if not compiler_jar.is_file():
            parser.error(f"Eclipse compiler JAR unavailable: {compiler_jar}")
        compiler = (java, "-jar", str(compiler_jar), "-17")
    else:
        compiler = (str(jdk / "bin/javac"), "--release", "17")
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".touch-bridge-", dir=output.parent) as work:
        directory = Path(work)
        classes = directory / "classes"
        classes.mkdir()
        subprocess.run(
            (
                *compiler,
                "-g:none",
                "-proc:none",
                "-classpath",
                str(mixin_jar),
                "-d",
                str(classes),
                str(SOURCE / "TouchBridge.java"),
                str(SOURCE / "FrameTiming.java"),
                str(SOURCE / "DesktopInput.java"),
                str(SOURCE / "mixins/DesktopInputMixins.java"),
                str(SMOKE),
            ),
            check=True,
        )
        subprocess.run(
            (
                java,
                "-cp",
                str(classes),
                "org.steamzero.minecraft.TouchBridgeSmoke",
                str(directory),
            ),
            check=True,
        )
        assembled = directory / "touch-bridge.jar"
        with ZipFile(assembled, "w") as jar:
            manifest = SOURCE / "fabric.mod.json"
            files = [
                (manifest.name, manifest),
                ("steamzero-input.mixins.json", SOURCE / "steamzero-input.mixins.json"),
                *(
                    (path.relative_to(classes).as_posix(), path)
                    for path in sorted(classes.rglob("*.class"))
                    if not path.name.startswith("TouchBridgeSmoke")
                ),
            ]
            for name, source in files:
                entry = ZipInfo(name)
                entry.compress_type = ZIP_DEFLATED
                entry.external_attr = 0o100644 << 16
                jar.writestr(entry, source.read_bytes())
        assembled.replace(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
