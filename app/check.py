"""Checks a built app without starting it: python3 app/check.py [--release] ["app/build/Open Skydive.app"]

As on a Mac that has nothing of ours, but a folder of Python packages that would do harm. Is the signature whole, does the agent
load only what is in the app, does the speech model hear, and is nothing written into the app? --release: it has to have the
signature of every version, too, so that people keep their permissions, a commit to put the tag on, and the README's links."""
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RELEASE = "--release" in sys.argv
APP = Path(next((x for x in sys.argv[1:] if x != "--release"), REPO / "app/build/Open Skydive.app")).resolve()
PYTHON = json.loads((REPO / "app/parts.json").read_text())["python"]["version"]
BAD: list = []

INSIDE = r"""
import json, os, sys, time, wave
app, agent, clip = sys.argv[1:4]
sys.path.insert(0, agent)
t = time.time()
import atomizer, book, clock, decide, drawn, eyes, goals, link, local_dm, local_ollama, mac_actions, notes, recipes, steplog, ways
import agent as main
import numpy as np
a = time.time() - t; t = time.time()
import voice, sounddevice, overlay
voice.set_vocabulary(["Safari", "Notes"]); voice.warm_up()
b = time.time() - t
with wave.open(clip) as w: x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
times = []
for _ in range(5):
    t = time.time(); heard = voice.transcribe(x); times.append(time.time() - t)
out = [m.__file__ for m in sys.modules.values() if getattr(m, "__file__", None) and not os.path.realpath(m.__file__).startswith(app)]
print(json.dumps({"version": main.version(), "heard": heard, "agent_s": round(a, 2), "voice_s": round(b, 2), "hears_in_s": round(sorted(times)[2], 3),
    "outside": out[:5], "prefix": sys.prefix, "recipes": len(book.Book().files), "certificates": len(__import__("ssl").create_default_context().get_ca_certs()),
    "sound": sounddevice._libname, "python": sys.version.split()[0], "swoosh": os.path.isfile(mac_actions.SWOOSH),
    "keys": {c: k for c, k in mac_actions.KEYCODES.items() if len(c) == 1}}))
"""
# What macOS keeps with a permission that somebody gave to version 0.0.0. For an app that doesn't fulfil it, they have to give it again
EVERY = 'identifier "io.github.azizmuminov.open-skydive" and certificate leaf = H"06946bd8c80b571e4fbcac869f57d1ceccfec8ed"'
# one line out of each text that has to come with what is inside
LICENCES = ("Aziz Muminov", "OpenAI", "PYTHON SOFTWARE FOUNDATION LICENSE", "Mersenne Twister", "Apache License", "Anthony Green", "Expat maintainers", "Stefan Krah",
            "Julian R Seward", "Theodore Ts'o", "Ross Bencina", "Ronald Oussoren", "Apple Inc.", "Matthias Geier", "NumPy Developers", "liblzma", "Wenzel Jakob", "Niels Lohmann", "Max-Planck", "Andrew Gallant", "PyO3")


def same(name: str, ok: bool, more: object = "") -> None:
    print(f"  {'ok  ' if ok else 'BAD '} {name}" + (f": {more}" if more != "" else ""))
    if not ok:
        BAD.append(name)


def files() -> dict:
    return {str(f): (f.stat().st_size, f.stat().st_mtime_ns) for f in APP.rglob("*") if f.is_file()}


def codesign(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["codesign", *args, str(APP)], capture_output=True, text=True)


