#!/usr/bin/env bash
set -euo pipefail
BASE_URL="${DOCUMENT_FOUNDRY_URL:-http://127.0.0.1:3500}"
curl -fsS "${BASE_URL}/health"; printf '\n'
TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT
printf 'Document Foundry smoke test\n\nThis should become Markdown.\n' > "$TMP"
curl -fsS -F "file=@${TMP};filename=smoke-test.txt" "${BASE_URL}/v1/jobs?process=true"
printf '\n'
