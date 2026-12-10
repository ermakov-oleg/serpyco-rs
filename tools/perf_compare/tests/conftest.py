import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# compare.py is Linux-only (fcntl); the remaining modules are portable.
collect_ignore = ['test_compare.py'] if sys.platform == 'win32' else []
