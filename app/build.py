"""Builds the Mac app and its disk image from this repository: uv run app/build.py [--quick]

It needs an Apple-silicon Mac, Apple's Command Line Tools (xcode-select --install) and uv, and makes, in app/build/:
    Open Skydive.app               the app, with its own Python, packages and speech model
    Open-Skydive-<version>.dmg     the disk image

--quick, while working on it: Python, the packages and the speech model stay as they were built, and there is no disk image.

What goes in: Sources/ compiled; the agent as git has it; Python and Whisper base (parts.json) and the packages
(requirements.txt), each by its checksum; and shims/.

The app is signed with the certificate that all versions have (certificate.py), if its key is on this Mac: macOS remembers the
permissions by it. Without the key the disk image is called ...-try.dmg, as people would have to allow everything again with it.
SKYDIVE_SIGN names another certificate. Apple doesn't know ours, so people have to allow the first opening in System Settings.
"""
# /// script
# requires-python = ">=3.12"
# dependencies = ["dmgbuild==2.0.0", "pyobjc-framework-Quartz==13.1", "pyobjc-framework-CoreText==13.1", "pyobjc-framework-Cocoa==13.1"]
# ///
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import certificate

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT = HERE / "build"
APP = OUT / "Open Skydive.app"
ID = "io.github.azizmuminov.open-skydive"
PARTS = json.loads((HERE / "parts.json").read_text())
PYTHON = PARTS["python"]["version"].rpartition(".")[0]
OLDEST = "14.0"  # macOS: the oldest that MLX runs on
SIGN = os.environ.get("SKYDIVE_SIGN", "")
AGENT = ("*.py", "recipes", "memory", "sounds", "VERSION", "LICENSE")  # of the repository
NOT_NEEDED = ("test", "idlelib", "tkinter", "turtledemo", "turtle.py", "ensurepip", "pydoc_data", "venv", "lib2to3", "site-packages",
              "__pycache__", "config-*-darwin", "_tkinter*", "_test*", "_ctypes_test*")


def run(*args, **k) -> str:
    done = subprocess.run([str(a) for a in args], capture_output=True, text=True, **k)
    if done.returncode:
        raise SystemExit(f"{' '.join(map(str, args))[:200]}\n{done.stdout[-3000:]}{done.stderr[-3000:]}")
    return done.stdout


def say(what: str) -> None:
    print(what, flush=True)


def fetched(part: dict) -> Path:
    """A file from the net, by its checksum: from an earlier build, if it is still there."""
    kept = OUT / "downloads" / part["sha256"]
    if not kept.exists():
        say(f"  downloading {part['url'].rpartition('/')[2]}")
        kept.parent.mkdir(parents=True, exist_ok=True)
        half = kept.with_suffix(".part")
        urllib.request.urlretrieve(part["url"], half)
        half.rename(kept)
    have = hashlib.sha256(kept.read_bytes()).hexdigest()
    if have != part["sha256"]:
        kept.unlink()
        raise SystemExit(f"{part['url']} isn't the expected file: its checksum is {have}")
    return kept


def runtime(to: Path) -> Path:
    """Python (python-build-standalone: it can be moved), without what the app never uses."""
    whole, lib = OUT / "python", f"python{PYTHON}"
    shutil.rmtree(whole, ignore_errors=True)
    with tarfile.open(fetched(PARTS["python"])) as t:
        t.extractall(whole, filter="data")
    base = whole / "python"
    shutil.copytree(base / "lib" / lib, to / "lib" / lib, symlinks=True, ignore=shutil.ignore_patterns(*NOT_NEEDED))
    shutil.copy2(base / "lib" / f"libpython{PYTHON}.dylib", to / "lib")
    (to / "bin").mkdir()
    shutil.copy2(base / "bin" / lib, to / "bin")
    shutil.rmtree(whole)
    run("install_name_tool", "-id", f"@rpath/libpython{PYTHON}.dylib", to / "lib" / f"libpython{PYTHON}.dylib")
    site = to / "lib" / lib / "site-packages"
    site.mkdir()
    return site


def packages(site: Path) -> None:
    run("uv", "pip", "install", "--quiet", "--target", site, "--no-deps", "--require-hashes", "--only-binary", ":all:", "--python-version", PYTHON,
        "--python-platform", "aarch64-apple-darwin", "-r", HERE / "requirements.txt", env={**os.environ, "MACOSX_DEPLOYMENT_TARGET": OLDEST})
    sound = "_sounddevice_data/portaudio-binaries"
    for d in ("bin", "mlx/include", "mlx/share", "numpy/f2py", "numpy/_core/include", "numpy/_core/lib", "numpy/random/lib", f"{sound}/.github"):
        shutil.rmtree(site / d, ignore_errors=True)
    for d in [*site.rglob("tests"), *site.rglob("__pycache__")]:
        shutil.rmtree(d, ignore_errors=True)
    for f in (site / sound).glob("*.dll"):  # (for Windows)
        f.unlink()
    shutil.copytree(HERE / "shims", site, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))


