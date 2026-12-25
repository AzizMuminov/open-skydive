# The Mac app

Open Skydive as an app in the menu bar, with everything inside: Python, its packages and the speech model. It needs
macOS 14 or later on Apple silicon.

## Build it

```bash
uv run app/build.py            # makes app/build/Open Skydive.app and the disk image, in about a minute
python3 app/check.py           # checks the app as on a Mac that has nothing of ours
```

You need [uv](https://docs.astral.sh/uv/) and Apple's Command Line Tools (`xcode-select --install`), not Xcode. The version
is the one in [VERSION](../VERSION). Only what git knows goes in, so add new files first.

| Part | What it is |
|---|---|
| `Sources/` | The app, in Swift: the menu bar, the setup window, the text field, the permissions and the key |
| `requirements.in`, `requirements.txt` | The Python packages that go in, and the same with versions and checksums |
| `shims/` | Small stand-ins for three big packages that Whisper's code imports and Open Skydive never uses |
| `model.json` | Which speech model, with checksums |
| `icon.py` | Draws the icon and the picture behind the disk image |
| `Info.plist` | What macOS is told about the app |

After changing the window, look at it without starting anything:
`"app/build/Open Skydive.app/Contents/MacOS/Open Skydive" --pictures <folder>` draws it in its states.

## How it works

The app starts the agent (`agent.py --app`) as its helper, so macOS counts what the agent does as done by Open Skydive, and
the permissions are given to the app. They talk in lines of JSON, described in [link.py](../link.py). When the app
quits or crashes, the agent ends, too.

| What | Where |
|---|---|
| Your OpenRouter key | in the Keychain, as `openrouter-api-key`: the same place as when you run it from the source |
| What it learned | `~/Library/Application Support/Open Skydive/my_recipes` and `my_memory` |
| The log | nowhere, until you choose "Keep a Log with Screenshots". Then `~/Library/Application Support/Open Skydive/logs` |

To remove it, delete the app, that folder and the key.
