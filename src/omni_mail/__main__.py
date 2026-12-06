"""Allow `python3 -m omni_mail` invocation."""

import sys
from .cli import main

if __name__ == "__main__":
    sys.exit(main())
