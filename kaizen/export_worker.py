"""
export_worker.py - Build a BIG Excel register in a separate process (added 2026-12-23).

Why: building an Excel file is heavy work for Python. Inside the portal process, a register of
25,000 kaizens takes about 25 seconds, and during that time every other person's page waits too
(Python runs one heavy job at a time per process): measured, an Employee's "My Kaizens" went from
20 ms to 0.7-4 s while one Admin exported. In a separate process the export takes the same time,
but nobody else notices it.

How: reports.register_xlsx calls build_register(rows, ...). Small exports (up to
EXPORT_INPROCESS_MAX_ROWS rows, about one second) are built in the portal process as before.
Bigger ones are sent to  python -m kaizen.export_worker  through a pipe; the finished file comes back
the same way. At most MAX_PARALLEL big exports run at once; others wait their turn. If the separate
process fails for any reason, the file is built in the portal process instead (slower, but the
person still gets the file) and the problem is written to the error log.
"""
import io
import os
import pickle
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_PARALLEL = 2
TIMEOUT_SECONDS = 600
_slots = threading.BoundedSemaphore(MAX_PARALLEL)


class _Row:
    """A kaizen row rebuilt in the worker: r["idea"] works as on the database row."""
    __slots__ = ("_values", "_index")

    def __init__(self, values, index):
        self._values, self._index = values, index

    def __getitem__(self, key):
        return self._values[self._index[key]]

    def keys(self):
        return self._index.keys()


def build_register(rows, company, description, user_name, inprocess_max=1000, logger=None):
    """The register workbook (BytesIO) for these database rows - in a separate process when big."""
    from .excel import register_workbook
    if len(rows) <= inprocess_max:
        return register_workbook(rows, company, description, user_name)
    job = pickle.dumps({"keys": list(rows[0].keys()), "rows": [tuple(r) for r in rows], "company": company,
                        "description": description, "user_name": user_name}, protocol=pickle.HIGHEST_PROTOCOL)
    try:
        with _slots:
            done = subprocess.run([sys.executable, "-m", "kaizen.export_worker"], input=job, capture_output=True,
                                  cwd=ROOT, timeout=TIMEOUT_SECONDS,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if done.returncode == 0 and done.stdout[:2] == b"PK":          # an .xlsx file is a zip ("PK")
            return io.BytesIO(done.stdout)
        problem = done.stderr.decode("utf-8", "replace")[-2000:] or f"exit code {done.returncode}"
    except (OSError, subprocess.SubprocessError) as exc:
        problem = repr(exc)
    if logger is not None:
        logger.error("Excel export in a separate process failed - built in the portal instead: %s", problem)
    return register_workbook(rows, company, description, user_name)


def main():
    job = pickle.load(sys.stdin.buffer)
    from .excel import register_workbook
    index = {k: i for i, k in enumerate(job["keys"])}
    rows = [_Row(values, index) for values in job["rows"]]
    buf = register_workbook(rows, job["company"], job["description"], job["user_name"])
    sys.stdout.buffer.write(buf.getvalue())
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
