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

elevate=()
if [[ "$EUID" -ne 0 ]]; then elevate=(sudo -n); fi
package_manager=(apt-get)
if [[ -x /usr/local/bin/cloud-agent-packages ]]; then
  package_manager=(/usr/local/bin/cloud-agent-packages)
fi
"${elevate[@]}" "${package_manager[@]}" update
# Reuses the native rendering packages in .github/workflows/test.yml, adding
# Arabic families, the existing EPUBCheck gate and portable PDF inspection.
package_options=()
if [[ "${package_manager[0]}" == apt-get ]]; then
  package_options=(-y --no-install-recommends)
fi
"${elevate[@]}" "${package_manager[@]}" install "${package_options[@]}" \
  ca-certificates curl unzip git python3-venv fontconfig default-jre-headless poppler-utils \
  libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
  fonts-dejavu-core fonts-liberation fonts-noto-core fonts-hosny-amiri
fc-cache -f

mkdir -p tools/cloud-setup tools/downloads
"$python_bin" -m venv tools/cloud-venv
tools/cloud-venv/bin/python -m pip install -r requirements-cloud.txt
tools/cloud-venv/bin/python -m pip check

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
dpkg-query -W > tools/cloud-setup/os-packages.txt
java -version 2> tools/cloud-setup/java-version.txt
fc-list > tools/cloud-setup/fonts.txt
git rev-parse HEAD > tools/cloud-setup/source-head.txt
echo 'Setup finished. Use tools/cloud-venv/bin/python; activation does not persist between cloud commands.'
echo 'Next: tools/cloud-venv/bin/python scripts/verify_codex_cloud_setup.py'
echo 'Production remains BLOCKED. No provider, service, edition, or schedule was started.'
