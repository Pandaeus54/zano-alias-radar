"""Allow `python -m zano_alias_radar` to run the CLI."""

import sys

from zano_alias_radar.cli import main

if __name__ == "__main__":
    sys.exit(main())
