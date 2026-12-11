#!/usr/bin/env bash

set -Eeuo pipefail

readonly IMAGE="trufflesecurity/trufflehog:3.99.6"
readonly CONFIG="${GITHUB_WORKSPACE}/trufflehog-config.yaml"
readonly RESULTS="${RUNNER_TEMP}/trufflehog-results.json"

if [[ ! -f "$CONFIG" ]]; then
    echo "::error::TruffleHog config not found: $CONFIG"
    exit 1
fi

echo "Starting TruffleHog scan..."

set +e

docker run --rm \
    -v "${GITHUB_WORKSPACE}:/repo" \
    -w /repo \
    "$IMAGE" \
    git file:///repo \
    --results=verified,unknown,unverified \
    --config=/repo/trufflehog-config.yaml \
    --json \
    > "$RESULTS"

scan_exit_code=$?

set -e

echo "## TruffleHog findings" >> "$GITHUB_STEP_SUMMARY"

if [[ -s "$RESULTS" ]]; then
    jq -r '
        select(.SourceMetadata.Data.Git.file? != null) |
        "- **\(.DetectorName // .DetectorType)**: `\(.SourceMetadata.Data.Git.file):\(.SourceMetadata.Data.Git.line)` (commit: `\(.SourceMetadata.Data.Git.commit)`, verified: `\(.Verified)`) "
    ' "$RESULTS" >> "$GITHUB_STEP_SUMMARY"

    findings_count=$(jq -s 'length' "$RESULTS")
    echo "Findings: $findings_count"
else
    echo "No findings or scanner produced no JSON output." \
        >> "$GITHUB_STEP_SUMMARY"
fi

exit "$scan_exit_code"
