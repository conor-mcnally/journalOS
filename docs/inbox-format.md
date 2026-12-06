# Inbox format

The iPhone Shortcut saves **two files per recording** into `iCloud Drive/JournalInbox/`.
Both files share the same name; only the extension differs.

```
JournalInbox/
├── 2026-12-05T21-14-03.m4a    audio
└── 2026-12-05T21-14-03.json   sidecar
```

## File name

The recording time as `yyyy-MM-dd'T'HH-mm-ss`. It uses dashes instead of colons
because colons cause trouble in file names. The name only needs to match between
the two files; the real time is read from the sidecar.

## Sidecar JSON

```json
{
  "timestamp": "2026-12-05T21:14:03+00:00",
  "lat": 54.5973,
  "lon": -5.9301,
  "place": "Belfast, Northern Ireland",
  "weather": "Light rain, 9°C",
  "mood": "calm"
}
```

| Key         | Required | Value |
|-------------|----------|-------|
| `timestamp` | yes      | ISO 8601 date and time. Include the timezone offset (`+00:00`, `+01:00` or `Z`). Without one, the Mac's local time zone is assumed. |
| `lat`       | no       | Latitude, −90 to 90. A number, or a number as text. |
| `lon`       | no       | Longitude, −180 to 180. A number, or a number as text. |
| `place`     | no       | Place name (e.g. `Belfast, Northern Ireland`), copied into the note's `location:`. Text. |
| `weather`   | no       | Weather description, copied into the note's `weather:`. Text. |
| `mood`      | no       | Mood word from the Mood Grid (e.g. `calm`), copied into the note's `mood:`. Text. |

- No location? Leave out `lat` and `lon`, or set them to `null` or `""`. Give both or neither.
- `place`, `weather` and `mood` can be left out, `null` or `""` too (the Mood Grid returns `""` when you tap Skip). The note then leaves those properties empty.
- Extra keys are ignored, so the Shortcut can add more later without breaking anything.

## Building it in Shortcuts

Two shortcuts: **Journal OS** (the main one) and **Journal OS - Mood** (the Mood Grid).

### Journal OS

1. **Current Date**.
2. **Format Date** (that Date): Custom format `yyyy-MM-dd'T'HH-mm-ss`. This is the file name.
3. **Format Date** (same Date): Custom format `yyyy-MM-dd'T'HH:mm:ssxxx`. This is `timestamp` (e.g. `2026-12-06T17:30:55+00:00`). Taking the date before recording means it's when you started talking.
4. **Record Audio**: Audio Quality Normal, Start Recording Immediately, Finish Recording On Tap.
5. **Set Name** of the Recorded Audio to `<file name>.m4a`.
6. **Save File** to **iCloud Drive → JournalInbox**: Ask Where to Save off, Subpath empty, Overwrite off.
7. **Get Current Location**, then **Get Details of Locations** five times: Latitude, Longitude, Town/City, County, Region.
8. **If** Region is `United Kingdom`: **Text** `Town/City, County` (e.g. `Belfast, Northern Ireland`). **Otherwise**: **Text** `Town/City, Region` (e.g. `Paris, France`). **End If**. The If result is `place`.
9. **Get Current Weather** at Current Location, then **Get Details of Weather Conditions**: Condition and Temperature. **Text** `Condition, Temperature` (e.g. `Cloudy, 11°C`). This is `weather`.
10. **Run Shortcut** "Journal OS - Mood", then **Get Dictionary Value** `mood` from its result.
11. **Dictionary** with keys `timestamp`, `place`, `weather`, `mood` (Text) and `lat`, `lon` (Number).
12. **Text** containing just the Dictionary (this turns it into JSON), then **Set Name** to `<file name>.json`.
13. **Save File** to **iCloud Drive → JournalInbox**, same settings as step 6.
14. **Open App**: Shortcuts. Otherwise the Mood Grid leaves you in Scriptable. This is safe here, unlike in the script, because everything is already saved. (iOS no longer has a "Go to Home Screen" action.)

The audio is saved straight after recording, before location, weather and mood. If any later step fails, the recording is already safe in the inbox. It waits there without its JSON, and after 24 hours the Mac alerts you.

### Journal OS - Mood

1. **Run Script** (Scriptable's current action, not the deprecated one): saved script "Journal OS - Mood Grid", Input Type None, **Allow Long Running on**, Show When Run on, **Open When Run on**.
2. **Get Dictionary from** the Script Result.
3. **Stop and Output** the Dictionary.

The script shows the Mood Meter grid and returns `{"mood": "word"}` (or `""` on Skip) with `Script.setShortcutOutput()`. When it finishes, Scriptable is still on screen. Journal OS carries on in the background, saves the JSON, then switches back to Shortcuts (step 14).

### Pitfalls

- **Save File destination:** pick the JournalInbox folder itself. "Shortcuts" plus a Subpath of `JournalInbox` saves into `iCloud Drive/Shortcuts/JournalInbox/`, which the Mac doesn't watch. Folder choices don't survive importing a `.shortcut` file, so set them again after an import.
- **Scriptable needs Open When Run:** the grid is a web view, which Scriptable won't show inside Shortcuts.
- **Don't reopen Shortcuts from the script:** `Safari.open("shortcuts://")` resets the Shortcuts app to its home screen, which kills the running shortcut ("There was a problem running the shortcut").
- **Avoid Delete Files:** iOS asks for confirmation every time, and a shortcut run from another shortcut can't show that prompt, so it fails.
- **Accidental taps:** recordings under 2 seconds are skipped on the Mac (no note), so a mis-tap needs no clean-up.

What the Mac checks is defined in `src/journalos/inbox.py` (`load_sidecar`).
