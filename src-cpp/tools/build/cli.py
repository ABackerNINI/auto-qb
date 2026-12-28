#!/usr/bin/env python3
"""Shared argv splitting for cpp build tools that forward passthrough options.

`commands run` consumes up to two leading `--` separators (argparse REMAINDER
plus `_extra` leading-strip), so a task script can receive passthrough options
such as `--target foo` with no leading `--`. argparse's `nargs=REMAINDER`
cannot capture option-like tokens at the start of argv and fails with
`unrecognized arguments`. Split own options from passthrough explicitly.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence

_NEGATIVE_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")


def _option_sets(parser: argparse.ArgumentParser) -> tuple[set[str], set[str]]:
    flags: set[str] = set(parser._option_string_actions)
    value_flags: set[str] = set()
    for action in parser._actions:
        if action.nargs != 0:
            value_flags.update(action.option_strings)
    return flags, value_flags


def _resolve_flag(parser: argparse.ArgumentParser, name: str, flags: set[str]) -> str | None:
    if name in flags:
        return name
    if parser.allow_abbrev and name.startswith("--"):
        matches = [opt for opt in flags if opt.startswith(name)]
        if len(matches) == 1:
            return matches[0]
    return None


def _looks_like_option(tok: str) -> bool:
    return tok == "--" or (tok.startswith("-") and not _NEGATIVE_NUMBER.fullmatch(tok))


def split_passthrough(parser: argparse.ArgumentParser, argv: Sequence[str]) -> tuple[list[str], list[str]]:
    """Split argv into (own_args, passthrough_args) at the first separator or foreign option.

    Own options must come before the separator / first passthrough token. A `--`
    separator ends own parsing; everything after it is forwarded verbatim.
    """
    flags, value_flags = _option_sets(parser)
    own: list[str] = []
    i = 0
    n = len(argv)
    while i < n:
        tok = argv[i]
        if tok == "--":
            return own, list(argv[i + 1:])
        name = tok.split("=", 1)[0] if "=" in tok else tok
        resolved = _resolve_flag(parser, name, flags)
        if resolved is None:
            return own, list(argv[i:])
        own.append(tok)
        if resolved in value_flags and "=" not in tok and i + 1 < n and not _looks_like_option(argv[i + 1]):
            i += 1
            own.append(argv[i])
        i += 1
    return own, []


def parse_with_passthrough(
    parser: argparse.ArgumentParser,
    argv: Sequence[str] | None = None,
) -> tuple[argparse.Namespace, list[str]]:
    """Parse own options with `parser` and return (args, passthrough) verbatim."""
    raw = list(sys.argv[1:] if argv is None else argv)
    own, extra = split_passthrough(parser, raw)
    # The commands engine consumes at most two leading separators; strip only
    # that many leftover separators, so anything explicitly after them survives.
    for _ in range(2):
        if extra and extra[0] == "--":
            extra = extra[1:]
    return parser.parse_args(own), extra
