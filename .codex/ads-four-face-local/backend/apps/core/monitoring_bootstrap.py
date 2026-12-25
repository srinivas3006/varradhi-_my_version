"""Executed before importing prometheus_client; only opt-in Compose uses this."""
import os
import sys
from pathlib import Path


def prepare_directory(path):
    directory = Path(path)
    allowed = {'/var/run/incite-metrics/backend', '/var/run/incite-metrics/worker'}
    if str(directory.resolve()) not in allowed:
        raise ValueError('Unexpected multiprocess directory; refusing cleanup.')
    directory.mkdir(parents=True, exist_ok=True)
    for item in directory.glob('*.db'):
        if item.is_file() and not item.is_symlink():
            item.unlink()


def main():
    if len(sys.argv) < 2:
        raise SystemExit('A process command is required.')
    prepare_directory(os.environ['PROMETHEUS_MULTIPROC_DIR'])
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == '__main__':
    main()
