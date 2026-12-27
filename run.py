# SPDX-License-Identifier: Apache-2.0
"""Source checkout launcher for isolated Python (-I), without global installation."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from naiwa.cli import main

    main()
