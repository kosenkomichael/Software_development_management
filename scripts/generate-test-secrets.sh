#!/usr/bin/env bash
set -euo pipefail

generate_secret() {
  local name="$1"
  local value
  value="$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n')"
  printf '::add-mask::%s\n' "$value"
  printf '%s=%s\n' "$name" "$value" >> "$GITHUB_ENV"
}

generate_secret SECRET_KEY
generate_secret POSTGRES_PASSWORD
generate_secret MINIO_ACCESS_KEY
generate_secret MINIO_SECRET_KEY
generate_secret LLM_API_KEY
generate_secret GRAFANA_PASSWORD
