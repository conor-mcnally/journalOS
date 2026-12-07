# Inbox format

The iPhone Shortcut saves **two files per recording** into `iCloud Drive/JournalInbox/`.
Both files share the same name; only the extension differs. Optional photo previews
use the same name plus `-1`, `-2`, …

```
JournalInbox/
├── 2026-12-05T21-14-03.m4a      audio
├── 2026-12-05T21-14-03.json     sidecar
├── 2026-12-05T21-14-03-1.jpg    photo preview (optional)
└── 2026-12-05T21-14-03-2.jpg    photo preview (optional)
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
  "mood": "calm",
  "photos": [
    {"file": "2026-12-05T21-14-03-1.jpg", "taken": "2026-12-05T14:45:47+00:00", "lat": 54.6, "lon": -5.93}
  ]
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
| `photos`    | no       | List of photo previews, one object per photo (below). |

Each entry in `photos`:

| Key     | Required | Value |
|---------|----------|-------|
| `file`  | yes      | The preview's file name in the inbox: the recording's name plus `-<number>.jpg` (or `.jpeg`). |
| `taken` | yes      | When the **original** photo was taken, to the second, with its timezone offset (same format as `timestamp`). The note uses it to find the original in Photos. |
| `lat`, `lon` | no  | Where the photo was taken. Not used by the Mac yet; kept in the archived sidecar for a future photo map. |

- No location? Leave out `lat` and `lon`, or set them to `null` or `""`. Give both or neither.
- `place`, `weather` and `mood` can be left out, `null` or `""` too (the Mood Grid returns `""` when you tap Skip). The note then leaves those properties empty.
- Extra keys are ignored, so the Shortcut can add more later without breaking anything.
- A bad entry in `photos` (wrong file name, missing or unreadable `taken`) is skipped with a warning in the log; the note is still written.
- A listed photo that hasn't reached the Mac yet is waited for, for up to an hour. After that the note is written without it.

## Photos in the note

Each preview is copied to `Journal/attachments/<yyyy-MM-dd> <HH-mm>-<n>.jpg` in the vault and shown above the transcript. The inbox copy is then deleted. Tapping a preview runs the **Journal Photo** shortcut with the time the photo was taken, which opens the full-size original from Photos:

```markdown
[![photo|110](<attachments/2026-12-05 21-14-1.jpg>)](shortcuts://run-shortcut?name=Journal%20Photo&input=text&text=2026-12-05%2014%3A45%3A47%20%2B00%3A00)
```

The preview size is set on the phone (the Resize step), and how wide it shows in Obsidian is `PHOTO_WIDTH` in `src/journalos/note.py`.

## Building it in Shortcuts

Two shortcuts: **Journal OS** (the main one) and **Journal OS - Mood** (the Mood Grid).

### Journal OS

1. **Current Date**.
2. **Format Date** (that Date): Custom format `yyyy-MM-dd'T'HH-mm-ss`. This is the file name.
3. **Format Date** (same Date): Custom format `yyyy-MM-dd'T'HH:mm:ssxxx`. This is `timestamp` (e.g. `2026-12-06T17:30:55+00:00`). Taking the date before recording means it's when you started talking.
4. **Record Audio**: Audio Quality Normal, Start Recording Immediately, Finish Recording On Tap.
5. **Set Name** of the Recorded Audio to `<file name>.m4a`.
6. **Save File** to **iCloud Drive → JournalInbox**: Ask Where to Save off, Subpath empty, Overwrite off.
7. **Choose from Menu** "Add photos?" with two items, **Add photos** and **No photos**. Under **Add photos**:
   1. **Select Photos**, Select Multiple on.
   2. **Repeat with Each** photo:
      - **Get Details of Images**: Date Taken, then **Format Date** with Custom format `yyyy-MM-dd'T'HH:mm:ssxxx`. This is `taken`.
      - **Resize Image** (Repeat Item): Longest Edge `400`. This is the preview size; change it here.
      - **Convert Image** to JPEG, Quality 0.8, **Preserve Metadata off** (the preview carries no GPS or camera details).
      - **Text** `<file name>-<Repeat Index>.jpg`, **Set Name** of the JPEG to it, and **Save File** to JournalInbox (same settings as step 6).
      - **Get Details of Images**: Location. **If** Location has any value: **Get Details of Locations** Latitude and Longitude, then **Dictionary** `file`, `taken` (Text), `lat`, `lon` (Number). **Otherwise**: **Dictionary** `file`, `taken` only. Screenshots and saved images have no location, and reading details of an empty location would stop the shortcut.
      - **Text** containing just that Dictionary (JSON), then **Add to Variable** `Photo List`.

   **No photos** does nothing. The menu goes here, before the Mood Grid, because after the grid you're in Scriptable, where the photo picker can't show.
8. **Get Current Location**, then **Get Details of Locations** five times: Latitude, Longitude, Town/City, County, Region.
9. **If** Region is `United Kingdom`: **Text** `Town/City, County` (e.g. `Belfast, Northern Ireland`). **Otherwise**: **Text** `Town/City, Region` (e.g. `Paris, France`). **End If**. The If result is `place`.
10. **Get Current Weather** at Current Location, then **Get Details of Weather Conditions**: Condition and Temperature. **Text** `Condition, Temperature` (e.g. `Cloudy, 11°C`). This is `weather`.
11. **Run Shortcut** "Journal OS - Mood", then **Get Dictionary Value** `mood` from its result.
12. **Dictionary** with keys `timestamp`, `place`, `weather`, `mood` (Text) and `lat`, `lon` (Number).
13. **Text** containing just the Dictionary (this turns it into JSON). **Set Variable** `Sidecar Out` to it.
14. **If** `Photo List` has any value:
    - **Combine Text** `Photo List` with Custom separator `,`.
    - **Replace Text** `\}\s*$` with `,"photos":[<Combined Text>]}` in the step 13 text, Regular Expression on. This adds the `photos` list just before the JSON's closing brace.
    - **Set Variable** `Sidecar Out` to the result.

    Without photos, the JSON is exactly as before.
15. **Set Name** of `Sidecar Out` to `<file name>.json`, then **Save File** to **iCloud Drive → JournalInbox**, same settings as step 6.
16. **Open App**: Shortcuts. Otherwise the Mood Grid leaves you in Scriptable. This is safe here, unlike in the script, because everything is already saved. (iOS no longer has a "Go to Home Screen" action.)

The audio is saved straight after recording, before photos, location, weather and mood. If any later step fails, the recording is already safe in the inbox. It waits there without its JSON, and after 24 hours the Mac alerts you.

### Journal OS - Mood

1. **Run Script** (Scriptable's current action, not the deprecated one): saved script "Journal OS - Mood Grid", Input Type None, **Allow Long Running on**, Show When Run on, **Open When Run on**.
2. **Get Dictionary from** the Script Result.
3. **Stop and Output** the Dictionary.

The script is [`ios/mood-grid.js`](../ios/mood-grid.js): paste it into a new Scriptable script named "Journal OS - Mood Grid". It shows all 100 Mood Meter words as one map of bubbles, laid out like the real chart and bigger than the screen. Drag to pan; the bubble in the centre swells while its neighbours shrink aside. Tap a bubble to bring it to the centre, and tap the centre bubble to choose it. It returns `{"mood": "word"}` (or `""` on Skip) with `Script.setShortcutOutput()`. When it finishes, Scriptable is still on screen. Journal OS carries on in the background, saves the JSON, then switches back to Shortcuts (step 16).

How it feels (bubble size, swell, momentum) is set by named constants at the top of the page's script.

### Journal Photo

Opens the original of a tapped preview. Its input is a date as text, e.g. `2026-12-05 14:45:47 +00:00`.

1. **Get Dates from** Shortcut Input.
2. **Format Date** (Dates): Custom `yyyy-MM-dd HH:mm:ss`.
3. **Adjust Date**: Add 1 day to Dates.
4. **Find Photos** where Date Taken **is between** Dates and Adjusted Date.
5. **Repeat with Each** photo: **Get Details of Images** (Date Taken), **Format Date** the same way as step 2, and **If** it equals step 2's result, **Add to Variable** `Matches`.
6. **Quick Look** `Matches`.
7. **Open App**: Obsidian, so closing the photo goes back to the note.

Find Photos' date filters only compare whole days: a one-second "is between" window, or "is after" plus "is before", matches nothing. That's why it finds the whole day's photos and then compares each one to the second. The timezone offset in the input is honoured, so a preview tapped in another timezone still opens the right photo.

### Pitfalls

- **Save File destination:** pick the JournalInbox folder itself. "Shortcuts" plus a Subpath of `JournalInbox` saves into `iCloud Drive/Shortcuts/JournalInbox/`, which the Mac doesn't watch. Folder choices don't survive importing a `.shortcut` file, so set them again after an import.
- **Scriptable needs Open When Run:** the grid is a web view, which Scriptable won't show inside Shortcuts.
- **Don't reopen Shortcuts from the script:** `Safari.open("shortcuts://")` resets the Shortcuts app to its home screen, which kills the running shortcut ("There was a problem running the shortcut").
- **Avoid Delete Files:** iOS asks for confirmation every time, and a shortcut run from another shortcut can't show that prompt, so it fails.
- **Don't cancel the photo picker:** cancelling Select Photos stops the whole shortcut, so the JSON is never saved. Choose **No photos** in the menu instead.
- **Set Dictionary Value won't take the photo list:** it fails with "No value was provided to the Set Dictionary Value action" when given a list of dictionaries. That's why step 14 adds `photos` to the JSON as text.
- **iCloud can be slow:** one night the phone's files took about 10 minutes to reach the Mac. If the Mac shows nothing, check Files → iCloud Drive → JournalInbox on the phone before suspecting the Shortcut.
- **Accidental taps:** recordings under 2 seconds are skipped on the Mac (no note), so a mis-tap needs no clean-up.

What the Mac checks is defined in `src/journalos/inbox.py` (`load_sidecar`).
