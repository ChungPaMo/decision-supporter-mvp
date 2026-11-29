"""Verify the frozen midterm inputs without generating files or starting the service."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'f874ddeb'
INBOX = Path('modules/file_classifier/samples/inbox')


def verify_inbox():
    listing = subprocess.check_output(['git', 'ls-tree', '-rz', SOURCE, '--', INBOX.as_posix()], cwd=ROOT)
    expected = {}
    for entry in listing.decode('utf-8').split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        _, kind, git_hash = metadata.split()
        path = Path(name)
        if kind != 'blob' or path.parent != INBOX or path.suffix.casefold() != '.xlsx':
            raise ValueError(f'Unexpected source entry: {name}')
        expected[path.name] = git_hash
    actual = {path.name for path in (ROOT / INBOX).iterdir() if path.suffix.casefold() == '.xlsx'}
    if len(expected) != 200 or actual != expected.keys():
        raise ValueError(f'Expected 200 original files. Missing: {sorted(expected.keys() - actual)}. Extra: {sorted(actual - expected.keys())}.')

    fingerprints = {}
    for name, git_hash in expected.items():
        data = (ROOT / INBOX / name).read_bytes()
        header = f'blob {len(data)}\0'.encode('ascii')
        if hashlib.sha1(header + data).hexdigest() != git_hash:
            raise ValueError(f'Original bytes differ from {SOURCE}: {name}')
        fingerprints[name] = hashlib.sha256(data).hexdigest()
    return fingerprints


def verify_support(root):
    manifest = json.loads((ROOT / 'contracts/examples/ingestion_e2e_source_manifest.json').read_text(encoding='utf-8'))
    for name, expected in manifest['files'].items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f'Planning support file differs from its manifest: {name}')
    return len(manifest['files'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--support-dir', type=Path, help='Optional existing CHUNGPAMO-2027 support files')
    parser.add_argument('--sha256', action='append', default=[], metavar='XLSX', help='Show the SHA-256 of a selected original filename')
    args = parser.parse_args()
    try:
        fingerprints = verify_inbox()
        if unknown := set(args.sha256) - fingerprints.keys():
            raise ValueError(f'Not in the frozen inbox: {sorted(unknown)}')
        print(f'Verified {len(fingerprints)} original XLSX files at {SOURCE}')
        if args.support_dir is not None:
            print(f'Verified {verify_support(args.support_dir)} existing planning support files')
        for name in args.sha256:
            print(f'{fingerprints[name]}  {name}')
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
