import gzip
import hashlib
import json
from pathlib import Path


DATA_DIR = Path(__file__).parent / 'data'


def read_jsonl(rel_path: str) -> list[bytes]:
    path = DATA_DIR / rel_path
    if not path.is_file():
        raise FileNotFoundError(f'scenario data file is missing: {path}')
    with gzip.open(path, 'rb') as f:
        raw = f.read()
    expected = _manifest().get(rel_path)
    if expected is not None:
        actual = hashlib.sha256(raw).hexdigest()
        if actual != expected['sha256']:
            raise ValueError(f'{rel_path}: sha256 {actual} does not match manifest {expected["sha256"]}')
    docs = [line for line in raw.split(b'\n') if line.strip()]
    if not docs:
        raise ValueError(f'{rel_path}: no documents')
    return docs


def _manifest() -> dict[str, dict[str, str]]:
    path = DATA_DIR / 'MANIFEST.json'
    if not path.is_file():
        return {}
    with open(path, 'rb') as f:
        return json.load(f)
