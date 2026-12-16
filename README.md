# Open Skydive

Control your Mac by voice (prototype). Speak, and TypeSafe's **Jev** decision model decides
what to do on your Mac. The actions run in front of you with the real mouse and keyboard.
There is no chat model: every decision is a typed Jev answer.

- `voice.py`: speech-to-text on this Mac (Whisper base, MLX). When you pause for half a
  second, it sends everything said so far.
- `decide.py`: Jev client (OpenRouter's `/api/v1/decisions`, model `typesafe/jev-1.14`).
- `agent.py`: the fan-out. At each pause, ONE Jev request asks everything in parallel: is
  there a command, and is it finished? where does a second command start? which action?
  which app / shortcut / menu command / words to type / website? which thing on screen, or
  where (a box)? is it risky? will this one action finish the command? It acts as soon as
  Jev says you've finished. Multi-step commands continue (new screenshot, new fan-out with
  the steps done) until Jev says it's done. Recent commands go into each request as
  history, so "more" or "and type hello" work.
- `mac_actions.py`: the actions: open app/URL, click, double/right-click, drag to select,
  type, key shortcuts, menu commands, media keys, scroll, screenshot, on-screen text
  (Vision) and Accessibility. No AI.
- `PLAN.md`: how it works in detail, the thresholds, and test results.

Small targets get a second, zoomed-in Jev box for precision. Things that are hard to undo
(send, delete, buy, submit) wait until you say "yes".

Every command is logged with its screenshots and Jev's answers in `logs/`.

## Setup

macOS on Apple silicon (Whisper runs on MLX), with [uv](https://docs.astral.sh/uv/) installed
(`brew install uv`). Tested with Python 3.13.

```bash
git clone https://github.com/AzizMuminov/open-skydive.git && cd open-skydive
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -r requirements.txt
security add-generic-password -a "$USER" -s openrouter-api-key -w   # asks for your OpenRouter key
```

The key is read from the Keychain (or the `OPENROUTER_API_KEY` environment variable), never
from a file in this folder.

To run it as `mac-agent` from any folder, add a launcher (run this inside the folder):

```bash
mkdir -p ~/.local/bin && printf '#!/bin/zsh\ncd "%s" && exec .venv/bin/python agent.py "$@"\n' "$PWD" > ~/.local/bin/mac-agent && chmod +x ~/.local/bin/mac-agent
```

If the shell then says `command not found: mac-agent`, add that folder to your PATH and open a
new terminal window:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
```

Permissions for the app you run it from (Terminal, or Claude for its terminal panel), in
System Settings > Privacy & Security: **Screen Recording**, **Accessibility**, **Microphone**.
Quit and reopen that app after turning them on.

## Run

```bash
mac-agent --voice                    # from any folder (launcher in ~/.local/bin)
.venv/bin/python agent.py --voice    # speak
.venv/bin/python agent.py            # type commands
.venv/bin/python agent.py "open notes"
```

The first `--voice` run downloads the Whisper speech model (about 145 MB).

**Keyboard layout:** shortcuts are sent as key positions on a U.S. keyboard. Use the ABC or
U.S. layout while the agent runs. On other layouts a shortcut can land on a different key: on
French AZERTY, ⌘A arrives as ⌘Q and quits the app.

Settings (environment variables): `JEV_MODEL` (default `typesafe/jev-1.14`;
`~typesafe/jev-latest` follows new versions), `WHISPER_MODEL` (default
`mlx-community/whisper-base-mlx`; `mlx-community/whisper-small-mlx` is more accurate but about
3x slower), `WHISPER_LANGUAGE` (default `en`; another language code such as `de` transcribes
that language), `PAUSE_S` (default 0.5: how long a pause before Jev is asked), `AGENT_LOG=0`
(save nothing to `logs/`), `JEV_URL` (default: OpenRouter's decisions endpoint). Thresholds
are at the top of `agent.py`.

## Offline tests

The tests run the real agent and the real Jev on rendered Mac screens; clicks and keys are
checked instead of done. They need the API key but no permissions.

```bash
.venv/bin/python tests/render.py             # once, and after changing tests/screens.py
.venv/bin/python tests/run.py -j 8           # all 202 cases
.venv/bin/python tests/run.py web calc -j 8  # some groups or cases
.venv/bin/python tests/run.py --held-out -j 8
.venv/bin/python tests/run.py --check        # only check the scenarios
```

Screenshots and decisions for each case go to `tests/out/` (the last 3 runs are kept). The
screens render at your display's scale: 2880×1800 on a Retina display, which is what the
results in `PLAN.md` used.

Each decision sends a 1024 px screenshot to OpenRouter and TypeSafe (about $0.0004 each).
Close anything private before giving a command. Jev's image and box features are marked
experimental by TypeSafe.
