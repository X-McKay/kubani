#!/usr/bin/env python3
"""Compare, copy, generate or check a value in a SOPS-encrypted Secret.

No command here prints a value. Each one says what happened in a word or a
line, and a read that fails is an error, never a result.

    secret_value.py compare <file> <key> <namespace> <secret> [<cluster key>]
    secret_value.py compare-files <file> <key> <second file> [<second key>]
    secret_value.py copy <file> <key> <second file> [<second key>]
    secret_value.py generate <file> <key>
    secret_value.py check <file>

Exit status: 0 for match, copied, set, or no empty value. 1 for differ, or
an empty value found by check. 2 when something could not be read or
written; nothing is changed in that case.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hmac
import json
import os
import secrets
import string
import subprocess
import sys
from pathlib import Path

import yaml

SECTIONS = ("stringData", "data")
ALPHABET = string.ascii_letters + string.digits
GENERATED_LENGTH = 40


class Unreadable(Exception):
    """A value could not be read or written. Carries no value."""


def age_key() -> str:
    """The path to the private key. The file is passed to SOPS, never opened."""
    path = os.environ.get("SOPS_AGE_KEY_FILE")
    if not path:
        found = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
        )
        if found.returncode != 0:
            raise Unreadable("not in a git checkout, and SOPS_AGE_KEY_FILE is not set")
        path = str(Path(found.stdout.strip()).parent / "age.key")
    if not Path(path).is_file():
        raise Unreadable(f"no age key at {path}; set SOPS_AGE_KEY_FILE to its path")
    return path


def sops(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, SOPS_AGE_KEY_FILE=age_key())
    return subprocess.run(["sops", *args], capture_output=True, env=env)


def keys_of(file: str) -> dict[str, str]:
    """Each key in the Secret and the section it is under. Names are not encrypted."""
    try:
        doc = yaml.safe_load(Path(file).read_text())
    except (OSError, yaml.YAMLError) as error:
        raise Unreadable(f"cannot read {file}: {error.__class__.__name__}") from None
    if not isinstance(doc, dict) or doc.get("kind") != "Secret":
        raise Unreadable(f"{file} is not a Secret")
    if "sops" not in doc:
        raise Unreadable(f"{file} is not encrypted")
    found: dict[str, str] = {}
    for section in SECTIONS:
        for key in doc.get(section) or {}:
            found.setdefault(str(key), section)
    return found


def index(section: str, key: str) -> str:
    return f"[{json.dumps(section)}][{json.dumps(key)}]"


def file_value(file: str, key: str) -> bytes:
    """The decrypted value of one key, as the pod will see it."""
    section = keys_of(file).get(key)
    if section is None:
        raise Unreadable(f"{file} has no key {key}")
    result = sops("-d", "--extract", index(section, key), file)
    if result.returncode != 0:
        raise Unreadable(
            f"SOPS could not decrypt {key} in {file}; "
            f"`sops -d {file} > /dev/null` shows why"
        )
    if section == "data":
        try:
            return base64.b64decode(result.stdout, validate=False)
        except binascii.Error:
            raise Unreadable(
                f"{key} in {file} is under data and is not base64"
            ) from None
    return result.stdout


def cluster_value(namespace: str, name: str, key: str) -> bytes:
    env = dict(os.environ)
    env.setdefault("KUBECONFIG", "/home/al/.kube/config")
    result = subprocess.run(
        ["kubectl", "get", "secret", name, "-n", namespace, "-o", "json"],
        capture_output=True,
        env=env,
    )
    if result.returncode != 0:
        reason = result.stderr.decode(errors="replace").strip().splitlines()[-1:]
        raise Unreadable(
            f"kubectl could not read secret {namespace}/{name}: {' '.join(reason)}"
        )
    try:
        data = json.loads(result.stdout).get("data") or {}
    except json.JSONDecodeError:
        raise Unreadable(f"kubectl returned no Secret for {namespace}/{name}") from None
    if key not in data:
        raise Unreadable(f"secret {namespace}/{name} has no key {key}")
    return base64.b64decode(data[key])


def set_value(file: str, key: str, value: bytes) -> None:
    """Write one key. The caller has already checked the value."""
    present = keys_of(file)
    section = present.get(key) or next(iter(present.values()), "stringData")
    if section == "data":
        text = base64.b64encode(value).decode()
    else:
        try:
            text = value.decode()
        except UnicodeDecodeError:
            raise Unreadable(f"the value is not text, and {file} holds text") from None
    result = sops("set", file, index(section, key), json.dumps(text))
    if result.returncode != 0:
        raise Unreadable(f"SOPS could not write {key} in {file}; the file is unchanged")


def verdict(left: bytes, right: bytes) -> int:
    same = hmac.compare_digest(left, right)
    print("match" if same else "differ")
    return 0 if same else 1


def compare(args: argparse.Namespace) -> int:
    return verdict(
        file_value(args.file, args.key),
        cluster_value(args.namespace, args.secret, args.cluster_key or args.key),
    )


def compare_files(args: argparse.Namespace) -> int:
    return verdict(
        file_value(args.file, args.key),
        file_value(args.second_file, args.second_key or args.key),
    )


def copy(args: argparse.Namespace) -> int:
    second_key = args.second_key or args.key
    value = file_value(args.file, args.key)
    if not value:
        raise Unreadable(f"{args.key} in {args.file} is empty; nothing was written")
    set_value(args.second_file, second_key, value)
    if not hmac.compare_digest(file_value(args.second_file, second_key), value):
        raise Unreadable(
            f"{second_key} in {args.second_file} does not read back the same"
        )
    print(
        f"copied: {second_key} in {args.second_file} matches {args.key} in {args.file}"
    )
    return 0


def generate(args: argparse.Namespace) -> int:
    value = "".join(secrets.choice(ALPHABET) for _ in range(GENERATED_LENGTH)).encode()
    set_value(args.file, args.key, value)
    if not hmac.compare_digest(file_value(args.file, args.key), value):
        raise Unreadable(f"{args.key} in {args.file} does not read back the same")
    print(f"set: {args.key} in {args.file} is a new {GENERATED_LENGTH}-character value")
    return 0


def check(args: argparse.Namespace) -> int:
    present = keys_of(args.file)
    if not present:
        raise Unreadable(f"{args.file} has no keys under stringData or data")
    empty = 0
    for key in present:
        if file_value(args.file, key):
            print(f"{key}: set")
        else:
            print(f"{key}: EMPTY")
            empty += 1
    return 1 if empty else 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = top.add_subparsers(dest="command", required=True)

    one = commands.add_parser(
        "compare", help="a file's key against the cluster's Secret"
    )
    one.add_argument("file")
    one.add_argument("key")
    one.add_argument("namespace")
    one.add_argument("secret")
    one.add_argument("cluster_key", nargs="?")
    one.set_defaults(run=compare)

    for name, run, text in (
        ("compare-files", compare_files, "a key in one file against a key in another"),
        ("copy", copy, "set a key in the second file from a key in the first"),
    ):
        two = commands.add_parser(name, help=text)
        two.add_argument("file")
        two.add_argument("key")
        two.add_argument("second_file")
        two.add_argument("second_key", nargs="?")
        two.set_defaults(run=run)

    new = commands.add_parser("generate", help="set a key to a new random value")
    new.add_argument("file")
    new.add_argument("key")
    new.set_defaults(run=generate)

    every = commands.add_parser("check", help="every key decrypts and none is empty")
    every.add_argument("file")
    every.set_defaults(run=check)
    return top


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except Unreadable as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
