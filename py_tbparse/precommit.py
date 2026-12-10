"""Entry point of the pre-commit hooks (`.pre-commit-hooks.yaml`).

pre-commit calls a hook once with many file names (`entry [args] file1 file2 ...`), but `audit`,
`validate` and `template check` take one file each. This runs the command for every file and
returns the exit code of the files that comes first in `errors.PRECEDENCE` (3, 2, 4, 5, 6, 7, 1, 0): a crash
beats a usage error, a bad input (4) beats a refusal (5), and so on. Before 0.6.0 it returned the numeric
maximum, so a run with a 4 and a 5 gave 5. Which arguments are
files: those ending in `.twb` or `.twbx`; everything else is passed to the
command as an option (`--fail-on warning`).

    python -m py_tbparse.precommit audit --fail-on warning a.twb b.twbx
"""

from __future__ import annotations

import sys

from .errors import ExitCode, UsageError, first_by_precedence
from .cli import main as cli_main

_FILE_SUFFIXES = (".twb", ".twbx")


def _is_file_arg(arg: str) -> bool:
    return arg.lower().endswith(_FILE_SUFFIXES)


def build_argv(command: str, options: list[str], path: str) -> list[str]:
    if command == "audit":
        return ["audit", *options, path]
    if command == "template-check":
        return ["template", "check", *options, path]
    if command == "validate":
        return [path, "validate", *options]
    raise UsageError(f"unknown hook command {command!r}; use audit, validate or template-check")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if not args:
        print("usage: python -m py_tbparse.precommit audit|validate|template-check [options] FILE...", file=sys.stderr)
        return int(ExitCode.USAGE)
    command, rest = args[0], args[1:]
    options = [a for a in rest if not _is_file_arg(a)]
    files = [a for a in rest if _is_file_arg(a)]
    try:
        build_argv(command, [], "x.twb")
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return int(ExitCode.USAGE)
    codes = []
    for path in files:
        try:
            rc = cli_main(build_argv(command, options, path))
        except SystemExit as e:        # argparse: a wrong option
            rc = e.code if isinstance(e.code, int) else int(ExitCode.USAGE)
        codes.append(rc)
    return first_by_precedence(codes)


if __name__ == "__main__":
    raise SystemExit(main())
