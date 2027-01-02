# SPDX-License-Identifier: Apache-2.0
"""Offline, deterministic Android APK build from pre-existing tools. Never invokes ADB."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import os
import re
import runpy
import shutil
import struct
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from PIL import Image

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
APK = BUILD / "NaiWa-Companion-unsigned.apk"
SUM = APK.with_suffix(".apk.sha256")
LOGO = ROOT.parent / "brand/phone_logo.png"
ZXING = "8d8064c1636fdaef7189dd9055c7d59950a8940a12f2293956446ec3c109fd82"
DENSITIES = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
ADAPTIVE_ICON = "res/mipmap-anydpi-v26/ic_launcher.xml"


def run(*args: Path | str, data: bytes | None = None) -> None:
    excluded = {"_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "JDK_JAVAC_OPTIONS", "JAVA_TOOL_OPTIONS"}
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith("NAIWA_") and name.upper() not in excluded
    }
    subprocess.run(
        [str(item) for item in args],
        cwd=ROOT,
        input=data,
        check=True,
        timeout=180,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def launcher_images():
    """Keep legacy icons full-size and center the mark on a transparent 108 dp layer."""
    with Image.open(LOGO, formats=["PNG"]) as source:
        if source.mode != "RGBA" or source.width != source.height or source.width < 192:
            raise ValueError("expected a square transparent phone logo")
        for density, side in DENSITIES.items():
            tile = source.resize((side, side), Image.Resampling.LANCZOS)
            yield density, "ic_launcher", tile
            extent = side * 108 // 48
            # Leave 5/32 on each side for a centered 11/16 (68.75%) foreground.
            inset = round(extent * 5 / 32)
            art = extent - 2 * inset
            layer = Image.new("RGBA", (extent, extent))
            layer.paste(source.resize((art, art), Image.Resampling.LANCZOS), (inset, inset))
            yield density, "ic_launcher_foreground", layer


def prepare_resources(folder: Path) -> Path:
    files = shutil.copytree(ROOT / "res", folder / "res")
    (files / "raw").mkdir(exist_ok=True)
    (files / "raw/zxing_license.txt").write_bytes(
        b"ZXing Core 3.5.3, Copyright ZXing authors, Apache-2.0\n"
        + (ROOT.parent / "LICENSE").read_bytes()
    )
    for density, name, image in launcher_images():
        mipmap = files / f"mipmap-{density}"
        mipmap.mkdir(exist_ok=True)
        image.save(mipmap / f"{name}.png", compress_level=9)
    return files


def verify_icons(apk: ZipFile) -> None:
    """Check every packaged RGBA pixel against the legacy and padded adaptive renders."""
    if ADAPTIVE_ICON not in apk.namelist():
        raise ValueError("adaptive launcher missing")
    for density, name, image in launcher_images():
        paths = [
            f"res/mipmap-{density}{qualifier}/{name}.png"
            for qualifier in ("", "-v4")
            if f"res/mipmap-{density}{qualifier}/{name}.png" in apk.namelist()
        ]
        if len(paths) != 1:
            raise ValueError(f"missing or ambiguous {density} {name}")
        with Image.open(io.BytesIO(apk.read(paths[0])), formats=["PNG"]) as actual:
            if (
                actual.size != image.size
                or actual.mode != "RGBA"
                or actual.tobytes() != image.tobytes()
            ):
                raise ValueError(f"incorrect {density} {name}")
            if name == "ic_launcher_foreground":
                # Check visible padding independently of the reference render.
                left, top, right, bottom = actual.getchannel("A").getbbox() or (0, 0, 0, 0)
                margins = (left, top, actual.width - right, actual.height - bottom)
                if not all(0.15 <= m / actual.width <= 0.16 for m in margins):
                    raise ValueError(f"unsafe {density} launcher foreground")


def dump(tool: Path, apk: Path, what: str, *options: str) -> bytes:
    return subprocess.run(
        [str(tool), "dump", what, str(apk), *options],
        check=True,
        capture_output=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def verify_metadata(tool: Path, apk: Path) -> None:
    result = dump(tool, apk, "badging")
    expected = (
        b"package: name='io.naiwa.companion'",
        b"targetSdkVersion:'35'",
        "application-label:'NaiWa 伴侣'".encode("utf-8"),
        b"launchable-activity: name='io.naiwa.companion.MainActivity'",
        b"icon='" + ADAPTIVE_ICON.encode() + b"'",
        b"provides-component:'ime'",
        b"provides-component:'accessibility'",
    )
    if any(value not in result for value in expected) or b"sdkversion:'29'" not in result.lower():
        raise ValueError("unexpected Android manifest metadata")
    # Follow compiled resource IDs rather than assuming any fixed package table ordering.
    resources = dump(tool, apk, "resources")
    ids = {
        name: code
        for code, name in re.findall(
            rb"resource (0x[0-9a-fA-F]+) (?:[\w.]+:)?((?:mipmap|color)/\w+)", resources
        )
    }
    manifest = dump(tool, apk, "xmltree", "--file", "AndroidManifest.xml")
    for attr in (b"icon", b"roundIcon"):
        refs = re.findall(rb":" + attr + rb"\([^)]*\)=@(0x[\da-fA-F]+)", manifest)
        if refs != [ids.get(b"mipmap/ic_launcher")]:
            raise ValueError("unverified launcher reference")
    adaptive = dump(tool, apk, "xmltree", "--file", ADAPTIVE_ICON)
    for layer, name in (
        (b"background", b"color/launcher_background"),
        (b"foreground", b"mipmap/ic_launcher_foreground"),
    ):
        link = re.search(
            rb"E: " + layer + rb" [^\n]*\n[^\n]*:drawable\([^)]*\)=@(0x[\da-fA-F]+)", adaptive
        )
        if not link or link[1] != ids.get(name):
            raise ValueError("unverified adaptive icon layer")
    print("AAPT2: icon + roundIcon -> mipmap/ic_launcher, adaptive layers verified")


def verify(path: Path) -> None:
    with ZipFile(path) as apk:
        if apk.testzip() or len(set(apk.namelist())) != len(apk.namelist()):
            raise ValueError("damaged APK")
        verify_icons(apk)
        if any(
            name not in {"AndroidManifest.xml", "resources.arsc", "classes.dex"}
            and not name.startswith("res/")
            for name in apk.namelist()
        ):
            raise ValueError("unexpected package contents")
        for name in ("AndroidManifest.xml", "resources.arsc", "classes.dex"):
            item = apk.getinfo(name)
            offset = item.header_offset + 30 + len(name.encode()) + len(item.extra)
            if item.compress_type != ZIP_STORED or offset % 4:
                raise ValueError("unaligned package")
        dex = apk.read("classes.dex")
        if not dex.startswith(b"dex\n") or dex[12:32] != hashlib.sha1(dex[32:]).digest():
            raise ValueError("bad DEX signature")
        for component in ("MainActivity", "MirrorService", "SafeAccess", "DesktopKeyboard"):
            if f"Lio/naiwa/companion/{component};".encode() not in dex:
                raise ValueError("missing app component")
        for name in (b"companion/ScopedFolders", b"share/FolderProtocol", b"access/TextEdit"):
            if b"Lio/naiwa/" + name + b";" not in dex:
                raise ValueError("missing scoped transfer or text handler")
        if (
            b"Lcom/google/zxing/qrcode/QRCodeReader;" not in dex
            or b"Lio/naiwa/companion/PairProtocol;" not in dex
            or "res/raw/zxing_license.txt" not in apk.namelist()
        ):
            raise ValueError("missing offline Companion QR reader or license")
        if b"Ljava/lang/ProcessBuilder;" in dex or b"Landroid/content/ClipboardManager;" in dex:
            raise ValueError("unexpected sensitive API")


def align(output: ZipFile, name: str, data: bytes) -> None:
    item = ZipInfo(name, (2000, 1, 1, 0, 0, 0))
    item.create_system = 0
    item.compress_type = ZIP_STORED
    position = output.fp.tell() + 30 + len(name.encode())
    if position % 4:
        padding = -(position + 6) % 4
        item.extra = struct.pack("<HHH", 0xD935, 2 + padding, 4) + bytes(padding)
    output.writestr(item, data)


def resource_tool(folder: Path, tool: Path) -> Path:
    if tool.suffix.lower() == ".jar":
        binary = "aapt2.exe" if os.name == "nt" else "aapt2"
        with ZipFile(tool) as archive:
            tool = folder / binary
            tool.write_bytes(archive.read(binary))
            tool.chmod(0o700)
    return tool


def check_decoder(folder: Path) -> None:
    # Synthetic, expired fixture. No listener or live credentials.
    raw = struct.pack(
        ">16s4sHI32s32s", bytes(16), bytes([10, 1, 2, 3]), 50001, 1090, bytes(range(32)), bytes(32)
    )
    text = b"NWP1" + base64.b64encode(raw)
    matrix = runpy.run_path(str(ROOT.parent / "naiwa" / "qr.py"))["matrix"]
    rows = matrix(text.decode(), size=41, blocks=2, capacity=68, parity=18)
    image = Image.new("L", (49, 49), 255)
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                image.putpixel((x + 4, y + 4), 0)
    pixels = image.resize((294, 294), Image.Resampling.NEAREST).tobytes()
    jar = folder / "app.jar"
    run(
        "javac",
        "-encoding",
        "UTF-8",
        "-proc:none",
        "-classpath",
        jar,
        "-d",
        folder,
        "checks/ScanCheck.java",
    )
    run(
        "java",
        "-cp",
        os.pathsep.join((str(folder), str(jar))),
        "io.naiwa.companion.ScanCheck",
        data=struct.pack(">H", len(text)) + text + pixels,
    )


def assemble(folder: Path, platform: Path, r8: Path, tool: Path, zxing: Path) -> Path:
    if digest(zxing) != ZXING:
        raise ValueError("expected ZXing Core 3.5.3")
    tool = resource_tool(folder, tool)
    resources, base = folder / "resources.zip", folder / "resources.apk"
    generated, classes = folder / "generated", folder / "classes"
    generated.mkdir()
    classes.mkdir()
    run(tool, "compile", "--no-crunch", "--dir", prepare_resources(folder), "-o", resources)
    run(
        tool,
        "link",
        "--manifest",
        "AndroidManifest.xml",
        "-I",
        platform,
        "--java",
        generated,
        "-o",
        base,
        resources,
    )
    run(
        "javac",
        "--release",
        "8",
        "-encoding",
        "UTF-8",
        "-proc:none",
        "-g:none",
        "-Xlint:-options",
        "-classpath",
        os.pathsep.join((str(platform), str(zxing))),
        "-d",
        classes,
        ROOT.parent / "access/src/io/naiwa/access/NodeActions.java",
        ROOT.parent / "access/src/io/naiwa/access/TextEdit.java",
        *sorted((ROOT.parent / "access/src/io/naiwa/share").glob("*.java")),
        *sorted((ROOT / "src").rglob("*.java")),
        *sorted(generated.rglob("*.java")),
    )
    with ZipFile(folder / "app.jar", "w") as jar:
        for path in sorted(classes.rglob("*.class")):
            jar.writestr(ZipInfo(path.relative_to(classes).as_posix()), path.read_bytes())
        # Only the offline QR decoder and common primitives are distributed.
        with ZipFile(zxing) as library:
            for name in sorted(library.namelist()):
                if re.fullmatch(
                    r"com/google/zxing/(?:common/(?:detector/|reedsolomon/)?|"
                    r"qrcode/(?:decoder/|detector/)?)?[^/]+\.class",
                    name,
                ):
                    if name.endswith(
                        ("Writer.class", "MultiFormatReader.class", "MultiFormatWriter.class")
                    ):
                        continue
                    jar.writestr(ZipInfo(name), library.read(name))
    check_decoder(folder)
    dex = folder / "dex"
    dex.mkdir()
    run(
        "java",
        "-cp",
        r8,
        "com.android.tools.r8.D8",
        "--min-api",
        "29",
        "--release",
        "--lib",
        platform,
        "--output",
        dex,
        folder / "app.jar",
    )
    unsigned = folder / "app.apk"
    with ZipFile(base) as source, ZipFile(unsigned, "w") as output:
        for name in sorted(source.namelist()):
            align(output, name, source.read(name))
        align(output, "classes.dex", (dex / "classes.dex").read_bytes())
    verify(unsigned)
    verify_metadata(tool, unsigned)
    return unsigned


def verify_temporary_signature(folder: Path, path: Path, apksig: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Temporary build check")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(hours=1))
        .sign(key, hashes.SHA256())
    )
    signed = sign_verified(folder, path, apksig, key, cert)
    # Studio streams the checked bytes. A v2/v3 signature must preserve every ZIP entry.
    with ZipFile(path) as before, ZipFile(signed) as after:
        end = after.start_dir
        if (
            signed.read_bytes()[end - 16 : end] != b"APK Sig Block 42"
            or sorted(before.namelist()) != sorted(after.namelist())
            or any(before.read(name) != after.read(name) for name in before.namelist())
        ):
            raise ValueError("signed Companion payload differs from the release")


def sign_verified(folder: Path, path: Path, apksig: Path, key, cert) -> Path:
    """No command-line credentials. The JVM receives key bytes on a private pipe."""
    from cryptography.hazmat.primitives import serialization

    run(
        "javac",
        "-encoding",
        "UTF-8",
        "-proc:none",
        "-classpath",
        apksig,
        "-d",
        folder,
        "checks/CheckSigning.java",
    )
    der = serialization.Encoding.DER
    material = key.private_bytes(
        der, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    run(
        "java",
        "-cp",
        os.pathsep.join((str(folder), str(apksig))),
        "CheckSigning",
        path,
        folder / "temporary.apk",
        data=struct.pack(">I", len(material)) + material + cert.public_bytes(der),
    )
    return folder / "temporary.apk"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="verify the existing local unsigned APK"
    )
    for option in ("android-jar", "r8", "aapt2", "apksig"):
        parser.add_argument(f"--{option}", type=Path)
    parser.add_argument("--zxing", type=Path, default=os.environ.get("ZXING_JAR"))
    args = parser.parse_args()
    if (not args.check or args.android_jar) and not args.zxing:
        parser.error("supply --zxing or ZXING_JAR for the offline QR reader")
    if args.check:
        verify(APK)
        if SUM.read_text(encoding="ascii").strip() != f"{digest(APK)}  {APK.name}":
            raise ValueError("unexpected APK digest")
        if (args.android_jar or args.r8) and not (args.android_jar and args.r8 and args.aapt2):
            parser.error("for a reproducibility check supply --android-jar, --r8 and --aapt2")
    elif not all((args.android_jar, args.r8, args.aapt2)):
        parser.error("supply --android-jar, --r8, and --aapt2 or choose --check")
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
        folder = Path(scratch)
        if not args.check or args.android_jar:
            package = assemble(
                folder,
                args.android_jar.resolve(),
                args.r8.resolve(),
                args.aapt2.resolve(),
                args.zxing.resolve(),
            )
            if args.check:
                if package.read_bytes() != APK.read_bytes():
                    raise ValueError("Companion APK differs from the bundled build")
                print("Rebuilt Companion matches bundled APK byte for byte")
        else:
            package = APK
            if args.aapt2:
                verify_metadata(resource_tool(folder, args.aapt2.resolve()), package)
        if args.apksig:
            verify_temporary_signature(folder, package, args.apksig.resolve())
        if not args.check:
            os.replace(package, APK)
            SUM.write_text(f"{digest(APK)}  {APK.name}\n", encoding="ascii", newline="\n")
    print(f"Verified {APK.name} ({APK.stat().st_size} bytes)\nSHA-256 {digest(APK)}")
    print("Phone logo: 5 density variants + 5 adaptive foregrounds, all pixels verified")


if __name__ == "__main__":
    main()
