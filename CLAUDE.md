# journalOS

Local-first voice journal pipeline: iPhone records a voice note → Mac transcribes it locally → a Markdown entry appears in an Obsidian vault.

Public portfolio project. The owner (Conor) is the product owner and reviewer; Claude writes most of the code. Propose a plan before large changes, keep changes small, and explain design decisions so Conor can own them.

## How it works (v1)
1. **Capture (iOS Shortcut, outside this repo):** records audio and saves `<timestamp>.m4a` plus a `<timestamp>.json` sidecar (ISO timestamp, lat/lon if available) to `iCloud Drive/JournalInbox/`.
2. **Watch:** a long-running Python process (launchd agent) watches the inbox. Wait until both files exist and the audio has finished syncing (size stable) before processing.
3. **Transcribe:** `mlx-whisper` locally by default. Groq Whisper is an opt-in fallback enabled by config. Keep transcribers behind one small interface.
4. **Title:** short title from the transcript. Start simple (local model or first-sentence heuristic); no cloud LLM by default.
5. **Write note:** create a new Markdown file in the vault, matching Conor's existing entry format (frontmatter incl. date, location for the Obsidian map). Never modify existing notes.
6. **Archive:** move processed audio + sidecar to an archive folder. Only after the note is confirmed written. Archived audio is deleted after a retention period (default 15 days, hard-coded as `DEFAULT_AUDIO_RETENTION_DAYS` in `config.py`; `0` = keep forever).
   - **Retention must be trivially easy to change:** optionally override with `AUDIO_RETENTION_DAYS` in `.env`. No code changes needed. Document it in `.env.example` and the README.
   - Config is read from `.env` only; process environment variables do not override it.
7. **Alert:** macOS notification if any inbox item is older than 24h or processing fails.

## Constraints
- **Privacy is a core feature.** No journal content, real audio or vault paths ever committed. Tests use synthetic fixtures only. Do not ask for or paste real entries beyond what's needed to copy the note format.
- Config (vault path, inbox path, archive path, audio retention days, transcriber choice, API keys) lives in a gitignored `.env` / config file; ship a `.env.example`.
- The vault is in iCloud (Obsidian). This script is the only automated writer to it. No Git sync of the vault.
- Python 3.12+, `uv` for env/deps, `pytest` for tests. Ask before adding dependencies beyond: watchdog, mlx-whisper, python-dotenv (or pydantic-settings), groq (optional extra).
- macOS (Apple Silicon) only for v1; say so in the README.

## Scope
- **v1 only** — the pipeline above, tests, README, launchd plist, demo gif.
- **Frozen until v1 has processed 14 real entries unattended:** mood tracker, insights dashboard, ride routes, journal prompts, photo maps.
- **Cut:** Obsidian Git, Kanban board.

## Open questions
- Exact note format: Conor will provide 1–2 sample entries (redacted) to match.
- Is local Whisper accurate enough (Belfast accent, background noise)? Compare against Groq on ~10 recordings before dropping Groq.

## README
Must include an architecture diagram, setup steps, and a "Why it's built this way" section. Leave that section as a placeholder for Conor to write himself.
