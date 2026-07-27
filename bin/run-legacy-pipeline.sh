#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Usage: $0 CASE_NAME SOURCE_FILE"
  exit 1
fi

CASE_NAME="$1"
SOURCE_FILE="$(realpath "$2")"
ROOT="${DOCUMENT_FOUNDRY_LEGACY_ROOT:-$(pwd)/data/legacy-workspace}"
CASE_ROOT="${ROOT}/workspace/cases/${CASE_NAME}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/legacy/tdw-pipeline"

mkdir -p "${CASE_ROOT}/01_uploaded_records"
cp -p "$SOURCE_FILE" "${CASE_ROOT}/01_uploaded_records/"

cd "$ROOT"
"${SCRIPT_DIR}/003100-process-incoming.sh" "$CASE_NAME"
"${SCRIPT_DIR}/003200-normalize-records.sh" "$CASE_NAME"
"${SCRIPT_DIR}/003300-extract-text.sh" "$CASE_NAME"
"${SCRIPT_DIR}/003400-concatenate-text.sh" "$CASE_NAME"

find "${CASE_ROOT}/03_processing/034_text_concatenated" -type f -print
