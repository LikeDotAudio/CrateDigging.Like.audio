"""Subprocess helpers that can't hang the server (B-05).

run(cmd, timeout)    - like subprocess.run(capture stdout, discard stderr); on timeout the child (and its process
                       group) is killed and TimeoutExpired is re-raised. stderr goes to DEVNULL unless asked, so a
                       full stderr pipe can never deadlock the caller.
"""
import os
import signal
import subprocess


def _kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run(cmd, timeout, text=True, capture_stderr=False, check=False, **kw):
    """Run cmd to completion (max `timeout` s). Returns subprocess.CompletedProcess (stdout captured)."""
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE if capture_stderr else subprocess.DEVNULL,
        stdin=subprocess.DEVNULL, text=text, start_new_session=True, **kw)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        proc.communicate()
        raise
    except BaseException:
        _kill(proc)
        proc.wait()
        raise
    res = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    if check:
        res.check_returncode()
    return res
