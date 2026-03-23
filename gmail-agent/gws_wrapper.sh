#!/usr/bin/env bash
set -euo pipefail

unset NODE_OPTIONS
export GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file
export GOOGLE_WORKSPACE_CLI_CONFIG_DIR="${GOOGLE_WORKSPACE_CLI_CONFIG_DIR:-$HOME/.config/gws}"

exec /scratch/zdp8uu/miniconda3/bin/node \
  /scratch/zdp8uu/miniconda3/lib/node_modules/@googleworkspace/cli/run-gws.js \
  "$@"
