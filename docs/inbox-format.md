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
  "lon": -5.9301
}
```

| Key         | Required | Value |
|-------------|----------|-------|
| `timestamp` | yes      | ISO 8601 date and time. Include the timezone offset (`+00:00`, `+01:00` or `Z`). Without one, the Mac's local time zone is assumed. |
| `lat`       | no       | Latitude, −90 to 90. A number, or a number as text. |
| `lon`       | no       | Longitude, −180 to 180. A number, or a number as text. |

- No location? Leave out `lat` and `lon`, or set them to `null` or `""`. Give both or neither.
- Extra keys are ignored, so the Shortcut can add more later without breaking anything.

## Building it in Shortcuts

1. **Record Audio**.
2. **Format Date** (Current Date): Custom format `yyyy-MM-dd'T'HH-mm-ss`. This is the file name.
3. **Format Date** (Current Date): ISO 8601, include time. This is `timestamp`.
4. **Get Current Location**, then **Get Details of Locations** for Latitude and Longitude.
5. **Dictionary** with keys `timestamp`, `lat` and `lon` set from steps 3 and 4.
6. **Save File**: the recording, to `JournalInbox/<file name>.m4a`. Turn off "Ask Where to Save".
7. **Save File**: the Dictionary, to `JournalInbox/<file name>.json`.

Save the audio before the JSON. The Mac waits for both files anyway, so the order
isn't critical.

What the Mac checks is defined in `src/journalos/inbox.py` (`load_sidecar`).
