"""Parsed local JSON files kept in memory while the file on disk stays the same.

Opening the plan page used to read and validate every plan file several times
(calendar, debt ledger, carried resources, material reconcile) and the material
index twice. Values are cached per (path, parser) and reused while the file's
modification time, size and file id are unchanged. A file modified within the
last few seconds is always re-read and compared byte for byte, so two writes
inside one timestamp tick cannot serve stale content ("racy" timestamps).

Cached values are shared: callers must treat them as read-only, or have the
parser return something immutable (a str) and build fresh objects from it.
Parser errors are not cached; they are raised again on every call.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

RACY_NS = 3_000_000_000  # trust an unchanged stamp only for files older than 3 seconds
MAX_ENTRIES = 512

_entries: dict = {}
_lock = threading.Lock()


def _stamp(path):
    st = os.stat(path)
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def read(path, parse):
    """parse(bytes) for this file, reusing the last result while the file is unchanged.

    FileNotFoundError (and other OSError) propagate like a plain read would.
    """
    path = Path(path)
    key = (os.path.normcase(os.path.abspath(path)), parse)
    stamp = _stamp(path)
    with _lock:
        hit = _entries.get(key)
    if hit is not None and hit[0] == stamp and time.time_ns() - stamp[0] > RACY_NS:
        return hit[2]
    data = path.read_bytes()
    if hit is not None and hit[1] == data:
        value = hit[2]
    else:
        value = parse(data)
    if _stamp(path) == stamp:  # not replaced while it was being read
        with _lock:
            if len(_entries) >= MAX_ENTRIES:
                _entries.clear()
            _entries[key] = (stamp, data, value)
    return value


def clear():
    with _lock:
        _entries.clear()
