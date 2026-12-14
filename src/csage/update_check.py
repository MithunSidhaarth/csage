"""Install detection and upgrade advice.

csage is installed from its Git repository and is not published on PyPI, so
nothing here looks a version up or installs one from an index.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


def _detect_install_method() -> str | None:
    """Return 'uv', 'pipx', or None if we can't tell."""
    prefix = Path(sys.prefix)
    parts = tuple(p.lower() for p in prefix.parts)
    pairs = list(zip(parts, parts[1:]))

    if ("uv", "tools") in pairs:
        return "uv"
    if ("pipx", "venvs") in pairs:
        return "pipx"

    # Env-var override: only trust if sys.prefix is actually under it.
    for env_var, name in (("UV_TOOL_DIR", "uv"), ("PIPX_HOME", "pipx")):
        root = os.environ.get(env_var)
        if root:
            try:
                if prefix.is_relative_to(Path(root)):
                    return name
            except (ValueError, OSError):
                pass
    return None


def _installed_version_on_disk() -> str | None:
    """The version csage actually has on disk after an upgrade.

    importlib.metadata resolves the running environment, so it still reports
    the pre-upgrade version from inside this process. A fresh interpreter
    started from sys.executable reads the tool directory uv/pipx rewrote,
    giving an honest after-version for both install methods without parsing
    `uv tool list` / `pipx list` output. Best effort: any failure or timeout
    returns None so a verification hiccup never masks the upgrade's own exit
    status.
    """
    code = (
        "import importlib.metadata as m\n"
        "print(m.version('csage'))"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    version = result.stdout.strip()
    return version or None


def install_identity() -> dict:
    """``{"version", "source"}`` of the csage this process runs.

    ``source`` is the VCS commit for a git install (importlib.metadata's
    ``direct_url.json``), else None. Two builds can share a version string and
    differ only here — anyone installed from a branch, for instance — so a
    "did the build change?" question compares both.
    """
    from importlib import metadata

    from csage import __version__

    source = None
    try:
        raw = metadata.distribution("csage").read_text("direct_url.json")
        if raw:
            source = (json.loads(raw).get("vcs_info") or {}).get("commit_id") or None
    except (OSError, ImportError, ValueError, AttributeError, TypeError):
        source = None  # no metadata, or not the shape pip/uv write: not a git install
    return {"version": __version__, "source": source}


def describe_identity(identity: dict | None) -> str:
    """``1.0.0 (3fec656)`` for a git install, ``1.0.0`` otherwise."""
    if not identity:
        return "unknown"
    source = identity.get("source")
    version = str(identity.get("version") or "unknown")
    return f"{version} ({str(source)[:7]})" if source else version


def _installed_identity_on_disk() -> dict | None:
    """:func:`install_identity` as a fresh interpreter sees it after an upgrade.

    Same reasoning as :func:`_installed_version_on_disk`: this process still
    reports the pre-upgrade build. Best effort, None on any failure.
    """
    code = (
        "import json\n"
        "from csage.update_check import install_identity\n"
        "print(json.dumps(install_identity()))"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        identity = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return None
    return identity if isinstance(identity, dict) else None


def _restart_menubar_if_rebuilt(before: dict) -> None:
    """Restart a RUNNING menu bar service when the upgrade changed the build.

    launchd keeps the old process until something restarts it; until now the
    README asked for a manual kickstart. Only a running service is touched — a
    quit one stays quit, which is the user's choice to keep. "Changed" compares
    version and commit, so a git install that keeps its version string counts.
    Other upgrade routes (``uv tool upgrade`` by hand) are covered by the next
    plain ``csage menubar``, which compares the worker's build stamp.
    """
    from csage.printer import warning

    after = _installed_identity_on_disk()
    if after is None or after == before:
        return
    from csage import launch_agent
    from csage.exceptions import ClaudeSwitchError

    try:
        pid = launch_agent.service_pid()
        if pid is None:
            return
        launch_agent.kickstart(restart=True)
    except (ClaudeSwitchError, OSError) as exc:
        # The upgrade itself succeeded; only the restart did not.
        warning(f"Menu bar not restarted onto the new build: {exc}")
        return
    print(f"Menu bar restarted onto {describe_identity(after)} (was pid {pid}).")


REPO_URL = "https://github.com/MithunSidhaarth/csage"
# The menu bar extra, by repository: csage is not on PyPI, so a bare
# 'csage[menubar]' would not install this program.
MENUBAR_SPEC = f"'csage[menubar] @ git+{REPO_URL}'"


def check_for_update(current_version: str) -> str | None:
    """No automatic update notices."""
    return None


def run_self_upgrade(current_version: str | None = None) -> int:
    """Print how to upgrade; return the exit status."""
    print("Upgrade csage from its repository:")
    print(f"  uv tool install --force --reinstall git+{REPO_URL}")
    print("Close any open csage window first.")
    return 0