def agent(to: Path) -> None:
    for name in run("git", "-C", REPO, "ls-files", "-z", "--", *AGENT).split("\0"):
        if name and not ("/" in name and name.endswith(".py")):  # (*.py: also those in folders, which are tests and tools)
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / name, to / name)


def licences(resources: Path, site: Path) -> None:
    """The licence of everything inside, in one file. Those that a package or Python doesn't bring are in licenses/."""
    ours = {f.stem: f.read_text() for f in (HERE / "licenses").glob("*.txt")}
    instead = {"pyobjc": "pyobjc", "mlx-whisper": "mlx-whisper"}
    parts = [("Open Skydive", (REPO / "LICENSE").read_text()), ("Whisper, the speech model", ours["whisper"]), ("Python", (site.parent / "LICENSE.txt").read_text()),
             ("Python: code from others in it", ours["python-parts"])]
    parts += [(f"{name}, in Python", ours[key]) for name, key in (("OpenSSL", "openssl-3"), ("libffi", "libffi"), ("Expat", "expat"), ("mpdecimal", "mpdecimal"),
                                                                 ("bzip2", "bzip2"), ("liblzma", "liblzma"), ("libuuid", "libuuid"))]
    parts += [("PortAudio, in sounddevice", ours["portaudio"]), ("mlx: code from others in it", ours["mlx-parts"]), ("tiktoken: code from others in it", ours["tiktoken-parts"])]
    for info in sorted(site.glob("*.dist-info")):
        name = re.search(r"^Name: (.+)$", (info / "METADATA").read_text(), re.M)[1]
        texts = [f.read_text(errors="replace") for f in sorted(info.rglob("*")) if f.is_file() and re.match(r"(?i)(licen[cs]e|copying|notice|authors)", f.name)]
        if not texts:
            key = next((k for start, k in instead.items() if name.lower().startswith(start)), None)
            if not key:
                raise SystemExit(f"{name} brings no licence text: put it into app/licenses/")
            texts = [ours[key]]
        parts.append((name, "\n\n".join(texts)))
    line = "=" * 80
    (resources / "Licenses.txt").write_text("\n\n".join(f"{line}\n{name}\n{line}\n\n{text.strip()}" for name, text in parts) + "\n")


def compiled(python: Path, *folders: Path) -> None:
    """Python's compiled files go in, too: the app must not write into itself, and starts quicker. The paths in them begin at the app."""
    for f in folders:
        run(python, "-E", "-s", "-B", "-m", "compileall", "-q", "-f", "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", OUT, "-p", "/", f)


