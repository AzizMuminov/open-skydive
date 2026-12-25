"""Checks a built app without starting it: python app/check.py ["app/build/Open Skydive.app"]

As on a Mac that has nothing of ours: an empty home folder, no settings, no other Python. Is the signature whole, does the
agent load only what is in the app, does the speech model hear, and is nothing written into the app?"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
APP = Path(sys.argv[1] if len(sys.argv) > 1 else REPO / "app/build/Open Skydive.app").resolve()
BAD: list = []

INSIDE = r"""
import json, os, sys, time, wave
app, agent, clip = sys.argv[1:4]
sys.path.insert(0, agent)
t = time.time()
import atomizer, book, clock, decide, eyes, goals, link, local_dm, local_ollama, mac_actions, notes, recipes, steplog, ways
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
    "devices": len(sounddevice.query_devices()) > 0, "swoosh": os.path.isfile(mac_actions.SWOOSH)}))
"""


def same(name: str, ok: bool, more: object = "") -> None:
    print(f"  {'ok  ' if ok else 'BAD '} {name}" + (f": {more}" if more != "" else ""))
    if not ok:
        BAD.append(name)


def files() -> dict:
    return {str(f): (f.stat().st_size, f.stat().st_mtime_ns) for f in APP.rglob("*") if f.is_file()}


def signed() -> str:
    return subprocess.run(["codesign", "--verify", "--deep", "--strict", str(APP)], capture_output=True, text=True).stderr.strip()


def main() -> int:
    r, before = APP / "Contents/Resources", files()
    same("the signature is whole", not signed(), signed())
    with tempfile.TemporaryDirectory() as home:
        env = {"HOME": home, "TMPDIR": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "WHISPER_MODEL": str(r / "whisper-base"),
               "HF_HUB_OFFLINE": "1", "SKYDIVE_RECIPES": home + "/r", "SKYDIVE_MEMORY": home + "/m", "AGENT_LOG": "0"}
        python = [str(r / "python/bin/python3.13"), "-E", "-s", "-B", "-X", "utf8", "-W", "ignore"]
        p = subprocess.run([*python, "-c", INSIDE, str(APP), str(r / "agent"), str(REPO / "docs/demo/voice/notes.wav")], capture_output=True, text=True, env=env, cwd=home)
        try:
            d = json.loads(p.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            same("the agent and the speech model load", False, p.stderr[-1500:])
            d = {}
        if d:
            same("the agent loads", d["version"] == (REPO / "VERSION").read_text().strip(), f"version {d['version']}, in {d['agent_s']} s, and the speech model in {d['voice_s']} s")
            same("only what is in the app is loaded", not d["outside"] and d["prefix"].startswith(str(APP)), d["outside"] or "")
            same("it hears", "mission dates" in d["heard"].lower(), f"«{d['heard']}», in {d['hears_in_s']} s")
            same("recipes, certificates and its sound are there", d["recipes"] > 10 and d["certificates"] > 50 and d["swoosh"], f"{d['recipes']} recipes, {d['certificates']} certificates")
        v = subprocess.run([*python, str(r / "agent/agent.py"), "--version"], capture_output=True, text=True, env=env, cwd=home).stdout.strip()
        same("agent.py runs", v.startswith("Open Skydive"), v)
        p = subprocess.run([*python, str(r / "agent/overlay.py"), "--png", home + "/pointer.png"], capture_output=True, text=True, env=env, cwd=home)
        same("the pointer is drawn", os.path.exists(home + "/pointer.png"), p.stderr[-300:])
    now = files()
    same("nothing was written into the app", now == before, [k for k in now if now[k] != before.get(k)][:3] if now != before else "")
    same("and the signature is still whole", not signed())
    text = (r / "Licenses.txt").read_text()
    same("every package's licence is in it", all(n in text for n in ("Python", "numpy", "mlx", "pyobjc-core", "sounddevice", "tiktoken", "Whisper")), f"{len(text) // 1000} kB")
    if BAD:
        print(f"{len(BAD)} wrong: " + "; ".join(BAD))
        return 1
    print("The app has all it needs inside, and leaves itself as it is.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
