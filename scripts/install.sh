#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
TARGET_DIR="${HOME}/.gemini/config/plugins/omni-mail"

echo "Installing OmniMail Antigravity plugin to ${TARGET_DIR} ..."
mkdir -p "${TARGET_DIR}"

# Copy clean plugin files only (never copy .git, local secrets, or caches)
rm -rf "${TARGET_DIR}/src" "${TARGET_DIR}/skills" "${TARGET_DIR}/rules" "${TARGET_DIR}/assets"
cp "${REPO_DIR}/plugin.json" "${TARGET_DIR}/plugin.json"
cp "${REPO_DIR}/mcp_config.json" "${TARGET_DIR}/mcp_config.json"
cp "${REPO_DIR}/README.md" "${TARGET_DIR}/README.md"
cp "${REPO_DIR}/LICENSE" "${TARGET_DIR}/LICENSE"
cp -R "${REPO_DIR}/assets" "${TARGET_DIR}/assets"
cp -R "${REPO_DIR}/skills" "${TARGET_DIR}/skills"
cp -R "${REPO_DIR}/rules" "${TARGET_DIR}/rules"
cp -R "${REPO_DIR}/src" "${TARGET_DIR}/src"

find "${TARGET_DIR}" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
chmod +x "${TARGET_DIR}/src/omni_mail/mcp_server.py" "${TARGET_DIR}/src/omni_mail/cli.py"

echo "Installed successfully!"
if command -v agy >/dev/null 2>&1; then
  echo "Validating installed plugin with 'agy plugin validate --strict'..."
  agy plugin validate --strict "${TARGET_DIR}"
fi
