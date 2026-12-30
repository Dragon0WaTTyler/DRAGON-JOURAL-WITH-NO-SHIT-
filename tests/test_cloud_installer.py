"""Exercise the actual installer control flow with isolated command doubles.

The fixture models authority; it never invokes a real package manager or sudo.
Real native capability detection and setup are also exercised in Cloud smoke.
"""
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def installer(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    source = (ROOT / "scripts/setup_codex_cloud.sh").read_text()
    windows = os.name == "nt"
    bash = Path(shutil.which("git")).parents[1] / "usr/bin/bash.exe" if windows else Path("/bin/bash")

    def link(path, target):
        if windows:
            shutil.copyfile(target, path)
        else:
            path.symlink_to(target)

    # Model root/non-root and helper availability without changing host authority.
    source = source.replace('$EUID', '${TEST_EUID}')
    source = source.replace('/usr/local/bin/cloud-agent-packages', (tmp_path / 'bin/helper').as_posix())
    (scripts / "setup_codex_cloud.sh").write_text(source, newline="\n")
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name in ("uname", "dirname", "mkdir", "cat"):
        if windows:
            command = "echo Linux" if name == "uname" else f'/usr/bin/{name} "$@"'
            (binaries / name).write_text(f"#!/bin/bash\n{command}\n", newline="\n")
        else:
            (binaries / name).symlink_to(shutil.which(name))
    double = binaries / "double"
    double.write_text('''#!/bin/bash
name="${0##*/}"
echo "$name $*" >> "$TEST_LOG"
if [[ "$name" == python ]]; then
  step=python
  case "$*" in
    *"pip install"*) step=pip-install ;;
    *"pip check"*) step=pip-check ;;
    *cloud_system_capabilities.py*)
      step=probe
      if [[ -n "$TEST_MISSING" && ! -e "$TEST_INSTALLED" ]]; then
        echo "$TEST_MISSING"
      fi ;;
    *verify_codex_cloud_setup.py*) step=verifier; echo '{"status":"PASS"}' ;;
    *epubcheck_version*) step=epubcheck ;;
  esac
  [[ "$TEST_FAIL" != "$step" ]] || exit 23
elif [[ "$name" == apt-get || "$name" == helper ]]; then
  [[ "$TEST_FAIL" != "$1" ]] || exit 23
  if [[ "$1" == install && "$TEST_NO_EFFECT" != 1 ]]; then
    /usr/bin/touch "$TEST_INSTALLED"
  fi
elif [[ "$name" == sudo ]]; then
  [[ "$TEST_FAIL" != sudo ]] || exit 23
  shift
  exec "$@"
else
  [[ "$TEST_FAIL" != "$name" ]] || exit 23
fi
exit 0
''', newline="\n")
    double.chmod(0o755)
    for name in ("python", "apt-get", "curl", "unzip", "sha256sum", "java", "fc-list", "git"):
        link(binaries / name, double)
    venv = tmp_path / "tools/cloud-venv/bin"
    venv.mkdir(parents=True)
    link(venv / "python", binaries / "python")
    env = dict(os.environ, PATH=str(binaries), DRAGON_SETUP_PYTHON=str(binaries / "python"),
               TEST_EUID="1000", TEST_LOG=str(tmp_path / "commands"),
               TEST_MISSING="", TEST_INSTALLED=str(tmp_path / "installed"),
               TEST_FAIL="", TEST_NO_EFFECT="0", DRAGON_SETUP_ALLOW_SUDO="0")
    env.pop("DRAGON_EPUBCHECK_JAR", None)

    def run(**updates):
        process_env = dict(env, **updates)
        command = [str(bash), (scripts / "setup_codex_cloud.sh").as_posix()]
        if windows:
            # Keep package-manager doubles isolated inside Git Bash as on Linux.
            for key in ("DRAGON_SETUP_PYTHON", "TEST_LOG", "TEST_INSTALLED"):
                process_env[key] = Path(process_env[key]).as_posix()
            process_env["PATH"] = os.environ["PATH"]
            command = [str(bash), "--noprofile", "--norc", "-c",
                       'export PATH="$(/usr/bin/cygpath -u "$1")"; exec /bin/bash "$2"',
                       "fixture", binaries.as_posix(), command[1]]
        result = subprocess.run(command, env=process_env, text=True, capture_output=True)
        log = (tmp_path / "commands").read_text()
        return result, log
    return run, binaries, double, link


def test_without_sudo_reuses_compatible_capabilities_twice(installer):
    run, _, _, _ = installer
    for _ in range(2):
        result, log = run()
        assert result.returncode == 0, result.stderr
        assert 'apt-get ' not in log
        assert 'sudo ' not in log
    assert log.count('python scripts/verify_codex_cloud_setup.py') == 2
    assert log.count('python -m pip check') == 2
    assert log.count('sha256sum --check --strict') == 2


def test_missing_capability_without_privileges_is_explicit(installer):
    run, _, _, _ = installer
    result, log = run(TEST_MISSING="poppler-utils")
    assert result.returncode != 0
    assert 'no authorized installation privileges: poppler-utils' in result.stderr
    assert 'apt-get update' not in log
    assert 'verifier' not in log


@pytest.mark.parametrize('authority', ['root', 'sudo', 'helper'])
def test_authorized_installation_and_reprobe(installer, authority):
    run, binaries, double, link = installer
    updates = dict(TEST_MISSING="poppler-utils")
    if authority == 'root':
        updates['TEST_EUID'] = '0'
    else:
        link(binaries / 'sudo', double)
        updates['DRAGON_SETUP_ALLOW_SUDO'] = '1'
    if authority == 'helper':
        link(binaries / 'helper', double)
    result, log = run(**updates)
    assert result.returncode == 0, result.stderr
    manager = 'helper' if authority == 'helper' else 'apt-get'
    assert f'{manager} update' in log
    assert f'{manager} install' in log
    assert 'poppler-utils' in log
    assert 'fonts-hosny-amiri' not in log
    assert log.count('python scripts/cloud_system_capabilities.py') == 2
    # The next execution detects the installed capability and performs no update.
    result, new_log = run(**updates)
    assert result.returncode == 0
    assert new_log.splitlines().count(f'{manager} update') == 1


def test_sudo_requires_explicit_opt_in(installer):
    run, binaries, double, link = installer
    link(binaries / 'sudo', double)
    result, log = run(TEST_MISSING='fontconfig')
    assert result.returncode != 0
    assert 'sudo ' not in log


@pytest.mark.parametrize('failure', ['pip-install', 'pip-check', 'probe', 'curl',
                                    'sha256sum', 'unzip', 'epubcheck', 'verifier'])
def test_dependency_and_verifier_failures_propagate(installer, failure):
    run, _, _, _ = installer
    result, _ = run(TEST_FAIL=failure)
    assert result.returncode == 23, result.stdout + result.stderr
    assert 'Setup finished' not in result.stdout


@pytest.mark.parametrize('failure', ['sudo', 'update', 'install'])
def test_privileged_failure_propagates(installer, failure):
    run, binaries, double, link = installer
    link(binaries / 'sudo', double)
    result, _ = run(TEST_MISSING='poppler-utils', DRAGON_SETUP_ALLOW_SUDO='1', TEST_FAIL=failure)
    assert result.returncode == 23
    assert 'Setup finished' not in result.stdout


def test_installation_success_without_capability_is_rejected(installer):
    run, _, _, _ = installer
    result, log = run(TEST_EUID='0', TEST_MISSING='poppler-utils', TEST_NO_EFFECT='1')
    assert result.returncode != 0
    assert 'still missing after installation: poppler-utils' in result.stderr
    assert 'python scripts/verify_codex_cloud_setup.py' not in log


@pytest.fixture
def capability_probe(monkeypatch):
    import runpy
    import dragon.preflight
    import dragon.publication
    import ctypes
    import ctypes.util

    monkeypatch.setattr(shutil, "which", lambda name: f"/fake/{name}")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(ctypes.util, "find_library", lambda name: name)

    class Library:
        def pango_version(self):
            return 15603

    monkeypatch.setattr(ctypes, "CDLL", lambda path: Library())
    # Noto is sufficient; Amiri is deliberately absent.
    monkeypatch.setattr(dragon.preflight, "_font_available", lambda families: "NotoNaskhArabic.ttf")
    monkeypatch.setattr(dragon.publication, "_font_path", lambda: Path("DejaVuSans.ttf"))
    return runpy.run_path(str(ROOT / "scripts/cloud_system_capabilities.py"))["missing_packages"]


def test_probe_accepts_existing_capabilities_without_amiri(capability_probe):
    assert capability_probe() == []


def test_probe_reports_missing_commands_libraries_and_fonts(capability_probe, monkeypatch):
    import ctypes
    import ctypes.util
    import dragon.preflight
    import dragon.publication

    monkeypatch.setattr(shutil, "which", lambda name: None if name == "java" else f"/fake/{name}")
    monkeypatch.setattr(ctypes.util, "find_library", lambda name: None if name == "harfbuzz-subset" else name)
    monkeypatch.setattr(dragon.publication, "_font_path", lambda: None)

    def no_fonts(families):
        raise RuntimeError("configured font missing")

    monkeypatch.setattr(dragon.preflight, "_font_available", no_fonts)
    assert capability_probe() == ["default-jre-headless", "libharfbuzz-subset0",
                                  "fonts-noto-core", "fonts-dejavu-core"]


def test_probe_rejects_old_pango(capability_probe, monkeypatch):
    import ctypes

    class OldLibrary:
        def pango_version(self):
            return 14200

    monkeypatch.setattr(ctypes, "CDLL", lambda path: OldLibrary())
    assert capability_probe() == ["libpango-1.0-0"]
