# The Mac app

Open Skydive as an app in the menu bar, with everything inside: Python, its packages and the speech model. It needs
macOS 14 or later on Apple silicon.

## The first opening

The app isn't registered with Apple, so macOS stops the first opening of each version:

1. Open it from Applications, not from the disk image. macOS says that it was not opened, as Apple couldn't check it for
   malware. Click **Done**, not the blue "Move to Trash".
2. In System Settings > Privacy & Security, all the way down, click **Open Anyway**. macOS warns once more: click **Open Anyway**
   again and confirm with your password. You need an administrator's account for that. The button is there for about an hour
   after you tried to open the app; if it is missing, open the app again. On macOS 14, Control-click the app and choose Open
   instead.

Then its window asks for an [OpenRouter](https://openrouter.ai) key and three permissions:

| Permission | What for | Its name in System Settings |
|---|---|---|
| Microphone | To hear you. Without it you can type | Microphone |
| Accessibility | To read what is on the screen, and to click and type | Accessibility; "Device Control and Data Access" on macOS 27.0 to 27.2; "System & App Protection Override" from 27.3 |
| Screen Recording | To see what has no name | Screen Recording, or Screen & System Audio Recording |

At the first start macOS asks once more whether the app may "bypass the system private window picker" and see the screen. Click
Allow ("Allow For One Month" on macOS 15). It asks that again when the app hasn't looked at the screen for about a month.

**On macOS 27.3 and later** clicking and typing needs a few steps more. In System & App Protection Override press +, choose Open
Skydive, then **Override System Protections**, not the blue "Choose Apps": with that its clicks and keys don't get through. macOS
shows a red warning with five points, the same for every app that uses others. Click OK at each, then **Allow System & App
Protection Override**, and confirm with your password.

**Nothing in the menu bar?** Open the app again: its window comes back. If there is no window either after a minute, restart
the Mac and open it once more.

**A permission is on, but the app says it isn't?** Press "Allow…" in its window: that takes the old entry out and asks again.

**A new version** goes over the old one in Applications: quit Open Skydive first. The permissions, the key and what it learned
stay. Only macOS stops the first opening again, as above.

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
| `build.py.lock` | The tools that the build itself needs, with checksums |
| `shims/` | Small stand-ins for three big packages that Whisper's code imports and Open Skydive never uses |
| `licenses/` | The licence texts that the packages and Python don't bring along |
| `icon.py` | Draws the icon and the picture behind the disk image |
| `certificate.pem`, `certificate.py` | The certificate of all versions, without its key, and how it was made |
| `Info.plist`, `entitlements.plist` | What macOS is told about the app |

After changing the window, look at it without starting anything:
`"app/build/Open Skydive.app/Contents/MacOS/Open Skydive" --pictures <folder>` draws it in its states.

**Signing.** macOS ties the permissions to the app's signature. All versions are signed with the same certificate
([certificate.pem](certificate.pem)), so an update keeps them. `build.py` does that by itself on the Mac that has its key; look
with `python3 app/certificate.py`. The key is in a keychain of its own, whose password is in the login keychain: keep a backup of
both, because with another certificate everybody has to allow everything once more. Without the key a build is for trying out, and
its disk image is called `…-try.dmg`: macOS takes each one for another app. For a fork, choose another name and identifier, make a
certificate of your own ([certificate.py](certificate.py)) and put both into `EVERY` in [check.py](check.py). Only a certificate from
Apple (`SKYDIVE_SIGN`), with its check of each version, would also spare people the detour at the first opening.

**A new version.** Change [VERSION](../VERSION) and the two links in the [README](../README.md), commit, and build. Then
`python3 app/check.py --release` has to pass: it also looks at the certificate, the commit and the links. The tag is `v` and the
version, and the disk image goes into the release on GitHub.

## How it works

The app starts the agent (`agent.py --app`) as its helper, so macOS counts what the agent does as done by Open Skydive, and
the permissions are given to the app. They talk in lines of JSON, described in [link.py](../link.py). When the app
quits or crashes, the agent ends, too. While you type to it or have its menu open, it keeps its hands still. When you lock the
screen or another user takes over the Mac, it stops and the microphone goes off.
