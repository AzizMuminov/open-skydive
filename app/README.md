# The Mac app

Open Skydive as an app in the menu bar, with everything inside: Python, its packages and the speech model. It needs
macOS 14 or later on Apple silicon.

## The first opening

The app isn't registered with Apple, so macOS stops it once:

1. Open it from Applications, not from the disk image. macOS says that it was not opened. Click **Done**.
2. In System Settings > Privacy & Security, all the way down, click **Open Anyway**, and confirm with your password. You need
   an administrator's account for that. On macOS 14, Control-click the app and choose Open instead.

Then its window asks for an [OpenRouter](https://openrouter.ai) key and three permissions:

| Permission | What for | Its name in System Settings |
|---|---|---|
| Microphone | To hear you. Without it you can type | Microphone |
| Accessibility | To read what is on the screen, and to click and type | Accessibility; "Device Control and Data Access" on macOS 27.0 to 27.2; "System & App Protection Override" from 27.3, where you press + and choose "Override System Protections" |
| Screen Recording | To see what has no name | Screen Recording, or Screen & System Audio Recording |

At the first start macOS asks once more whether the app may see the screen. Click Allow.

**Nothing in the menu bar?** Open the app again: its window comes back. If there is no window either after a minute, restart
the Mac and open it once more.

**A permission is on, but the app says it isn't?** Press "Allow…" in its window: that takes the old entry out and asks again.

**What it costs.** OpenRouter bills the models: about 1 to 5 cents a goal, and US$0.003 a command. While it listens, talk near
the microphone costs, too, as each pause is looked at: up to about 50 cents an hour. Silence costs nothing.

## What is where

| What | Where |
|---|---|
| Your OpenRouter key | in the Keychain, as `openrouter-api-key`: the same place as when you run it from the source |
| What it learned | `~/Library/Application Support/Open Skydive/my_recipes` and `my_memory` |
| The log | nowhere, until you choose "Keep a Log with Screenshots". Then `~/Library/Application Support/Open Skydive/logs`, for the last 20 starts |

To remove it, delete the app, that folder and the key.

## Build it

```bash
uv run app/build.py            # makes app/build/Open Skydive.app and the disk image, in about a minute
python3 app/check.py           # checks the app as on a Mac that has nothing of ours
```

You need [uv](https://docs.astral.sh/uv/) and Apple's Command Line Tools (`xcode-select --install`), not Xcode. The version
is the one in [VERSION](../VERSION). Only what git knows goes in, so add new files first. While you work on the app,
`uv run app/build.py --quick` takes seconds: it keeps Python, the packages and the speech model of the last build.

| Part | What it is |
|---|---|
| `Sources/` | The app, in Swift: the menu bar, the setup window, the text field, the permissions and the key |
| `parts.json` | Which Python and which speech model go in, with checksums |
| `requirements.in`, `requirements.txt` | The Python packages, and the same with versions and checksums |
| `shims/` | Small stand-ins for three big packages that Whisper's code imports and Open Skydive never uses |
| `licenses/` | The licence texts that the packages and Python don't bring along |
| `icon.py` | Draws the icon and the picture behind the disk image |
| `Info.plist`, `entitlements.plist` | What macOS is told about the app |

After changing the window, look at it without starting anything:
`"app/build/Open Skydive.app/Contents/MacOS/Open Skydive" --pictures <folder>` draws it in its states.

**Signing.** macOS ties the permissions to the app's signature. Without a certificate every build is another app to it, so
after an update people have to allow everything again. With `SKYDIVE_SIGN="<the name of a certificate>"` all builds have the
same signature. A certificate you make yourself is enough for that, if you keep it for all versions. Only one from Apple also
spares people the first opening's detour.

## How it works

The app starts the agent (`agent.py --app`) as its helper, so macOS counts what the agent does as done by Open Skydive, and
the permissions are given to the app. They talk in lines of JSON, described in [link.py](../link.py). When the app
quits or crashes, the agent ends, too. While you type to it or have its menu open, it keeps its hands still. When you lock the
screen or another user takes over the Mac, it stops and the microphone goes off.
