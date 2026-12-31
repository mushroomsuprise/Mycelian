<p align="center">
  <img src="assets/default_assets/images/Mycelian.png" alt="Mycelian" width="160">
</p>

<h1 align="center">Mycelian</h1>

<p align="center">
  <strong>Your free, all-in-one streaming control room: alerts, overlays, chatbot and automation in one desktop app.</strong>
</p>

<p align="center">
  <a href="https://github.com/mushroomsuprise/Mycelian/releases/latest"><img src="https://img.shields.io/github/v/release/mushroomsuprise/Mycelian?label=download&color=7c3aed" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-informational" alt="Windows, macOS and Linux">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.14%2B-blue" alt="Python 3.14 or newer"></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#first-setup">First setup</a> ·
  <a href="#features">Features</a> ·
  <a href="#overlay-samples">Overlay samples</a> ·
  <a href="#integrations">Integrations</a> ·
  <a href="#building-from-source">Build it yourself</a>
</p>

![The Activity Feed with raids, subs, bits and tips from several platforms](docs/images/activity-feed.webp)

Mycelian is made for Twitch streamers, with YouTube and Kick support. You set everything up in a desktop app, add browser sources to OBS, and both stay in sync while you stream. It runs on your own computer: there is no Mycelian account and no subscription.

**How it fits together:** desktop app ↔ overlay server on your computer (`http://localhost:5000`) ↔ OBS browser sources

---

## Features

### Alerts and Activity Feed

![The Alerts tab with an alert for 1000 bits](docs/images/alerts.webp)

- Alerts for follows, subs, gift subs, bits, raids, tips, channel points, watch streaks and hype trains, each with its own image, sound, volume and text-to-speech
- Exact amounts or ranges, random images and sounds, and rules per alert type, including a switch to turn a whole type off
- One feed for everything that happened: see what plays next, pause, mute, skip or replay, or group events by person. The same feed runs as an OBS dock
- **Event simulator:** plays pretend raids, gift bombs, hype trains and chat on your real overlays, so you can check them before you go live. Nothing is counted

### Spore Studio: design your own overlays

![Spore Studio with a starting screen open](docs/images/spore-studio.webp)

- Drag blocks onto a canvas: text, counters, goals, timers, polls, charts, now playing, chat and many more
- Rules make a block react to follows, bits, chat, Stream Deck keys and other events, without writing code. Custom HTML, CSS and JavaScript are there if you want them
- **Newer blocks:** emote combo, chat avatars that walk across your stream (`!jump`, `!dance`), clip player, stream schedule, stream bingo and LiveSplit splits
- **Scenes** put several overlays on one browser source, and can make room for each other when something pops up
- **"How do I...?" guides:** type what you want, such as "how can I make a sub goal?", and Spore Studio builds it with you, from an empty canvas to OBS. Each step waits until it is done, or does it for you

<p align="center">
  <img src="docs/images/spore-studio-guide.webp" alt="A guide in Spore Studio at step 3 of 12, filling in a rule that counts subs" width="75%">
</p>

### Template gallery

