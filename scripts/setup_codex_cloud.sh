#!/usr/bin/env bash
# Development/smoke setup only. Never starts DRAGON, services, or scheduling.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [[ "$(uname -s)" != Linux ]]; then
  echo 'This setup requires a Debian/Ubuntu Linux cloud workspace.' >&2
  exit 2
fi
python_bin="${DRAGON_SETUP_PYTHON:-python3.12}"
"$python_bin" -c 'import sys; assert sys.version_info[:2] == (3, 12), "Select Python 3.12"'

# System changes use existing authority only. Non-root sudo is opt-in and
# noninteractive; absence of sudo is harmless when capabilities already exist.
install_packages() {
  local packages=("$@")
  local manager=() elevate=() options=()
  if [[ -x /usr/local/bin/cloud-agent-packages ]]; then
    manager=(/usr/local/bin/cloud-agent-packages)
  elif command -v apt-get >/dev/null 2>&1; then
    manager=(apt-get)
    options=(-y --no-install-recommends)
  else
    echo "Missing mandatory capabilities; no supported package manager: ${packages[*]}" >&2
    return 1
  fi
  if [[ "$EUID" -ne 0 ]]; then
    if [[ "${DRAGON_SETUP_ALLOW_SUDO:-0}" != 1 ]] || ! command -v sudo >/dev/null 2>&1; then
      echo "Missing mandatory capabilities; no authorized installation privileges: ${packages[*]}. Ask the environment administrator to provision these packages, or explicitly enable permitted sudo with DRAGON_SETUP_ALLOW_SUDO=1." >&2
      return 1
    fi
    elevate=(sudo -n)
  fi
  "${elevate[@]}" "${manager[@]}" update
  "${elevate[@]}" "${manager[@]}" install "${options[@]}" "${packages[@]}"
}

# Keep the task's language environment local; never mutate the system Python.
if ! "$python_bin" -c 'import venv, ensurepip'; then
  install_packages python3-venv
fi
mkdir -p tools/cloud-setup tools/downloads
if [[ ! -x tools/cloud-venv/bin/python ]]; then
  "$python_bin" -m venv tools/cloud-venv
fi
python=tools/cloud-venv/bin/python
"$python" -c 'import sys; assert sys.version_info[:2] == (3, 12), "Existing cloud-venv requires Python 3.12"'
# pip reuses satisfied pins; every invocation enforces unchanged exact versions.
"$python" -m pip install -r requirements-cloud.txt
"$python" -m pip check

missing_output=$("$python" scripts/cloud_system_capabilities.py)
if [[ -n "$missing_output" ]]; then
  mapfile -t missing_packages <<< "$missing_output"
  install_packages "${missing_packages[@]}"
  missing_output=$("$python" scripts/cloud_system_capabilities.py)
  if [[ -n "$missing_output" ]]; then
    echo "Mandatory capabilities still missing after installation: $missing_output" >&2
    exit 1
  fi
fi

# Official release digest from GitHub's w3c/epubcheck v5.3.0 asset metadata.
# Keep the entire distribution: epubcheck.jar requires its adjacent lib/ JARs.
archive=tools/downloads/epubcheck-5.3.0.zip
if [[ ! -f "$archive" ]]; then
  curl --fail --location --retry 2 --connect-timeout 15 --max-time 180 \
    https://github.com/w3c/epubcheck/releases/download/v5.3.0/epubcheck-5.3.0.zip \
    -o "$archive"
fi
printf '%s  %s\n' \
  6c07e68584b2e2ce2f89fe06e1246dfead3eb36b46b340e7d93524f29dcff6c5 \
  "$archive" | sha256sum --check --strict
unzip -q -o "$archive" -d tools
tools/cloud-venv/bin/python -c \
  'from pathlib import Path; from dragon.epubcheck import epubcheck_version; print(epubcheck_version(Path.cwd()))'

tools/cloud-venv/bin/python -m pip freeze > tools/cloud-setup/python-freeze.txt
if command -v dpkg-query >/dev/null 2>&1; then
  dpkg-query -W > tools/cloud-setup/os-packages.txt
fi
java -version 2> tools/cloud-setup/java-version.txt
fc-list > tools/cloud-setup/fonts.txt
git rev-parse HEAD > tools/cloud-setup/source-head.txt
tools/cloud-venv/bin/python scripts/verify_codex_cloud_setup.py > tools/cloud-setup/verifier.json
cat tools/cloud-setup/verifier.json
echo 'Setup finished. Use tools/cloud-venv/bin/python; activation does not persist between cloud commands.'
echo 'Dependency verifier passed; report: tools/cloud-setup/verifier.json'
echo 'Production remains BLOCKED. No provider, service, edition, or schedule was started.'
