#!/bin/bash
exec python3 "$(dirname "$0")/validate_cluster.py" --flux "$@"
