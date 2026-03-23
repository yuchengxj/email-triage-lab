#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GWS_CONFIG_DIR="${HOME}/.config/gws"
PROJECT_SECRET="${ROOT_DIR}/credentials/client_secret.json"
ALT_PROJECT_SECRET="${ROOT_DIR}/client-secret.json"
TARGET_SECRET="${GWS_CONFIG_DIR}/client_secret.json"
GWS_NODE="/scratch/zdp8uu/miniconda3/bin/node"
GWS_ENTRY="/scratch/zdp8uu/miniconda3/lib/node_modules/@googleworkspace/cli/run-gws.js"

mkdir -p "${GWS_CONFIG_DIR}"

if [[ -f "${PROJECT_SECRET}" ]]; then
  cp "${PROJECT_SECRET}" "${TARGET_SECRET}"
  echo "Copied ${PROJECT_SECRET} -> ${TARGET_SECRET}"
elif [[ -f "${ALT_PROJECT_SECRET}" ]]; then
  cp "${ALT_PROJECT_SECRET}" "${TARGET_SECRET}"
  echo "Copied ${ALT_PROJECT_SECRET} -> ${TARGET_SECRET}"
elif [[ ! -f "${TARGET_SECRET}" ]]; then
  echo "Missing OAuth client file."
  echo
  echo "Place your downloaded Google OAuth Desktop App JSON at:"
  echo "  ${PROJECT_SECRET}"
  echo
  echo "Then rerun:"
  echo "  bash ${ROOT_DIR}/setup_gws_auth.sh"
  exit 1
fi

unset NODE_OPTIONS
"${GWS_NODE}" "${GWS_ENTRY}" auth login
