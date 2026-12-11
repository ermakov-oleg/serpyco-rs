import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# compare.py runs only on the perf host: Linux (fcntl), Python 3.11+ (tomllib).
collect_ignore = ['test_compare.py'] if sys.platform == 'win32' or sys.version_info < (3, 11) else []
