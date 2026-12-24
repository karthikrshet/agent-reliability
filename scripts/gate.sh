#!/usr/bin/env bash
# Tests an agent in GitHub Actions. Used by action.yml, which describes the settings.
set -uo pipefail

arguments=(test --agent "$AGENT" --trials "${TRIALS:-1}" --threshold "${THRESHOLD:-0.80}")
[[ -n "${BASE_URL:-}" ]] && arguments+=(--base-url "$BASE_URL")
[[ -n "${ENVIRONMENT:-}" ]] && arguments+=(--environment "$ENVIRONMENT")
[[ "${ALLOW_LOCAL:-false}" == "true" ]] && arguments+=(--allow-local)
[[ -n "${SCENARIOS:-}" ]] && arguments+=("$SCENARIOS")

agentlab "${arguments[@]}"
status=$?

# 0 and 1 are results of a run. Everything else means that there was none, so there is no report.
if [[ $status -le 1 ]]; then
  report="${RUNNER_TEMP:-.}/agent-reliability-report"
  mkdir -p "$report"
  agentlab report --format html --output "$report/report.html" &&
    agentlab report --format sarif --output "$report/report.sarif" &&
    echo "report=$report" >> "${GITHUB_OUTPUT:-/dev/null}"
fi
exit $status
