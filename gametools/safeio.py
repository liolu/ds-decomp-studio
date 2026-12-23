"""Writes that survive Windows refusing a file for a moment.

Windows can refuse to open a file for a short time (antivirus, the search indexer, the Studio or another process
reading it): "[Errno 22] Invalid argument" or "[Errno 13] Permission denied" on a path that works a second later.
A pipeline that crashes there leaves nothing kept (reuse apply lost 732 verified matches after a 30-minute
bisection), so every write of delinks.txt / compilers.txt / symbols.txt goes through write_retry.
"""

import time
from pathlib import Path

TRIES = 10


def write_retry(path: Path, data: bytes | str, encoding: str = "utf-8") -> None:
    """path.write_bytes(data) (str: encoded, newlines kept as they are), retried for about 25 seconds."""
    raw = data.encode(encoding) if isinstance(data, str) else data
    for i in range(TRIES):
        try:
            Path(path).write_bytes(raw)
            return
        except OSError as e:
            if i == TRIES - 1 or isinstance(e, (FileNotFoundError, IsADirectoryError)):
                raise
            print(f"  {Path(path).name}: {e.strerror or e}, retrying...", flush=True)
            time.sleep(0.5 * (i + 1))
