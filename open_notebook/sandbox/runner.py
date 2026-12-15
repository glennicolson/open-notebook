"""Source of the program that runs INSIDE the sandbox container.

``RUNNER_SOURCE`` is passed to ``python -I -c`` in a locked-down, throwaway
container (see :func:`open_notebook.sandbox.service.build_run_args`). It is
never executed by the application process itself.

Protocol:

- stdin: one JSON object ``{"code": str, "files": {name: base64},
  "max_output_bytes": int}``.
- Input files are written to ``<workdir>/input/<name>`` (basename only; names
  containing ``..`` or path separators are skipped and reported on stderr).
- The code runs with ``<workdir>`` as the current directory. ``<workdir>`` is
  ``/work`` unless ``ON_SANDBOX_WORKDIR`` says otherwise (tests use a temporary
  directory).
- stdout: after the code finishes, exactly one line starting with
  ``__ON_RESULT__`` followed by JSON ``{"ok", "stdout", "stderr", "error",
  "images", "table"}``. Anything else the code prints straight to the real
  stdout is ignored by the caller, and the caller takes the last result line,
  which is always the runner's own.

Only standard-library modules are imported before the code runs; pandas and
matplotlib are imported only if they are installed.
"""

RESULT_MARKER = "__ON_RESULT__"

RUNNER_SOURCE = r'''
import base64
import io
import json
import linecache
import os
import sys
import traceback

MARKER = "__ON_RESULT__"
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_TABLE_ROWS = 200
MAX_TABLE_COLS = 100
MAX_CELL_CHARS = 1000

real_stdout = sys.stdout


class CappedText(io.TextIOBase):
    """A text sink that keeps at most ``limit`` characters."""

    def __init__(self, limit):
        self.limit = max(0, int(limit))
        self.parts = []
        self.size = 0
        self.truncated = False

    def writable(self):
        return True

    def write(self, s):
        if not isinstance(s, str):
            s = str(s)
        room = self.limit - self.size
        if room > 0:
            piece = s[:room]
            self.parts.append(piece)
            self.size += len(piece)
        if len(s) > max(room, 0):
            self.truncated = True
        return len(s)

    def getvalue(self):
        text = "".join(self.parts)
        if self.truncated:
            text += "\n[output truncated]"
        return text


def cap(text, limit):
    if len(text) <= limit:
        return text
    return text[:limit] + "\n[truncated]"


def safe_name(name):
    if not isinstance(name, str) or not name:
        return None
    if ".." in name or "/" in name or "\\" in name or "\x00" in name:
        return None
    if name in (".",) or name.startswith("."):
        return None
    return name


def cell(value):
    try:
        text = "" if value is None else str(value)
    except Exception:
        text = "<unprintable>"
    return text[:MAX_CELL_CHARS]


def to_table(value):
    try:
        import pandas as pd  # noqa: F401
    except Exception:
        pd = None
    if pd is not None:
        if isinstance(value, pd.Series):
            value = value.to_frame()
        if isinstance(value, pd.DataFrame):
            frame = value.iloc[:MAX_TABLE_ROWS, :MAX_TABLE_COLS]
            columns = [cell(c) for c in frame.columns]
            rows = [
                [cell(v) for v in row]
                for row in frame.itertuples(index=False, name=None)
            ]
            return {"columns": columns, "rows": rows}
    if isinstance(value, dict) and value and all(
        isinstance(v, (list, tuple)) for v in value.values()
    ):
        keys = list(value.keys())[:MAX_TABLE_COLS]
        length = max(len(value[k]) for k in keys)
        rows = []
        for i in range(min(length, MAX_TABLE_ROWS)):
            rows.append(
                [cell(value[k][i]) if i < len(value[k]) else "" for k in keys]
            )
        return {"columns": [cell(k) for k in keys], "rows": rows}
    if isinstance(value, (list, tuple)) and value and all(
        isinstance(r, (list, tuple)) for r in value
    ):
        header = [cell(c) for c in list(value[0])[:MAX_TABLE_COLS]]
        rows = [
            [cell(v) for v in list(r)[: len(header)]]
            for r in list(value[1 : MAX_TABLE_ROWS + 1])
        ]
        return {"columns": header, "rows": rows}
    return None


def collect_images(workdir):
    images = {}
    try:
        names = sorted(os.listdir(workdir))
    except OSError:
        return images
    for name in names:
        if len(images) >= MAX_IMAGES:
            break
        if not name.lower().endswith(".png"):
            continue
        path = os.path.join(workdir, name)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            if os.path.getsize(path) > MAX_IMAGE_BYTES:
                continue
            with open(path, "rb") as fh:
                data = fh.read(MAX_IMAGE_BYTES + 1)
        except OSError:
            continue
        if len(data) > MAX_IMAGE_BYTES:
            continue
        images[name] = base64.b64encode(data).decode("ascii")
    return images


def emit(result):
    line = MARKER + json.dumps(result, ensure_ascii=True) + "\n"
    try:
        real_stdout.write(line)
        real_stdout.flush()
    except Exception:
        os.write(1, line.encode("ascii"))


def main():
    workdir = os.environ.get("ON_SANDBOX_WORKDIR") or "/work"
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except Exception as exc:
        emit({"ok": False, "stdout": "", "stderr": "", "error": "Bad input: %s" % exc,
              "images": {}, "table": None})
        return
    code = payload.get("code") or ""
    files = payload.get("files") or {}
    limit = int(payload.get("max_output_bytes") or 200000)

    out = CappedText(limit)
    err = CappedText(limit)

    input_dir = os.path.join(workdir, "input")
    os.makedirs(input_dir, exist_ok=True)
    for raw_name, b64 in files.items():
        name = safe_name(raw_name)
        if name is None:
            err.write("Skipped an input file with an unsafe name: %r\n" % (raw_name,))
            continue
        try:
            with open(os.path.join(input_dir, name), "wb") as fh:
                fh.write(base64.b64decode(b64, validate=True))
        except Exception as exc:
            err.write("Could not write input file %r: %s\n" % (name, exc))

    os.chdir(workdir)
    try:
        import matplotlib

        matplotlib.use("Agg")
    except Exception:
        pass

    linecache.cache["analysis.py"] = (len(code), None, code.splitlines(True), "analysis.py")
    namespace = {"__name__": "__main__", "__file__": "analysis.py"}
    error = None
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    try:
        exec(compile(code, "analysis.py", "exec"), namespace)
    except SystemExit as exc:
        if exc.code not in (None, 0):
            error = "The code exited with status %s" % (exc.code,)
    except BaseException:
        error = cap(traceback.format_exc(), limit)
    finally:
        sys.stdout, sys.stderr = old_out, old_err

    table = None
    if "result_table" in namespace:
        try:
            table = to_table(namespace["result_table"])
        except Exception as exc:
            err.write("Could not convert result_table: %s\n" % exc)

    emit({
        "ok": error is None,
        "stdout": out.getvalue(),
        "stderr": err.getvalue(),
        "error": error,
        "images": collect_images(workdir),
        "table": table,
    })


main()
'''
