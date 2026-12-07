"""Owns the local Ollama runtime for the lifetime of the desktop app.

OpenCoeus starts the headless Ollama server when it starts and stops it when
OpenCoeus closes. A runtime that is already listening (started by the user or
another app) is reused and never stopped.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request

from app.core.config import validate_loopback_url
from app.core.exceptions import ConfigurationError
from app.core.logging_config import get_logger

logger = get_logger(__name__)

# Only applied when OpenCoeus launches the server itself. A server the user
# already runs (for example the tray app) keeps its own environment.
_GPU_ENV = {
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_NUM_PARALLEL": "2",
    "OLLAMA_MAX_LOADED_MODELS": "2",
    "OLLAMA_KEEP_ALIVE": "-1",
}


def _launch_command() -> list[str] | None:
    if os.name == "nt":
        # Use ``os.path`` rather than ``Path`` here.  It keeps this lookup
        # independent of pathlib's host-specific path class and is equally
        # valid for native Windows execution.
        exe = os.path.join(
            os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe"
        )
        if os.path.isfile(exe):
            return [exe, "serve"]
    cli = shutil.which("ollama")
    return [cli, "serve"] if cli else None


class LocalRuntime:
    """Starts one Ollama runtime process and stops its process tree."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        *,
        startup_seconds: float = 15.0,
    ) -> None:
        problem = validate_loopback_url(base_url)
        if problem:
            raise ConfigurationError(problem)
        self.base_url = base_url.rstrip("/")
        self.startup_seconds = startup_seconds
        self.process: subprocess.Popen[bytes] | None = None
        self._stopped = False
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()

    def _reachable(self) -> bool:
        try:
            with urllib.request.urlopen(  # noqa: S310 - localhost only
                f"{self.base_url}/api/tags", timeout=2
            ):
                return True
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def start(self) -> bool:
        """Ensure the runtime answers; return True only if we started it."""

        with self._start_lock:
            with self._lock:
                if self._stopped:
                    return False
            if self._reachable():
                return False
            command = _launch_command()
            if command is None:
                logger.info("Local language model runtime not installed; using templates.")
                return False
            kwargs: dict[str, object] = {
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
                "env": {**os.environ, **_GPU_ENV},
            }
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            else:
                kwargs["start_new_session"] = True
            try:
                process = subprocess.Popen(command, **kwargs)  # type: ignore[arg-type]
            except OSError as exc:
                logger.warning("Could not start the local language model runtime: %s", exc)
                return False
            with self._lock:
                self.process = process
                stopped = self._stopped
            if stopped:
                self.stop()
                return False

            deadline = time.monotonic() + self.startup_seconds
            while time.monotonic() < deadline:
                if self._reachable():
                    logger.info("Local language model runtime started (%s).", self.base_url)
                    return True
                with self._lock:
                    current = self.process
                    stopped = self._stopped
                if stopped:
                    self.stop()
                    return False
                if current is None or current.poll() is not None:
                    break
                time.sleep(0.2)
            logger.warning("Local language model runtime did not answer within startup time.")
            self.stop()
            return False

    def ensure_started(self) -> bool:
        """Return True when the server answers, starting it once if needed."""

        if self._reachable():
            return True
        self.start()
        return self._reachable()

    def stop(self) -> None:
        """Stop the runtime we started; leave a foreign server alone."""

        with self._lock:
            self._stopped = True
            process = self.process
            self.process = None
        if process is None:
            return
        if os.name == "nt":
            if process.poll() is not None:
                return
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
            return
        if process.poll() is not None:
            return
        if not self._signal_group(process, signal.SIGTERM):
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            if not self._signal_group(process, signal.SIGKILL):
                process.kill()
            process.wait(timeout=5)

    @staticmethod
    def _signal_group(process: subprocess.Popen[bytes], sig: int) -> bool:
        try:
            os.killpg(process.pid, sig)
        except OSError:
            return False
        return True


__all__ = ["LocalRuntime"]
