"""Run a generated script with a narrow audit-hook sandbox.

The agent can only ask for scripts inside ``workspace/``. This runner adds a
second boundary around the script itself:

* writes are allowed only inside the workspace;
* reads are allowed from the workspace and the Python installation
  (stdlib/site-packages), so imports keep working;
* network calls and starting new processes are blocked.

This is not a full OS sandbox, but it stops the common accidental or
malicious cases (reading ``.env``, opening sockets, spawning a shell).
"""

import os
import runpy
import sys


def _normalise(path):
    return os.path.realpath(os.path.abspath(str(path)))


def _under(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except (ValueError, OSError):
        return False


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        raise SystemExit("usage: _sandbox_runner.py WORKSPACE SCRIPT")

    workspace = _normalise(argv[0])
    script = _normalise(argv[1])
    if not _under(script, workspace):
        raise SystemExit("script is outside the workspace")

    # Import reads stay allowed so normal Python code still works.
    python_roots = tuple(
        _normalise(path) for path in (sys.prefix, sys.base_prefix) if path
    )

    def audit(event, args):
        if event == "open":
            if not args or not isinstance(args[0], (str, bytes, os.PathLike)):
                return
            path = _normalise(os.fsdecode(args[0]))
            mode = str(args[1]) if len(args) > 1 else "r"
            writes = any(flag in mode for flag in ("w", "a", "x", "+"))
            if writes:
                if not _under(path, workspace):
                    raise PermissionError("writes outside the workspace are blocked")
            elif not (_under(path, workspace) or any(_under(path, root) for root in python_roots)):
                raise PermissionError("reads outside the workspace/Python installation are blocked")
        elif event in ("subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn"):
            raise PermissionError("starting other processes is blocked")
        elif event in ("socket.connect", "socket.getaddrinfo", "socket.bind", "socket.__new__"):
            raise PermissionError("network access is blocked")

    sys.addaudithook(audit)
    os.chdir(workspace)
    sys.argv = [script]
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