def main() -> int:
    r, before = APP / "Contents/Resources", files()
    whole = codesign("--verify", "--deep", "--strict").stderr.strip()
    same("the signature is whole", not whole, whole)
    allowed = plistlib.loads(codesign("-d", "--entitlements", "-", "--xml").stdout.encode() or b"<plist><dict/></plist>")
    same("no other program can put its code into it, and it may use the microphone", "runtime" in codesign("-dv").stderr and allowed == {"com.apple.security.device.audio-input": True}, allowed)
    info = plistlib.loads((APP / "Contents/Info.plist").read_bytes())
    same("macOS is told what the microphone is for", len(info.get("NSMicrophoneUsageDescription", "")) > 20, info["CFBundleIdentifier"])
    known = codesign("--verify", f"-R={EVERY}").returncode == 0
    same("to macOS it is the same app as every version" if known or RELEASE else "it is signed without the certificate, for trying out only", known or not RELEASE)
    if RELEASE:
        version, commit = info["CFBundleShortVersionString"], info["OpenSkydiveCommit"]
        same("it is made from what is committed, and the tag goes there", not commit.endswith("+"), commit)
        links = set(re.findall(r"releases/download/([^)\"]+)", (REPO / "README.md").read_text()))
        same("the README links to this version", links == {f"v{version}/Open-Skydive-{version}.dmg"}, links)
    with tempfile.TemporaryDirectory() as home:
        env = {"HOME": home, "TMPDIR": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
               "DYLD_FALLBACK_LIBRARY_PATH": f"{r}/python/lib/python3.13/site-packages/_sounddevice_data/portaudio-binaries:/usr/lib",
               "WHISPER_MODEL": str(r / "whisper-base"), "HF_HUB_OFFLINE": "1", "SKYDIVE_RECIPES": home + "/r", "SKYDIVE_MEMORY": home + "/m", "AGENT_LOG": "0"}  # (Agent.swift)
        theirs = Path(home, ".local/lib/python3.13/site-packages")
        theirs.mkdir(parents=True)
        (theirs / "planted.pth").write_text(f"import os; os.close(os.open({home + '/planted'!r}, os.O_CREAT))\n")
        (theirs / "objc.py").write_text("raise ImportError('another one')\n")
        Path(home, "lib").mkdir()
        Path(home, "lib/libportaudio.dylib").write_text("no library")
        python = str(r / "python/bin/python3.13")
        flags = ["-E", "-s", "-B", "-X", "utf8", "-W", "ignore"]
        p = subprocess.run([python, *flags, "-c", INSIDE, str(APP), str(r / "agent"), str(REPO / "docs/demo/voice/notes.wav")], capture_output=True, text=True, env=env, cwd=home)
        try:
            d = json.loads(p.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            same("the agent and the speech model load", False, p.stderr[-1500:])
            d = {}
        if d:
            same("the agent loads", d["version"] == (REPO / "VERSION").read_text().strip(), f"version {d['version']}, in {d['agent_s']} s, and the speech model in {d['voice_s']} s")
            same("only what is in the app is loaded", not d["outside"] and d["prefix"].startswith(str(APP)) and str(APP) in d["sound"], d["outside"] or "")
            same("its Python is the one that is asked for", d["python"] == PYTHON, d["python"])
            same("it hears", "mission dates" in d["heard"].lower(), f"«{d['heard']}», in {d['hears_in_s']} s")
            us, fr, ru = (json.loads(subprocess.run([APP / "Contents/MacOS/Open Skydive", "--keys", "com.apple.keylayout." + x], capture_output=True, text=True).stdout)
                          for x in ("US", "French", "Russian"))
            same("it knows where the keys are on other keyboards", d["keys"].items() <= us.items() and all(ru.get(c) == k for c, k in d["keys"].items() if c.isalpha())
                 and (fr["a"], fr["q"], fr["w"]) == (us["q"], us["a"], us["z"]), {c: k for c, k in fr.items() if c.isalpha() and k != us[c]})
            same("recipes, certificates and its sound are there", d["recipes"] > 10 and d["certificates"] > 50 and d["swoosh"], f"{d['recipes']} recipes, {d['certificates']} certificates")
        v = subprocess.run([python, *flags, str(r / "agent/agent.py"), "--version"], capture_output=True, text=True, env=env, cwd=home).stdout.strip()
        same("agent.py runs", v.startswith("Open Skydive"), v)
        p = subprocess.run([python, str(r / "agent/overlay.py"), "--png", home + "/pointer.png"], capture_output=True, text=True, env=env, cwd=home)  # (as mac_actions.py does)
        same("the pointer is drawn", os.path.exists(home + "/pointer.png"), p.stderr[-300:])
        same("and none of the person's own packages ran", not os.path.exists(home + "/planted"))
    now = files()
    same("nothing was written into the app", now == before, [k for k in now if now[k] != before.get(k)][:3] if now != before else "")
    same("and the signature is still whole", not codesign("--verify", "--deep", "--strict").stderr.strip())
    text = (r / "Licenses.txt").read_text()
    missing = [n for n in LICENCES if n not in text]
    same("the licence of all that is inside is in it", not missing, missing or f"{len(text) // 1000} kB")
    if BAD:
        print(f"{len(BAD)} wrong: " + "; ".join(BAD))
        return 1
    print("The app has all it needs inside, and leaves itself as it is.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
