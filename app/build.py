"""Builds the Mac app and its disk image from this repository: uv run app/build.py

It needs an Apple-silicon Mac, Apple's Command Line Tools (xcode-select --install) and uv, and makes, in app/build/:
    Open Skydive.app               the app, with its own Python, packages and speech model
    Open-Skydive-<version>.dmg     the disk image

What goes in: Sources/ compiled; the agent as it is in git; the Python that uv has; the packages of requirements.txt, each
with its checksum; shims/; and Whisper base, by its checksum. The app is signed for this build only ("ad hoc"), as that needs
no Apple account: macOS then asks people to confirm the first opening.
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
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT = HERE / "build"
APP = OUT / "Open Skydive.app"
ID = "io.github.azizmuminov.open-skydive"
PYTHON = "3.13"
OLDEST = "14.0"  # macOS: the oldest that MLX runs on
AGENT = ("*.py", "recipes", "memory", "sounds", "VERSION", "LICENSE")  # of the repository, as git has them
NOT_NEEDED = ("test", "idlelib", "tkinter", "turtledemo", "turtle.py", "ensurepip", "pydoc_data", "venv", "lib2to3", "site-packages",
              "__pycache__", "config-3.13-darwin")


def run(*args, **k) -> str:
    done = subprocess.run([str(a) for a in args], capture_output=True, text=True, **k)
    if done.returncode:
        raise SystemExit(f"{' '.join(map(str, args))[:200]}\n{done.stdout[-3000:]}{done.stderr[-3000:]}")
    return done.stdout


def say(what: str) -> None:
    print(what, flush=True)


def runtime(to: Path) -> Path:
    """Python, as uv has it (python-build-standalone: it can be moved), without what the app never uses."""
    run("uv", "python", "install", PYTHON)
    base = Path(run("uv", "python", "find", "--managed-python", "--no-project", PYTHON).strip()).resolve().parent.parent
    lib = f"python{PYTHON}"
    shutil.copytree(base / "lib" / lib, to / "lib" / lib, symlinks=True, ignore=shutil.ignore_patterns(*NOT_NEEDED, "_tkinter*", "_test*", "_ctypes_test*"))
    shutil.copy2(base / "lib" / f"libpython{PYTHON}.dylib", to / "lib")
    (to / "bin").mkdir()
    shutil.copy2(base / "bin" / lib, to / "bin")
    run("install_name_tool", "-id", f"@rpath/libpython{PYTHON}.dylib", to / "lib" / f"libpython{PYTHON}.dylib")
    for f in to.rglob("_sysconfigdata*.py"):  # (both say where Python was on the Mac that built this)
        f.write_text(f.read_text().replace(str(base), "/python"))
    site = to / "lib" / lib / "site-packages"
    site.mkdir()
    return site


def packages(site: Path) -> None:
    run("uv", "pip", "install", "--quiet", "--target", site, "--no-deps", "--require-hashes", "--only-binary", ":all:", "--python-version", PYTHON,
        "--python-platform", "aarch64-apple-darwin", "-r", HERE / "requirements.txt", env={**os.environ, "MACOSX_DEPLOYMENT_TARGET": OLDEST})
    for d in ("bin", "mlx/include", "mlx/share", "numpy/tests", "numpy/f2py", "numpy/_core/include", "numpy/_core/lib", "numpy/random/lib"):
        shutil.rmtree(site / d, ignore_errors=True)
    for d in [*site.rglob("tests"), *site.rglob("__pycache__")]:
        shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(HERE / "shims", site, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))


def agent(to: Path) -> None:
    for name in run("git", "-C", REPO, "ls-files", "-z", "--", *AGENT).split("\0"):
        if name and not ("/" in name and name.endswith(".py")):  # (*.py: also those in folders, which are tests and tools)
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / name, to / name)


def model(to: Path) -> None:
    what = json.loads((HERE / "model.json").read_text())
    to.mkdir()
    cache = Path.home() / ".cache/huggingface/hub" / ("models--" + what["name"].replace("/", "--")) / "snapshots" / what["revision"]
    for name, want in what["files"].items():
        if (cache / name).exists():
            shutil.copyfile(cache / name, to / name)
        else:
            say(f"  downloading {name}")
            urllib.request.urlretrieve(f"https://huggingface.co/{what['name']}/resolve/{what['revision']}/{name}", to / name)
        have = hashlib.sha256((to / name).read_bytes()).hexdigest()
        if have != want:
            raise SystemExit(f"{name} of the speech model isn't the expected one: {have}")


def licences(resources: Path, site: Path) -> None:
    """Every licence that came with what is inside, in one file."""
    parts = [("Open Skydive", (REPO / "LICENSE").read_text()), ("Python", (site.parent / "LICENSE.txt").read_text()), ("Whisper (the speech model)", (HERE / "whisper-license.txt").read_text())]
    for info in sorted(site.glob("*.dist-info")):
        name = re.search(r"^Name: (.+)$", (info / "METADATA").read_text(), re.M)[1]
        texts = [f.read_text(errors="replace") for f in sorted(info.rglob("*")) if f.is_file() and re.match(r"(?i)(licen[cs]e|copying|notice|authors)", f.name)]
        if not texts:
            texts = ["\n".join(re.findall(r"^(?:License|License-Expression|Classifier: License.*|Home-page|Project-URL): ?.*$", (info / "METADATA").read_text(), re.M)) or "See the package."]
        parts.append((name, "\n\n".join(texts)))
    line = "=" * 80
    (resources / "Licenses.txt").write_text("\n\n".join(f"{line}\n{name}\n{line}\n\n{text.strip()}" for name, text in parts) + "\n")


def compiled(python: Path, *folders: Path) -> None:
    """Python's compiled files go in, too: the app must not write into itself, and starts quicker. The paths in them begin at the app."""
    for f in folders:
        run(python, "-E", "-s", "-B", "-m", "compileall", "-q", "-f", "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", OUT, "-p", "/", f)


