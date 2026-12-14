# journalOS

Voice journal pipeline: iPhone records a voice note → Mac sends it to Groq for transcription and a title → a Markdown entry appears in an Obsidian vault.

Public portfolio project. The owner (Conor) is the product owner and reviewer; Claude writes most of the code. Propose a plan before large changes, keep changes small, and explain design decisions so Conor can own them.

## How it works (v1)
1. **Capture (iOS Shortcut, outside this repo; its Mood Grid script is `ios/mood-grid.js`):** records audio and saves `<timestamp>.m4a` plus a `<timestamp>.json` sidecar (ISO timestamp, lat/lon if available) to `iCloud Drive/JournalInbox/`.
2. **Watch:** a long-running Python process (launchd agent) watches the inbox. Wait until both files exist and the audio has finished syncing (size stable) before processing.
3. **Transcribe:** Groq Whisper (`whisper-large-v3-turbo`), free tier. Keep transcription behind one small interface so it can be swapped.
4. **Title:** Groq LLM using the same prompt as Conor's existing Shortcut (2–5 word evocative title, or the title he says out loud). Fall back to the first few words of the transcript if Groq fails, so a note is never blocked by its title. Keep titling behind one small interface.
   - **Why Groq, not local (decided 2026-12-05):** local Whisper is ~1 GB of packages plus a ~1.6 GB model, and local titles need a small LLM on top. Too heavy for a journal app. Groq's free tier covers this usage. Switch to an on-device option once a lightweight one exists ([#4](https://github.com/conor-mcnally/journalOS/issues/4)).
5. **Write note:** create a new Markdown file in the vault, matching Conor's existing entry format (frontmatter incl. date, location for the Obsidian map). Never modify existing notes.
6. **Archive:** move processed audio + sidecar to an archive folder. Only after the note is confirmed written. Archived audio is deleted after a retention period; sidecar JSON is kept permanently (no journal text in it) (default 15 days, hard-coded as `DEFAULT_AUDIO_RETENTION_DAYS` in `config.py`; `0` = keep forever).
   - **Retention must be trivially easy to change:** optionally override with `AUDIO_RETENTION_DAYS` in `.env`. No code changes needed. Document it in `.env.example` and the README.
   - Config is read from `.env` only; process environment variables do not override it.
7. **Alert:** macOS notification if any inbox item is older than 24h or processing fails.

## Constraints
- **Privacy is a core feature.** Audio and transcripts go to Groq only; keep Zero Data Retention on in the Groq console. No journal content, real audio or vault paths ever committed. Tests use synthetic fixtures only. Do not ask for or paste real entries beyond what's needed to copy the note format.
- Config (vault path, inbox path, archive path, audio retention days, Groq API key) lives in a gitignored `.env` / config file; ship a `.env.example`.
- The vault is in iCloud (Obsidian). This script is the only automated writer to it. No Git sync of the vault.
- Python 3.12+, `uv` for env/deps, `pytest` for tests. Ask before adding dependencies beyond: python-dotenv, groq. Keep the install small.
- macOS (Apple Silicon) only for v1; say so in the README.
- Keep macOS-only code confined to `alerts.py` (osascript), `logs.py` (log path), `icloud.py` (brctl download), `apple_journal.py` (one-off Apple Journal import; sips/qlmanage previews) and `launchd/` + `scripts/`, so a later Raspberry Pi port (#12) is a small swap.

## Scope
- **v1 only** — the pipeline above, tests, README, launchd plist, demo video.
- **Frozen until v1 has processed 14 real entries unattended:** mood tracker, insights dashboard, ride routes, journal prompts, photo maps.
- **Photos unfrozen early (Conor, 2026-12-06):** small previews in `Journal/attachments/`, linked to the original via the "Journal Photo" shortcut (`docs/inbox-format.md`). No photo map yet; photo coordinates stay in the archived sidecar.
- **Apple Journal import (Conor, 2026-12-14):** one-off `journalos import-apple-journal` for old Journal app entries. Everything the notes can't use yet (map visits, music, workouts, photo metadata) is kept in the archive (raw export + per-note sidecar JSON) for later features.
- **Cut:** Obsidian Git, Kanban board.

## Open questions
- None right now. Note format is settled: see `src/journalos/note.py` (copies Conor's Shortcut template; `mood` is the Mood Grid word passed through from the phone, the tracker itself is frozen; photo previews go above the transcript).

## README
Must include an architecture diagram, setup steps, and a "Why it's built this way" section. That section is in Conor's own words; don't rewrite it without asking him.
