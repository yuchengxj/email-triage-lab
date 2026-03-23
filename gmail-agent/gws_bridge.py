#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--command', required=True)
    parser.add_argument('--params')
    parser.add_argument('--body')
    parser.add_argument('parts', nargs='*')
    args = parser.parse_args()

    command = [*shlex.split(args.command), *args.parts]
    if args.params is not None:
        command.extend(['--params', args.params])
    if args.body is not None:
        command.extend(['--json', args.body])

    result = subprocess.run(
        ['bash', '-lc', shlex.join(command)],
        capture_output=True,
        text=True,
        env=os.environ.copy(),
    )

    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())
