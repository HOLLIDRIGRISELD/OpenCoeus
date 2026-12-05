"""Setup edge cases."""

from __future__ import annotations

import subprocess

from app.services import setup as setup_mod


def test_install_treats_no_upgrade_as_success(monkeypatch) -> None:
    monkeypatch.setattr(setup_mod.shutil, "which", lambda name: "winget.exe")
    def fake_run(*a, **k):
        return subprocess.CompletedProcess(a[0], 0, stdout="No available upgrade found.", stderr="")
    monkeypatch.setattr(setup_mod.subprocess, "run", fake_run)
    # should not raise
    setup_mod._install("UB-Mannheim.TesseractOCR")
