"""Where the programs that belong to Aladdin live. The owner's own setup is the default.

The places come from Windows variables and not from the settings file, because
``start-web-search.cmd`` must be able to read the same one. Programs are started from these
folders, so a place counts only if it is a full path on a drive of this computer, such as
``C:\\Aladdin-voice``. Otherwise the folder Aladdin was started in, or another computer, could
decide which program runs. Nothing but the person's own Windows settings changes a place.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_ON_A_DRIVE = re.compile(r"[A-Za-z]:[\\/]")


def place(variable: str, default: str) -> Path:
    """The folder named by a Windows variable, or the default one."""
    wanted = os.environ.get(variable, "").strip().strip('"')
    return Path(wanted if _ON_A_DRIVE.match(wanted) else default)
