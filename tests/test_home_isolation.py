"""The per-test isolation dirs come from one fixed root, not a numbered ``mktemp``
(which lists the whole worker basetemp per call, so its cost grows with test position)."""

from __future__ import annotations

from pathlib import Path

from csage import app_bundle


def test_isolation_dirs_share_one_unnumbered_root(tmp_path_factory):
    root = tmp_path_factory.getbasetemp() / "iso"
    assert Path.home().parent == root
    assert app_bundle.APPLICATIONS_DIR.parent == root