Browse ready-made overlay packs and install them in one click, from Spore Studio or Source Settings. You can share your own too: every pack is checked before it is listed in the [Mycelian template gallery](https://github.com/mushroomsuprise/mycelian-gallery).

<p align="center">
  <img src="docs/images/template-gallery.webp" alt="The template gallery with five packs" width="70%">
</p>

### Connectors: when this happens, do that

![The Connectors tab with eight example automations](docs/images/connectors.webp)

- Over 100 triggers and 60 actions: Twitch, YouTube, Kick, OBS, Discord, Spotify, games, lights, hotkeys, timers, webhooks and more
- Conditions, if/else, random picks, waits, variables and counters
- **Chat speeds up** and **Chat combo** triggers notice when chat goes wild, great for automatic clips

### Chatbot

- Custom commands with aliases, cooldowns, permissions and variables; automatic messages, greetings and quotes
- Giveaways, polls, predictions, Q&A, a viewer queue and song requests
- Mini-games: trivia, marble race, Plinko, bits race and tug of war
- Chat filters for links, caps and spam on Twitch, and an ad manager that warns chat before an ad
- **Stream bingo:** one board on stream that all of chat plays together, on Twitch, YouTube and Kick

### Tools for before, during and after your stream

<table>
  <tr>
    <td width="50%" valign="top"><img src="docs/images/go-live.webp" alt="The Go Live checklist finds a muted microphone"></td>
    <td width="50%" valign="top" rowspan="2"><img src="docs/images/stream-bingo.webp" alt="A round of stream bingo with three squares ticked"></td>
  </tr>
  <tr>
    <td valign="top"><img src="docs/images/stream-report.webp" alt="A stream report with viewers, chat messages, follows and bits"></td>
  </tr>
</table>

- **Go Live checklist:** checks your services, title, overlays, microphone and recording space, with buttons that fix problems
- **Stream profiles and title presets:** switch connectors, commands and alerts together, by hand or when your Twitch category changes
- **Soundboard:** your own sounds, played through the alerts overlay from the app, a hotkey, your phone or a connector
- **Phone remote:** control your stream from a phone or tablet on your network
- **Stream report:** opens when your stream ends, with your numbers next to the last stream, top viewers, new regulars, clips and markers
- **Raid finder:** live channels you follow, best matches first, with a Raid button
- **Instant replay** and **statistics** with charts and leaderboards for any date range

### Games

![The Games Tracker with PlayStation, Steam and RetroAchievements games](docs/images/games-tracker.webp)

- **Games Tracker:** trophies and achievements from PlayStation, Steam and RetroAchievements in one library, with goals, a backlog and alerts for new unlocks
- **LiveSplit:** your live timer, splits and golds on stream, and connectors that react to them
- **Archipelago:** items, hints and goals from your multiworld room
- **Game hooks:** live data from Final Fantasy VII (2013 and 2026 versions on Windows, Lifestream on Windows and Linux) and Factorio (Windows, macOS and Linux)

### The app itself

- 21 themes, plus your own colors
- Search everything with Ctrl+K (Cmd+K on macOS)
- Backup and restore in one file, with optional weekly backups. Sign-ins are only included if you protect them with a password
- Updates install from inside the app; most are a few MB
- Data stays in a file on your computer, or in your own Firebase or MongoDB if you prefer

---

## Overlay samples

These come from the template gallery and Spore Studio. Colors, fonts and texts are yours to change.

| Neon Arcade | Mushroom Forest |
| --- | --- |
| ![Neon Arcade starting screen](docs/images/sample-neon-arcade.webp) | ![Mushroom Forest starting screen](docs/images/sample-mushroom-forest.webp) |
| **Print Shop** | **Subathon** |
| ![Print Shop starting screen](docs/images/sample-print-shop.webp) | ![Subathon scene with a timer, sub goal, top gifters and a wheel that adds time](docs/images/sample-subathon.webp) |

**Speedrun layout,** with LiveSplit and heart rate:

![Speedrun layout with splits, timer, personal best and heart rate](docs/images/sample-speedrun.webp)

**Chat avatars** with the profile pictures of people who chat:

![Five chat avatars walking along the bottom of the stream](docs/images/sample-chat-avatars.webp)

Also included: chat, BitBoss, counters, roulette, polls, giveaways, hype cup, sub and bits bars, trophies, now playing, and starting, break and ending screens.

---

## Integrations

| Service | What you get |
| --- | --- |
| **Twitch** | Events, chat, channel points, polls, predictions, clips, ads, raids and moderation |
| **YouTube** | Live chat, memberships, Super Chats and new videos |
| **Kick** | Chat, chatbot commands, subs, gifted subs and hosts |
| **OBS Studio** | Scenes, sources, recording and replays; adds overlays for you and reloads them by itself |
| **Streamlabs, StreamElements** | Tips as alerts |
| **Discord** | Go-live posts and messages through your own bot |
| **Spotify** | Now playing, song requests, and quieter music during alerts (the last two need Premium) |
| **Any other music player** | Now playing. Windows and Linux: nearly every player and browser. macOS: the Music and Spotify apps |
| **PlayStation, Steam, RetroAchievements** | Trophies, achievements and the game you're playing |
| **VTube Studio** | Hotkeys, expressions and items on your model |
| **Smart lights** | Philips Hue, Govee and WLED, over your own network |
| **Heart rate** | Pulsoid and HypeRate |
| **Stream Deck** | Its own plugin for alerts, connectors, game goals and overlays (Windows and macOS) |

Sign-ins and keys are stored encrypted on your computer.

---

## Install

Download the installer for your system from the **[latest release](https://github.com/mushroomsuprise/Mycelian/releases/latest)**:

| System | File |
| --- | --- |
| Windows | `.exe` |
| macOS (Apple silicon) | `.pkg` |
| Linux (64-bit Intel/AMD) | `.deb`, `.rpm`, `.pkg.tar.zst` or `.tar.gz`: see [Linux installers](#linux-installers) |

If a release doesn't have a file for your system, [run Mycelian from source](#run-from-source).

### First setup

The setup wizard walks you through this the first time. In short:

1. Open **Settings** and connect your Twitch account.
2. Set up your alerts on the **Alerts** tab.
3. Copy browser source addresses from **Source Settings** into OBS, or connect OBS and let Mycelian add them.
4. Send a test alert and watch the **Activity Feed**.

**Popular browser sources:**

| Address | What it shows |
| --- | --- |
| `http://localhost:5000/alerts` | Alerts |
| `http://localhost:5000/chat` | Live chat |
| `http://localhost:5000/bitboss` | A boss battle that chat fights with bits |
| `http://localhost:5000/counter` | Counters |
| `http://localhost:5000/roulette` | Roulette wheel |

**OBS docks** (add these under Docks → Custom Browser Docks, not as sources):

| Address | What it shows |
| --- | --- |
| `http://localhost:5000/activity_feed` | The Activity Feed |
| `http://localhost:5000/source_controls` | Live controls for your overlays |

You can open OBS before Mycelian: browser sources that came up blank load by themselves once Mycelian runs. This needs OBS WebSocket or the OBS helper (**Settings → OBS**). If a dock stays blank, keep Mycelian running and restart OBS.

### Run from source

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. Mycelian uses Python 3.14 or newer; uv downloads it if you don't have it.

```bash
git clone https://github.com/mushroomsuprise/Mycelian.git
cd Mycelian
uv sync
uv run python main.py
```

On Linux, the window uses Qt, which `uv sync` installs for you. If the window doesn't open, try `PYWEBVIEW_GUI=qt uv run python main.py`.

---

## Building from Source

Compile a standalone executable with PyInstaller:

```bash
uv sync
uv run python build.py            # Windows, macOS and Linux, from any of them
uv run python build.py --local    # only the OS you are on
```

Installers land in `Installers/`, ready to attach to a release, and the updater's files in
`packaged/`. Git ignores `Installers/`; commit `packaged/` with the release.

PyInstaller only builds for the OS it runs on, so the first form uses GitHub's build machines:
it copies the project to a temporary `mycelian-build/...` branch, waits for
`.github/workflows/build-platforms.yml` to build all three, then downloads, checks and unpacks the
results. After that it deletes the branch and the build with its files and logs from GitHub. A failed
build stays on GitHub for `--resume` until you start the next one. It needs push access to the
repository with a login git has saved (or `gh auth login`, or `GH_TOKEN`) that has the `repo` and
`workflow` scopes.

**Release draft:** the first form ends by filling in a release draft called `v<VERSION>` on GitHub: the
text comes from `RELEASE_NOTES.md`, the files are the installers. Then `RELEASE_NOTES.md` is emptied for
the next version (a copy stays in `Installers/`). Building the same version again replaces the
installers and adds only new notes. Nothing is committed or published for you:

1. Commit and push the version with `packaged/`. In-app updates download from the release's tag, and
   GitHub makes the tag from the newest commit when you publish.
2. Check the draft on the repository's Releases page and publish it.

| Option | What it does |
| --- | --- |
| `--platforms windows,linux` | Build only these on GitHub; the others keep their last build |
| `--resume` | Collect the last GitHub build after a lost connection, Ctrl+C or a re-run failed job |
| `--yes` | Don't ask before sending changes that aren't on GitHub yet |
| `--no-draft` | Don't touch the release draft, for a trial build |
| `--draft-only` | Build nothing; fill in the draft from `RELEASE_NOTES.md` and this version's files in `Installers/` |
| `--local --skip-installer` | Build for this OS without the installer |

The Windows installer needs `Mycelian.iss` in the project folder; without it, Windows gets the app
and updater files only. macOS builds are for Apple silicon. `packaged/` holds one version for every
OS, so build all of them for a release.

GitHub refuses files of 100 MB or more in a repository, and that is where in-app updates download
from (installers go on the release page, which allows 2 GB). Linux needs Qt's 204 MB web engine, so
the Linux build is a folder like the Windows one, with that single file stored as `.xz` (61 MB) and
unpacked by the updater. It only changes when Qt does, so normal updates stay small.

### Linux installers

One Linux build makes four installers for 64-bit Intel/AMD computers:

| Installer | For | Install or upgrade with |
| --- | --- | --- |
| `.deb` | Ubuntu 22.04+, Debian 12+, Linux Mint 21+, Pop!_OS 22.04+ | `sudo apt install ./mycelian_<version>-1_amd64.deb` |
| `.rpm` | Fedora, Nobara | `sudo dnf install ./mycelian-<version>-1.x86_64.rpm` |
| `.rpm` | openSUSE Tumbleweed | `sudo zypper install --allow-unsigned-rpm ./mycelian-<version>-1.x86_64.rpm` |
| `.pkg.tar.zst` | Arch, CachyOS, EndeavourOS, Manjaro | `sudo pacman -U --overwrite '/opt/mycelian/*' mycelian-<version>-1-x86_64.pkg.tar.zst` |
| `.tar.gz` | SteamOS, Bazzite and everything else | unpack it, then `./install.sh` as your normal user |

- The packages install to `/opt/mycelian`, owned by you so in-app updates work. `install.sh` installs
  to `~/.local/share/mycelian` without administrator rights; `./install.sh --uninstall` removes it.
- Upgrading and removing keep your settings and overlays.
- pacman needs `--overwrite` once Mycelian has updated itself, because pacman doesn't know the files
  the app added.
- The build runs on Ubuntu 22.04 and works on systems with glibc 2.34 or later. An app built with
  `--local` on a newer distribution only runs on systems at least that new.

`build.py` runs the whole test suite first. If any test fails it lists the failures and asks
whether to build anyway. Use `--skip-tests` to skip the tests, or `--ignore-test-failures` to keep
building without being asked (for unattended builds).

### Running the tests

```bash
uv run python run_tests.py              # every test: Python, plus the JavaScript tests (needs Node.js)
uv run python run_tests.py -k twitch    # extra arguments go to pytest
```

Each run writes a detailed log to `logs/tests/` (`latest.log` is the newest): full tracebacks
with the log output of each failing test, known bugs (tests marked `xfail` with a `BUG:` reason),
skipped tests and why, and the slowest tests. Tests never touch your real data: they use a
throwaway data folder, and the run fails if any real data file changes while it runs.

**Additional build notes:**

- **npm** is required to build the Stream Deck plugin (`streamdeck-plugin/mycelian/`)
- **macOS:** Xcode command line tools must be installed (`xcode-select --install`)
- **Linux:** Native window support requires the Qt packages from `uv sync` (see [Run from source](#run-from-source)); they are kept in Linux PyInstaller builds and excluded on Windows/macOS. Installing them needs a C compiler and the kernel headers for `evdev` (Ubuntu: `sudo apt install gcc libc6-dev linux-libc-dev`). The packages are made by [nfpm](https://nfpm.goreleaser.com), which the build downloads once into `builds/tools`

---

## Help

- Click **?** at the top of the app for searchable help on every feature. Help buttons next to settings open the right page.
- For developers: the *WebSocket Events* page in the in-app help describes what overlays can listen to.
- Found a bug or have an idea? [Open an issue](https://github.com/mushroomsuprise/Mycelian/issues).

---

## License

[MIT License](LICENSE). Copyright (c) 2024–2026 Mycelian

---

## A note on AI

AI tools were used to help create this app. Mycelian was still constructed with care, and not just "vibe coded": its features and design are thought through, problems are tracked down and fixed, and thousands of automated tests check that it keeps working.
