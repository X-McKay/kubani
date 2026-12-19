#!/bin/bash
# PostToolUse hook for Write and Edit: format Python, check YAML and JSON
# syntax, and flag an unencrypted Kubernetes Secret in the file just written.
#
# The edit has already happened, so this never blocks. A finding is written to
# stderr with exit 2, which is how a PostToolUse hook reaches Claude; anything
# printed with exit 0 is never shown to it.

set -uo pipefail

# GNU `timeout` is absent on macOS; fall back to running the command directly.
with_timeout() {
    if command -v timeout >/dev/null 2>&1; then timeout "$@"; else shift; "$@"; fi
}
INPUT=$(with_timeout 2s cat 2>/dev/null || echo '{}')

FILE=$(printf '%s' "$INPUT" | python3 -c "
import sys, json
try:
    ti = json.load(sys.stdin).get('tool_input', {})
    print(ti.get('file_path', ti.get('path', '')))
except Exception:
    print('')
" 2>/dev/null)

[ -n "$FILE" ] && [ -f "$FILE" ] || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel 2>/dev/null)}"
SCANNER="$PROJECT_DIR/infrastructure/scripts/pre-commit/check-plaintext-secrets.py"
FINDINGS=""

note() { FINDINGS+="$1"$'\n'; }

# The project interpreter has PyYAML; the system python3 may not.
project_python() {
    (cd "$PROJECT_DIR" && with_timeout 20s uv run --quiet python "$@")
}

case "$FILE" in
    *.py)
        if command -v ruff >/dev/null 2>&1; then
            ruff format --quiet "$FILE" 2>/dev/null || true
            ruff check --quiet --fix "$FILE" 2>/dev/null || true
        fi
        ;;
    *.yaml | *.yml)
        command -v uv >/dev/null 2>&1 && [ -n "$PROJECT_DIR" ] || exit 0
        # compose_all checks syntax only: multi-document files and custom tags
        # (such as !vault) are valid and must not be reported.
        if ! ERR=$(project_python -c '
import sys, yaml
with open(sys.argv[1]) as f:
    for _ in yaml.compose_all(f):
        pass
' "$FILE" 2>&1); then
            note "YAML syntax error in $FILE: $(printf '%s' "$ERR" | tail -n 3 | tr '\n' ' ')"
        elif [ -f "$SCANNER" ] && grep -qE '^kind:[[:space:]]*Secret' "$FILE"; then
            # Only files that declare a Secret: the scanner reports a file it
            # cannot construct (custom tags) as a finding.
            OUT=$(project_python "$SCANNER" "$FILE" 2>&1)
            [ $? -eq 1 ] && note "$OUT"
        fi
        ;;
    *.json)
        if ! ERR=$(python3 -c 'import json, sys; json.load(open(sys.argv[1]))' "$FILE" 2>&1); then
            note "JSON syntax error in $FILE: $(printf '%s' "$ERR" | tail -n 1)"
        fi
        ;;
esac

if [ -n "$FINDINGS" ]; then
    printf '%s' "$FINDINGS" >&2
    exit 2
fi
exit 0