def main() -> None:
    version = (REPO / "VERSION").read_text().strip()
    changed = run("git", "-C", REPO, "status", "--porcelain", "--untracked-files=no").strip()
    commit = run("git", "-C", REPO, "rev-parse", "--short", "HEAD").strip() + ("+" if changed else "")
    say(f"Open Skydive {version} ({commit})" + (", with changes that aren't committed" if changed else ""))
    shutil.rmtree(OUT, ignore_errors=True)
    contents, resources = APP / "Contents", APP / "Contents/Resources"
    (contents / "MacOS").mkdir(parents=True)
    say("Python and its packages")
    site = runtime(resources / "python")
    python = resources / "python/bin" / f"python{PYTHON}"
    packages(site)
    say("the agent and the speech model")
    agent(resources / "agent")
    model(resources / "whisper-base")
    licences(resources, site)
    compiled(python, resources / "python/lib", resources / "agent")
    say("the app")
    art = OUT / "art"
    run(sys.executable, HERE / "icon.py", art)
    shutil.copy2(art / "AppIcon.icns", resources)
    info = plistlib.loads((HERE / "Info.plist").read_bytes())
    info.update(CFBundleIdentifier=ID, CFBundleShortVersionString=version, CFBundleVersion=version, LSMinimumSystemVersion=OLDEST, OpenSkydiveCommit=commit)
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    run("swiftc", "-swift-version", "5", "-O", "-target", f"arm64-apple-macos{OLDEST}", "-file-prefix-map", f"{REPO}=.", "-o", contents / "MacOS/Open Skydive",
        *sorted((HERE / "Sources").glob("*.swift")))
    run("strip", "-x", contents / "MacOS/Open Skydive")
    say("signing")
    run("xattr", "-cr", APP)
    for f in resources.rglob("*"):
        if f.is_file() and not f.is_symlink() and f.open("rb").read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
            run("codesign", "--force", "--sign", "-", f)
    run("codesign", "--force", "--sign", "-", "--identifier", ID, APP)
    run("codesign", "--verify", "--deep", "--strict", APP)
    leaks(APP)
    say("the disk image")
    image = OUT / f"Open-Skydive-{version}.dmg"
    import dmgbuild
    dmgbuild.build_dmg(str(image), "Open Skydive", settings={
        "format": "ULMO", "files": [str(APP)], "symlinks": {"Applications": "/Applications"}, "icon": str(art / "AppIcon.icns"),
        "background": str(art / "disk.png"), "window_rect": ((240, 200), (640, 428)), "icon_size": 112, "text_size": 13,
        "icon_locations": {APP.name: (170, 190), "Applications": (470, 190)}, "default_view": "icon-view", "show_status_bar": False,
        "show_tab_view": False, "show_toolbar": False, "show_pathbar": False, "show_sidebar": False})
    size = lambda p: sum(f.stat().st_size for f in p.rglob("*") if f.is_file() and not f.is_symlink()) if p.is_dir() else p.stat().st_size  # noqa: E731
    say(f"{APP.name}: {size(APP) / 1e6:.0f} MB\n{image.name}: {size(image) / 1e6:.0f} MB, SHA-256 {hashlib.sha256(image.read_bytes()).hexdigest()}")


def leaks(app: Path) -> None:
    """Nothing in it may say whose Mac it was built on."""
    words = [str(Path.home()).encode(), str(REPO).encode()]
    bad = [f.relative_to(app) for f in app.rglob("*") if f.is_file() and not f.is_symlink() and any(w in f.read_bytes() for w in words)]
    if bad:
        raise SystemExit("These files name a folder of this Mac: " + ", ".join(map(str, bad[:12])))


if __name__ == "__main__":
    main()
