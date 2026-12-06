# Architecture (v1)

![journalOS v1 architecture](architecture.png)

```mermaid
flowchart TD
    A[iPhone shortcut<br/>record voice note] --> B[iCloud JournalInbox<br/>audio + JSON sidecar]
    B --> C[Mac watcher - Python]
    C <--> G[Groq API<br/>Whisper transcript + title]
    C --> D[Obsidian vault - iCloud<br/>new Markdown entry]
    C --> E[Local archive<br/>audio kept 15 days<br/>JSON kept permanently]
    C -.-> F[macOS alert<br/>stuck over 24h or failed]
```

Nothing in this flow leaves your own devices apart from iCloud sync and Groq, which transcribes the audio and writes the title. Keep Zero Data Retention switched on in the Groq console. Moving to a lightweight on-device option is tracked in [#4](https://github.com/conor-mcnally/journalOS/issues/4).
