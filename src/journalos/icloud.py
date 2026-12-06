"""Ask iCloud Drive to download files that are only placeholders on this Mac.

When the iPhone uploads a recording, the Mac often first gets a "dataless"
placeholder: the file has its real name and size, but its contents are
still in iCloud. macOS won't download it when a background process like
ours reads it; the read fails with "Resource deadlock avoided".

inbox.py spots placeholders (they count as still syncing). The runner then
calls request_download() for each one, and the recording is processed once
the real file has arrived.

Design notes:
- macOS-only: uses `brctl`, Apple's iCloud Drive command-line tool. A
  Raspberry Pi port (#12) replaces this file; on Linux nothing is ever
  flagged as a placeholder, so it's never called.
- `brctl download` only starts the download and returns straight away.
- A failed request is logged, never raised. The runner asks again on the
  next scan, and the 24h stuck-recording alert covers the case where the
  file never arrives.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)


def request_download(path: Path) -> None:
    try:
        subprocess.run(["brctl", "download", str(path)], check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("Could not ask iCloud to download %s (%s)", path.name, type(e).__name__)
