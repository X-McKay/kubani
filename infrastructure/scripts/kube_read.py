"""Bounded, read-only kubectl calls. Never include raw responses in errors."""

import json
import os
import subprocess

os.environ.setdefault("KUBECONFIG", os.path.expanduser("~/.kube/config"))


class ReadError(Exception):
    pass


def kubectl(*args):
    try:
        return subprocess.run(
            ["kubectl", "--request-timeout=15s", *args],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReadError(f"kubectl {args[0]} {args[1]} failed ({type(exc).__name__})") from exc


def items(resource):
    raw = (
        kubectl("get", "--raw", resource)
        if resource.startswith("/")
        else kubectl("get", resource, "-A", "-o", "json")
    )
    try:
        records = json.loads(raw)["items"]
        if not isinstance(records, list) or any(not item["metadata"]["name"] for item in records):
            raise ValueError
        return records
    except (KeyError, ValueError, TypeError) as exc:
        raise ReadError(f"invalid {resource} response") from exc


class Snapshot:
    """One read per resource type in a command, including failed reads."""

    def __init__(self):
        self.cache = {}

    def get(self, resource):
        if resource not in self.cache:
            try:
                self.cache[resource] = items(resource)
            except ReadError as exc:
                self.cache[resource] = exc
        value = self.cache[resource]
        if isinstance(value, ReadError):
            raise value
        return value
