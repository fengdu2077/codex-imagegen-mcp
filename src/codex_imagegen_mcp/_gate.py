"""Windows only. Never start the CLI before our parent assigns us to its job."""

import os
import subprocess
import sys

if __name__ == "__main__":
    # One raw byte prevents Python from buffering any of the CLI's stdin.
    if os.read(0, 1) != b"!":
        sys.exit(1)
    sys.exit(subprocess.call(sys.argv[1:], shell=False))
