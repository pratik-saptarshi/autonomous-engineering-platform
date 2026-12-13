#!/usr/bin/env bash
set -euo pipefail

ROOT="${PR_REVIEW_LOOP_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
LA_DIR="${HOME}/Library/LaunchAgents"
LOG_DIR="${ROOT}/state/logs"
PYTHON_BIN="$(command -v python3)"
UID_NUM="$(id -u)"
USER_PATH="${HOME}/.local/bin:${HOME}/go/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

LABELS=(
  "com.pr-review-loop.census"
  "com.pr-review-loop.validate"
  "com.pr-review-loop.reconcile"
)

write_plist() {
  local label="$1"
  local script="$2"
  local minute="$3"
  local plist_path="${LA_DIR}/${label}.plist"
  local stdout_log="${LOG_DIR}/${label}.out.log"
  local stderr_log="${LOG_DIR}/${label}.err.log"

  cat > "${plist_path}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${label}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON_BIN}</string>
    <string>-u</string>
    <string>${ROOT}/${script}</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${ROOT}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>${USER_PATH}</string>
    <key>TZ</key>
    <string>America/Chicago</string>
    <key>HOME</key>
    <string>${HOME}</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Minute</key>
    <integer>${minute}</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>${stdout_log}</string>
  <key>StandardErrorPath</key>
  <string>${stderr_log}</string>
  <key>ProcessType</key>
  <string>Background</string>
</dict>
</plist>
EOF
  chmod 644 "${plist_path}"
  plutil -lint "${plist_path}"
}

install_agents() {
  mkdir -p "${LA_DIR}" "${LOG_DIR}"
  chmod 700 "${ROOT}/state" "${LOG_DIR}"

  write_plist "com.pr-review-loop.census" "run_census.py" 7
  write_plist "com.pr-review-loop.validate" "run_validate.py" 12
  write_plist "com.pr-review-loop.reconcile" "run_reconcile.py" 22

  for label in "${LABELS[@]}"; do
    local plist_path="${LA_DIR}/${label}.plist"
    launchctl bootout "gui/${UID_NUM}" "${plist_path}" >/dev/null 2>&1 || true
    launchctl bootstrap "gui/${UID_NUM}" "${plist_path}"
  done
  status_agents
}

uninstall_agents() {
  for label in "${LABELS[@]}"; do
    local plist_path="${LA_DIR}/${label}.plist"
    launchctl bootout "gui/${UID_NUM}" "${plist_path}" >/dev/null 2>&1 || true
    rm -f "${plist_path}"
  done
  echo "Uninstalled Stage 1 LaunchAgents."
}

status_agents() {
  launchctl list | grep -E 'PID|com\.pr-review-loop\.' || true
}

case "${1:-status}" in
  install)
    install_agents
    ;;
  uninstall)
    uninstall_agents
    ;;
  status)
    status_agents
    ;;
  *)
    echo "Usage: $0 {install|uninstall|status}" >&2
    exit 2
    ;;
esac
