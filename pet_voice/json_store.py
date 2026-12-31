"""Shared read helper for the local JSON stores."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

LOG = logging.getLogger(__name__)


def read_dict(path: Path, *, for_update: bool = False) -> dict:
    """Return the stored object, or {} when the file is missing or unusable.

    With for_update the caller is about to replace the file, so a damaged file is
    first renamed to a backup. If it cannot be read or renamed, OSError is raised
    and the original stays in place.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except OSError:
        if for_update:
            raise
        return {}
    except ValueError:
        pass
    if for_update:
        backup = path.with_name(f"{path.stem}.damaged-{time.time_ns()}{path.suffix}")
        path.replace(backup)
        LOG.warning("%s is damaged. Kept a copy at %s", path, backup)
    return {}
