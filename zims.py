"""Console launcher for ZIMS source checkouts and portable kits."""
import os
import sys
from pathlib import Path

if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    # Embedded Windows Python may ignore the script directory and PYTHONPATH.
    sys.path[:0] = [str(root), str(root / 'luna')]
    os.environ['PATH'] = os.pathsep.join(
        [str(root / 'bin'), str(Path(sys.executable).parent), os.environ.get('PATH', '')])
    from zims_terminal.cli import main
    sys.exit(main())
