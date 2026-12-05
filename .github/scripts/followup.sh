#!/usr/bin/env bash
# Retries a failed collection on a fresh runner (bounded) and reports the
# exhausted cycle by issue. The issue body carries only closed-vocabulary
# kinds and the run link, never untrusted text.
set -euo pipefail

TITLE='Coleta automática falhou'
ATTEMPT="${ATTEMPT:-1}"
MAX_ATTEMPTS="${MAX_ATTEMPTS:-3}"

[[ "$ATTEMPT" =~ ^[1-9][0-9]*$ ]] || { echo "::error::ATTEMPT must be a positive integer." >&2; exit 1; }
[[ "$MAX_ATTEMPTS" =~ ^[1-9][0-9]*$ ]] || { echo "::error::MAX_ATTEMPTS must be a positive integer." >&2; exit 1; }

kind_or_none() {
  case "$1" in
    ''|http_[0-9][0-9][0-9]|timeout|refused|reset|dns|tls|network|invalid) printf '%s' "${1:-none}" ;;
    *) printf 'invalid' ;;
  esac
}

# An operator cancellation is not a collection failure: do nothing.
[[ "${REFRESH_RESULT:-}" == cancelled ]] && exit 0

failed=false
if [[ "${REFRESH_RESULT:-}" != success || "${PUBLICATION:-}" != complete ]]; then
  failed=true
fi

open_issue() {
  gh issue list --state open --search "in:title \"$TITLE\"" --json number --jq '.[0].number // empty'
}

run_link="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"

if [[ "$failed" == true ]]; then
  if (( ATTEMPT < MAX_ATTEMPTS )); then
    gh workflow run pages.yml --ref main -f "attempt=$((ATTEMPT + 1))"
    exit 0
  fi
  body="Coleta incompleta após $ATTEMPT execuções.
- refresh: ${REFRESH_RESULT:-unknown}
- publicação: ${PUBLICATION:-none}
- national: $(kind_or_none "${NATIONAL_KIND:-}")
- uf: $(kind_or_none "${UF_KIND:-}")

Execução: $run_link"
  number="$(open_issue)"
  if [[ -n "$number" ]]; then
    gh issue comment "$number" --body "$body"
  else
    gh issue create --title "$TITLE" --label needs-triage --body "$body"
  fi
  exit 0
fi

number="$(open_issue)"
if [[ -n "$number" ]]; then
  gh issue comment "$number" --body "Coleta completa restabelecida. Execução: $run_link"
  gh issue close "$number"
fi
