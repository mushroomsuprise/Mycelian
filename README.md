<p align="center">
  <img src="assets/default_assets/images/Mycelian.png" alt="Mycelian" width="160">
</p>

<h1 align="center">Mycelian</h1>

<p align="center">
  <strong>Your all-in-one streaming control room — alerts, overlays, chatbot, and automation in one desktop app.</strong>
</p>

<p align="center">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-%3E%3D3.10-blue" alt="Python >=3.10"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/version-1.11.2-lightgrey" alt="Version 1.11.2">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-informational" alt="Platforms">
</p>

<p align="center">
  Mycelian is a streaming toolkit for Twitch creators who want polished alerts, interactive browser sources, and deep integrations — without juggling a dozen separate tools. A modern desktop app configures everything; a built-in web server at <code>http://localhost:5000</code> feeds real-time overlays to OBS through WebSocket-powered templates.
</p>

---

## What is Mycelian?

Mycelian brings your stream's alerts, overlays, chatbot, and automation into a single desktop application. Configure alerts and templates in the UI, drop browser sources into OBS, and let everything stay in sync in real time — from follows and subs to Spotify now-playing, PSN trophies, and custom interactive games.

**How it fits together:** desktop config UI ↔ Flask / Socket.IO server ↔ OBS browser sources

---

## Features

### Alerts

- Follows, subs, bits, raids, donations, channel points, and PSN trophy notifications
- Custom GIF animations and audio per alert type
- Live activity feed with history, replay, and skip controls

### Browser Sources & Templates

- Ready-made overlays: activity feed, BitBoss, chat, counters, roulette, now playing, and more
- Served locally at `http://localhost:5000/{template_name}` for OBS and other streaming software
- JSON-driven configuration with real-time WebSocket updates

### Spore Studio

- Visual overlay designer for building custom browser sources
- Event bindings, data displays, counters, and Stream Deck actions
- Preview and export templates without hand-writing boilerplate

### Source Controls

- Push live controls from the desktop app to overlays mid-stream
- Toggle states, counters, and dynamic values without refreshing browser sources

### Chatbot

- Custom commands with variables, cooldowns, and user-level permissions
- Automated event responses, quotes, greetings, and giveaways

### Connectors

- Trigger → condition → action automation workflows
- Chain Twitch events, OBS actions, template updates, and more

### Game Hooks

- Read live game data from supported PC games and broadcast it to browser templates
- Use live game data to trigger connectors and actions, or use it to control the game itself
- Supported games: Final Fantasy VII (2013), Factorio (Windows / macOS / Linux)

### Integrations

- **Twitch** — OAuth, EventSub, chat, channel points
- **Spotify** — Now playing with album artwork
- **PlayStation Network** — Trophy and game-status alerts
- **YouTube** — Channel playlist and video monitoring
- **OBS Studio** — WebSocket scene and source control
- **Stream Deck** — Plugin for alerts, connectors, and template actions

### Desktop App

Tabbed interface for everything in one place:

| Tab | Purpose |
|-----|---------|
| Activity Feed | Monitor and replay stream events |
| Alerts | Configure alert types, media, and priority |
| Source Settings | Template URLs and visual configuration |
| Source Controls | Live overlay controls |
| Connectors | Automation workflow designer |
| Chatbot | Commands, events, quotes, giveaways |
| Spore Studio | Custom overlay editor |
| Settings | Integrations, database, and app preferences |

---

## Quick Start

**Requirements:** Python 3.10+, Windows / macOS / Linux, internet for service integrations

On Linux, the native window uses Qt via pywebview (`QtPy` + `PyQt6` + `PyQt6-WebEngine`). Those packages are installed automatically by `uv sync` on Linux only and are not required on Windows or macOS. If the native window fails to open, try `PYWEBVIEW_GUI=qt uv run python main.py`.

```bash
# Install uv: https://docs.astral.sh/uv/getting-started/installation/
git clone https://github.com/mushroomsuprise/Mycelian.git
cd Mycelian
uv sync
uv run python main.py
```

**First-time setup:**

1. Open **Settings** and connect your Twitch account
2. Configure alerts in the **Alerts** tab
3. Copy browser source URLs from **Source Settings** into OBS
4. Watch events roll in on the **Activity Feed** tab

**Popular default browser source URLs:**

| URL | Description |
|-----|-------------|
| `http://localhost:5000/alerts` | Alert notifications |
| `http://localhost:5000/bitboss` | Interactive boss battle |
| `http://localhost:5000/chat` | Live chat overlay |
| `http://localhost:5000/counter` | Interactive counters |
| `http://localhost:5000/roulette` | Roulette wheel |

**Built-in OBS dock URLs:**

| URL | Description |
|-----|-------------|
| `http://localhost:5000/activity_feed` | Real-time alert feed |
| `http://localhost:5000/source_controls` | Live overlay controls |

Add those as **Custom Browser Docks** (View → Docks), not scene sources. If OBS starts before Mycelian, Cmd/Ctrl+R will not recover a failed dock (it reloads the error page). Keep Mycelian running and restart OBS. After OBS quits with Mycelian still running, those docks are pointed at a local boot page so the next OBS-first start waits for Mycelian.

For WebSocket API details, open the in-app **Help** browser and see the *WebSocket Events* topic.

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
- **Linux:** Native window support requires the Qt packages from `uv sync` (see Quick Start); they are kept in Linux PyInstaller builds and excluded on Windows/macOS. Installing them needs a C compiler and the kernel headers for `evdev` (Ubuntu: `sudo apt install gcc libc6-dev linux-libc-dev`). The packages are made by [nfpm](https://nfpm.goreleaser.com), which the build downloads once into `builds/tools`

---

## Help & Documentation

Mycelian ships with a built-in, searchable help system that stays up to date with the app:

- Click the **?** button in the main window header
- Use contextual help buttons next to individual settings
- Browse topics covering setup, templates, connectors, integrations, and troubleshooting

---

## License

[MIT License](LICENSE) — Copyright (c) 2024–2026 Mycelian

