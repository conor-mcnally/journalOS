# journalOS

[![Tests](https://github.com/conor-mcnally/journalOS/actions/workflows/tests.yml/badge.svg)](https://github.com/conor-mcnally/journalOS/actions/workflows/tests.yml)

Talk into your iPhone; a journal entry appears in Obsidian.

https://github.com/user-attachments/assets/86936fe9-67fe-4e65-bab3-5a30df172018

journalOS is a small background app for the Mac. You record a voice note with an iPhone Shortcut, and within a minute or so of your Mac seeing it, a new Markdown entry lands in your Obsidian vault: transcribed, titled, dated, and tagged with where you were and what the weather was like.

> **macOS only** for v1 (tested on Apple Silicon). Runs as a background launchd agent.

## How it works

```mermaid
flowchart TD
    A[iPhone Shortcut<br/>record voice note<br/>+ time, location, weather, photos] --> B[iCloud Drive: JournalInbox<br/>audio .m4a + sidecar .json<br/>+ photo previews .jpg]
    B --> C[journalOS on the Mac<br/>scans every 30 s]
    C <--> G[Groq API<br/>Whisper transcript + title]
    C --> D[Obsidian vault in iCloud<br/>new Markdown note]
    C --> E[Local archive<br/>audio kept 15 days<br/>JSON kept permanently]
    C -.-> F[macOS notification<br/>failed, stuck 24h, or Groq key expired]
```

1. **Capture (iPhone).** A Shortcut records audio and saves two files to `iCloud Drive/JournalInbox/`: the recording (`.m4a`) and a small JSON file with the time, coordinates, place name, weather and your mood (picked from a Mood Meter grid) *at the moment you recorded*. You can also pick photos; small previews of them are saved alongside. The format is in [`docs/inbox-format.md`](docs/inbox-format.md).
2. **Wait until ready.** The Mac waits until both files (and any photos) have fully synced and stopped changing.
3. **Transcribe.** The audio goes to Groq's hosted Whisper (`whisper-large-v3-turbo`).
4. **Title.** A Groq LLM writes a short title, or uses the one you say out loud if you start with it ("Sunday walk. So today I…"). If that fails for any reason, the first few words of the transcript are used instead, so a title never blocks a note.
5. **Write the note.** A new file `Journal/<yyyy-MM-dd> <HH-mm> <Title>.md` is created in the vault. Existing notes are never modified or overwritten. Photo previews are copied to `Journal/attachments/` and shown above the transcript; tapping one opens the original in Photos (via the **Journal Photo** shortcut).
6. **Archive.** Only after the note is written and verified, the recording and JSON move to a local archive. Audio is deleted after 15 days (configurable); the JSON files (no journal text) are kept.
7. **Alert.** You get a macOS notification if a recording fails, sits in the inbox for over 24 hours, or Groq rejects the API key.

If the Mac is off or asleep, recordings simply wait in iCloud and are processed next time it's on. Each note gets the time you *recorded* it, not when it was processed.

### Example note

```markdown
---
date: 2026-12-06
time: "00:41"
schema_version: 1
title: "Background test"
tags: []
mood: "calm"
location: "Belfast, Northern Ireland"
coordinates: [54.5973, -5.9301]
people: []
weather: "Clear, 4°C"
source: "groq-whisper-large-v3-turbo"
raw_preserved: true
audio: "2026-12-06T00-41-37.m4a"
---
Background test. I walked along the river and watched two swans chase a seagull away from the bridge.
```

## Privacy

- **What leaves your devices:** the audio and transcript go to [Groq](https://groq.com) for transcription and titling. Turn on **Zero Data Retention** in the Groq console (Settings → Data Controls). Everything else stays on your iPhone, iCloud and Mac.
- **Photos never go to Groq.** Previews travel through iCloud to your vault only; where a photo was taken stays in the archived JSON, not the note.
- **Logs and notifications** name recordings and error types, never what you said.
- **Nothing personal is in this repo:** your paths and API key live in a gitignored `.env`; tests use synthetic data only.
- Moving transcription on-device, once there's a lightweight option, is tracked in [#4](https://github.com/conor-mcnally/journalOS/issues/4).

## Setup

### Requirements

- A Mac running macOS (tested on Apple Silicon)
- [uv](https://docs.astral.sh/uv/) (`brew install uv`); it installs Python 3.12+ for you
- An Obsidian vault stored in iCloud Drive
- A free [Groq](https://console.groq.com) account and API key
- An iPhone with the Shortcuts app

The whole install, dependencies included, is about 20 MB. No models are downloaded.

### 1. Install

```sh
git clone https://github.com/conor-mcnally/journalOS.git
cd journalOS
uv sync
```

### 2. Configure

```sh
cp .env.example .env
open -e .env
```

Fill in:

| Setting | What it is |
|---|---|
| `INBOX_PATH` | Where the iPhone saves recordings. Default: `JournalInbox` in iCloud Drive. Create this folder in Finder if it doesn't exist. |
| `VAULT_PATH` | Your Obsidian vault folder, e.g. `~/Library/Mobile Documents/iCloud~md~obsidian/Documents/<Vault name>`. Notes go into its `Journal/` subfolder. |
| `ARCHIVE_PATH` | Where processed recordings are moved. Default `~/journalOS-archive`; created automatically. |
| `GROQ_API_KEY` | Your Groq API key. |

Optional:

| Setting | Default | What it does |
|---|---|---|
| `AUDIO_RETENTION_DAYS` | `15` | Days to keep archived audio before deleting it. `0` keeps it forever. The JSON files are always kept. |
| `GROQ_TRANSCRIBE_MODEL` | `whisper-large-v3-turbo` | Groq speech-to-text model. |
| `GROQ_TITLE_MODEL` | `openai/gpt-oss-20b` | Groq chat model for titles. Groq retires models every few months; if titles start falling back to the first few words, pick a current one from [Groq's model list](https://console.groq.com/docs/models). |

Settings are read from `.env` only; environment variables don't override it. Then check it:

```sh
uv run journalos check
```

### 3. Try it once

Put a recording (`.m4a` + `.json`, see [`docs/inbox-format.md`](docs/inbox-format.md)) in the inbox, then:

```sh
uv run journalos once
```

You should see `<recording>: done  <date> <time> <Title>.md`, and the note in your vault's `Journal/` folder.

### 4. Run it in the background

```sh
scripts/install_launchd.sh
```

This installs dependencies, checks your config, and registers a launchd agent that starts at login, scans every 30 seconds, and restarts if it crashes. It uses about 45 MB of memory and effectively no CPU while idle. Re-run it any time to restart (e.g. after editing `.env`).

### 5. Set up the iPhone Shortcut

Build a Shortcut that saves the audio and JSON into `JournalInbox` as described in [`docs/inbox-format.md`](docs/inbox-format.md). To open photos from a note, also build the small **Journal Photo** shortcut described there. Two tips:

- Set **Record Audio** to **Normal** quality. That's about 0.5 MB a minute; "Very High" is roughly 6× bigger and hits Groq's 25 MB file limit after about 8 minutes.
- Work out `place` and `weather` on the phone (Shortcuts has built-in actions for both), so they reflect the moment you recorded, however late the Mac processes it.

## Day to day

| Task | How |
|---|---|
| See what it's doing | `tail -f ~/Library/Logs/journalOS/journalos.log` (or open it in Console.app) |
| Is it running? | `launchctl print gui/$(id -u)/com.journalos.watcher \| grep state` |
| See your streaks | `uv run journalos streak` (see below) |
| Restart | `scripts/install_launchd.sh` |
| Stop and remove | `scripts/uninstall_launchd.sh` (leaves notes, archive and logs alone) |
| Change audio retention | Set `AUDIO_RETENTION_DAYS` in `.env`, then restart |

### Streaks

```
$ uv run journalos streak
Daily:  5 days (best 12), no entry yet today
Weekly: 9 weeks (best 9)
```

A day or a week (Monday to Sunday) counts if it has at least one entry. Today and this week don't break a streak until they're over. Streaks are counted from the dates in note filenames, so imported entries count too and no entry is ever opened.

Your streak can also sit beside the `Journal` folder in Obsidian's file list, e.g. **🔥 5d · 3w** (5 days, 3 weeks). The flame is grey until you've made an entry today, and the label disappears when there's no streak. The background app keeps it up to date through a small CSS snippet in your vault's `.obsidian/snippets/` folder. To show it, turn on **journalos-streak** in Obsidian under *Settings → Appearance → CSS snippets*. It only updates while your Mac is on.

### Notifications

| Notification | What happened | What to do |
|---|---|---|
| **Recording failed** | Moved to `ARCHIVE_PATH/failed/`. The message says why (e.g. *file too large*, *broken JSON*). Temporary problems like Groq being down are retried after 1 and 10 minutes first. | Check the reason. To retry, move both files from `failed/` back into the inbox. `failed/` is never auto-deleted. |
| **Recording stuck** | Something has sat in the inbox for 24 h: usually audio that never finished syncing, or a JSON file without its audio. | Open the inbox in Finder. If files show a cloud icon, click to download them (see *Troubleshooting*). |
| **Groq API key expired** | Groq rejected the key. Recordings stay in the inbox; nothing is moved to `failed/`. | Create a new key at console.groq.com, paste it into `.env` as `GROQ_API_KEY`, and run `scripts/install_launchd.sh`. Waiting recordings then process automatically. |

Recordings with no speech, including accidental taps under 2 seconds, are archived without a note and don't notify you. The log shows *"skipped: no speech"*.

When a Focus mode (e.g. Do Not Disturb) is on, notifications go quietly to Notification Centre. To let them through, allow **Script Editor** in that Focus's settings.

### Importing old Apple Journal entries

A one-off import for entries written in Apple's Journal app before journalOS existed:

1. On the Mac, open Journal, select all entries, and choose **File > Export**.
2. Preview it: `uv run journalos import-apple-journal ~/Downloads/AppleJournalEntries --dry-run`
3. Import: the same command without `--dry-run`.

Each entry becomes a note named `<date> <Title>.md` (Journal doesn't export the time, so `time:` is empty), with its text (bold, italic and lists kept), State of Mind words as `mood`, and a place and coordinates for the map. Photos and videos get small previews in `attachments/` that open the original through the "Journal Photo" shortcut. Journal sometimes exports a generic icon instead of a photo. The importer then finds the photo in the Mac's Photos library by the time it was taken and uses the thumbnail Photos keeps on disk (it reads a copy of the Photos database, never the live one). Photos it can't find, and videos for now, get a 📷/🎬 link to the original instead. Use `--no-photos-library` to skip this, or `--photos-library <path>` for a library in a non-standard place.

Run it into an empty `Journal/` folder or let it skip what's there. Don't delete imported notes and re-import them straight away: iCloud can bring the deleted versions back as conflict copies (`… 2.md`).

Nothing in the export is lost: the whole export is copied to `ARCHIVE_PATH/apple-journal/export-<date>/`, and each note gets a JSON file in `ARCHIVE_PATH/apple-journal/notes/` with every attachment's metadata (map visits, music, workouts, photo dates and places), ready for features that aren't built yet. Nothing is sent to Groq. Running it again skips entries that already have a note.

### Troubleshooting

- **Recordings stuck as cloud-only files.** New recordings often reach the Mac as iCloud placeholders (name and size, no contents yet). journalOS spots these and asks iCloud to download them (the log says *"asking iCloud to download it"*). If one never arrives, you get the 24-hour alert. Right-click the inbox folder in Finder → *Download Now*, or turn on *Keep Downloaded* for it.
- **Titles are just the first few words.** Groq probably retired the title model. Set `GROQ_TITLE_MODEL` to a current model and restart. The log line *"Title generation failed (…)"* says why.
- **Nothing happens at all.** Check `~/Library/Logs/journalOS/launchd.log` for startup errors, and run `uv run journalos check`.

## Development

```sh
uv run pytest
```

Tests use synthetic recordings and a fake Groq client; they never touch the network, iCloud or a real vault.

On GitHub, every pull request and push to `main` runs:

- **Tests** on macOS (`.github/workflows/tests.yml`).
- **Dependency audit:** `pip-audit` checks everything pinned in `uv.lock` for known vulnerabilities (`.github/workflows/audit.yml`). It also runs weekly.
- **CodeQL** code scanning for Python and the workflows (GitHub's default setup, so there's no workflow file). It also runs weekly.

Secret scanning with push protection and Dependabot security updates are on in the repository settings. Dependabot also opens a monthly PR to update the GitHub Actions versions (`.github/dependabot.yml`).

```
src/journalos/
├── __main__.py     CLI: check, once, run, streak, import-apple-journal
├── config.py       .env loading and validation (DEFAULT_AUDIO_RETENTION_DAYS lives here)
├── inbox.py        find recordings, decide when they're ready, read the JSON sidecar
├── transcribe.py   Transcriber interface + Groq implementation
├── title.py        Titler interface + Groq implementation, fallback title, filename-safe cleaning
├── note.py         render and safely write the Markdown note
├── photos.py       copy photo previews into the vault
├── pipeline.py     one recording: transcribe → title → note → archive; retries and failures
├── archive.py      move to archive / failed, retention
├── alerts.py       macOS notifications
├── runner.py       the 30-second loop
├── streak.py       daily and weekly streaks, counted from note filenames
├── streak_label.py shows the streak beside the Journal folder in Obsidian (CSS snippet)
├── groq_client.py  shared Groq client
└── logs.py         log file setup
launchd/            launchd agent template
scripts/            install / uninstall the agent
docs/               architecture and inbox format
ios/                Mood Grid script for Scriptable (iPhone)
```

Transcription and titling each sit behind a one-method interface, so swapping Groq for something else means writing one new class.

## Why it's built this way

I built this to replace my old journaling routine: talk to ChatGPT, copy what it wrote, paste it into Apple Journal. It worked, but it was clunky, and my entries ended up locked inside an app.

Now I talk into my phone and the entry turns up in Obsidian on its own. At least with this I own it: every entry is a plain Markdown file in my vault, so I can do fun stuff with them later, like tracking my mood over time or mapping where I was.

A few choices follow from that:

- **Groq for transcription, not on-device.** Running Whisper locally meant about 2.6 GB of downloads, plus another model for titles. That's too heavy for a journal app. Groq's free tier covers my usage, with Zero Data Retention switched on. I'll move to an on-device option once a lightweight one exists ([#4](https://github.com/conor-mcnally/journalOS/issues/4)).
- **No server.** The phone drops files into iCloud and the Mac picks them up. If the Mac is off, recordings just wait.
- **It never touches existing notes.** journalOS only ever creates new entries, so it can't damage anything already in the vault.

## Roadmap

- **v1 (now):** the pipeline above, plus photos (brought forward). Frozen until v1 has processed 14 real entries unattended: mood tracking, insights dashboard, ride routes, journal prompts, photo maps.
- [#4](https://github.com/conor-mcnally/journalOS/issues/4): replace Groq with a lightweight on-device option.
- [#12](https://github.com/conor-mcnally/journalOS/issues/12): run on a Raspberry Pi home server instead of the Mac.
