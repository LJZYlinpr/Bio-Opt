"""Run the local Codex CLI and retain its raw optimization log."""

import json
import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryFile
import time


class CodexConnectionError(RuntimeError):
    """The CLI could not finish the requested turn."""


class CodexConnector:
    def __init__(self, executable: str, model: str | None, reasoning_effort: str | None):
        self.executable = executable
        self.model = model
        self.reasoning_effort = reasoning_effort

    def run(self, source: Path, prompt: str, log: Path, *, sandbox: str,
            schema: Path, output: Path, timeout: int) -> None:
        args = [self.executable, "--ask-for-approval", "never", "--disable", "memories"]
        if self.reasoning_effort:
            args.extend(["-c", f"model_reasoning_effort={json.dumps(self.reasoning_effort)}"])
        args.extend(["exec", "--json", "--ephemeral", "--sandbox", sandbox, "--cd", str(source)])
        if self.model:
            args.extend(["--model", self.model])
        args.extend(["--output-schema", str(schema), "--output-last-message", str(output), "-"])

        log.parent.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        with TemporaryFile() as input_file, log.open("ab", buffering=0) as raw:
            input_file.write(prompt.encode("utf-8"))
            input_file.seek(0)
            try:
                process = subprocess.Popen(
                    args, cwd=source, stdin=input_file, stdout=raw,
                    stderr=subprocess.STDOUT, start_new_session=True,
                    env={**os.environ, "CI": os.environ.get("CI", "1")},
                )
            except OSError as exc:
                raise CodexConnectionError(f"could not start Codex: {exc.strerror}") from exc

            try:
                exit_code = process.wait(timeout=timeout)
            except BaseException:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                raise
            finally:
                raw.write(f"\n[exit={process.returncode}; elapsed={time.monotonic() - started:.3f}s] Codex\n".encode())
            if exit_code:
                raise CodexConnectionError(f"Codex exited with status {exit_code}")