def binaries(app: Path) -> list[Path]:
    return [f for f in sorted(app.rglob("*")) if f.is_file() and not f.is_symlink() and f.open("rb").read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")]


def fits(app: Path) -> None:
    """Every program and library in it has to run on a Mac that has nothing but macOS, and no newer one than OLDEST."""
    def wrong(f: Path) -> str:
        links = [x.split(" (")[0].strip() for x in run("otool", "-L", f).splitlines() if x.startswith("\t")]
        away = [x for x in links if not x.startswith(("@", "/usr/lib/", "/System/"))]
        needs = [tuple(map(int, x.split("."))) for x in re.findall(r"(?:minos|LC_VERSION_MIN_MACOSX\n +cmdsize \d+\n +version) ([\d.]+)", run("otool", "-l", f))]
        new = [x for x in needs if x > tuple(map(int, OLDEST.split(".")))]
        return f"{f.relative_to(app)}: " + "; ".join([f"needs {x}" for x in away] + [f"needs macOS {'.'.join(map(str, x))}" for x in new]) if away or new else ""
    with ThreadPoolExecutor(6) as pool:
        bad = [x for x in pool.map(wrong, binaries(app)) if x]
    if bad:
        raise SystemExit("These wouldn't run on every Mac:\n" + "\n".join(bad))


def leaks(app: Path) -> None:
    """Nothing made here may say whose Mac that was. (The packages' libraries come ready made, some with the folders of theirs.)"""
    words = [str(Path.home()).encode(), str(REPO).encode()]
    bad = [f.relative_to(app) for f in app.rglob("*") if f.is_file() and not f.is_symlink() and not ("site-packages" in f.parts and f.suffix in (".so", ".dylib"))
           and any(w in f.read_bytes() for w in words)]
    if bad:
        raise SystemExit("These files name a folder of this Mac: " + ", ".join(map(str, bad[:12])))


def signed(app: Path) -> bool:
    """Inside out. The app itself with the hardened runtime, so that no other program can put its code into it and use its
    permissions. That needs a word for the microphone; Python, which the app starts with a clean environment, goes without.
    Returns whether macOS takes it for the same app as every other version."""
    run("xattr", "-cr", app)
    inside = [f for f in binaries(app) if f.parent.name != "MacOS"]
    with certificate.signing() as key:
        key = ["--sign", SIGN] if SIGN else key or ["--sign", "-"]
        run("codesign", "--force", *key, *inside)
        run("codesign", "--force", *key, "--options", "runtime", "--entitlements", HERE / "entitlements.plist", "--identifier", ID, app)
    run("codesign", "--verify", "--deep", "--strict", app)
    return certificate.rule(ID) in run("codesign", "-d", "-r-", app)


def size(p: Path) -> str:
    return f"{sum(f.stat().st_size for f in ([p] if p.is_file() else p.rglob('*')) if f.is_file() and not f.is_symlink()) / 1e6:.0f} MB"


def main() -> None:
    version = (REPO / "VERSION").read_text().strip()
    changed = run("git", "-C", REPO, "status", "--porcelain", "--untracked-files=no").strip()
    commit = run("git", "-C", REPO, "rev-parse", "--short", "HEAD").strip() + ("+" if changed else "")
    say(f"Open Skydive {version} ({commit})" + (", with changes that aren't committed" if changed else ""))
    contents, resources = APP / "Contents", APP / "Contents/Resources"
    python = resources / "python/bin" / f"python{PYTHON}"
    for old in OUT.glob("*.dmg"):  # an image that lies there is always of the app that lies there
        old.unlink()
    quick = "--quick" in sys.argv[1:] and (contents / "Info.plist").exists()  # (written last: that build was whole)
    if quick:
        shutil.rmtree(resources / "agent")
    else:
        shutil.rmtree(APP, ignore_errors=True)
        (contents / "MacOS").mkdir(parents=True)
        say("Python, its packages and the speech model")
        site = runtime(resources / "python")
        packages(site)
        (resources / "whisper-base").mkdir()
        for name, part in PARTS["whisper-base"].items():
            shutil.copyfile(fetched(part), resources / "whisper-base" / name)
        licences(resources, site)
        compiled(python, resources / "python/lib")
    say("the agent")
    agent(resources / "agent")
    compiled(python, resources / "agent")
    say("the app")
    art = OUT / "art"
    run(sys.executable, HERE / "icon.py", art)
    shutil.copy2(art / "AppIcon.icns", resources)
    info = plistlib.loads((HERE / "Info.plist").read_bytes())
    info.update(CFBundleIdentifier=ID, CFBundleShortVersionString=version, CFBundleVersion=version, LSMinimumSystemVersion=OLDEST, OpenSkydiveCommit=commit)
    run("swiftc", "-swift-version", "5", "-O", "-target", f"arm64-apple-macos{OLDEST}", "-file-prefix-map", f"{REPO}=.", "-o", contents / "MacOS/Open Skydive",
        *sorted((HERE / "Sources").glob("*.swift")))
    run("strip", "-x", contents / "MacOS/Open Skydive")
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    fits(APP)
    known = signed(APP)
    leaks(APP)
    other = SIGN not in ("", "-")
    say("signed, and to macOS the same app as every version" if known else f"signed by {SIGN}: to macOS another app than the published versions" if other
        else "signed without the certificate: for trying out only")
    if quick:
        return
    say("the disk image")
    image = OUT / f"Open-Skydive-{version}{'' if known or other else '-try'}.dmg"
    import dmgbuild
    dmgbuild.build_dmg(str(image), f"Open Skydive {version}", settings={
        "format": "ULMO", "files": [str(APP)], "symlinks": {"Applications": "/Applications"}, "icon": str(art / "AppIcon.icns"),
        "background": str(art / "disk.png"), "window_rect": ((240, 200), (640, 428)), "icon_size": 112, "text_size": 13,
        "icon_locations": {APP.name: (170, 160), "Applications": (470, 160)}, "default_view": "icon-view", "show_status_bar": False,
        "show_tab_view": False, "show_toolbar": False, "show_pathbar": False, "show_sidebar": False})
    say(f"{APP.name}: {size(APP)}\n{image.name}: {size(image)}, SHA-256 {hashlib.sha256(image.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
