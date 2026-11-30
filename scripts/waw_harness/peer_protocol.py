"""Newline-delimited JSON peer protocol shared by the Linux and Windows LAN adapters (#142, #143).

Requests carry ``action`` plus arguments, replies are ``{"result": ...}`` or
``{"error": "<type>: <message>"}``; standard output carries nothing else:

- ``open``  ``dvars=[[name, value], ...]``   launch the game to its frontend
- ``poll``  ``generation``, ``cursor``       ``{"generation", "log"}``: log text from the cursor
  (the whole log when the generation changed)
- ``click`` ``x``, ``y``                     left click at 640x480 virtual menu coordinates
- ``press`` ``key``, ``seconds``             hold an X11 key name
- ``frame``                                  base64 PNG of the game client area

Imports nothing platform specific: ``fcntl`` / Proton modules stay out of the Windows adapter.
"""

from __future__ import annotations

import base64
import contextlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Callable, Iterable, TextIO

ACTIONS = ("open", "poll", "click", "press", "frame")


def handle(endpoint, req: dict, frame_path: Path):
    """Run one request against an endpoint (``coop.PeerEndpoint`` shape); returns its result."""
    action = req["action"]
    if action == "open":
        endpoint.open(tuple(map(tuple, req["dvars"])))
        return None
    if action == "poll":
        endpoint.poll()
        tail = endpoint.tail
        cursor = req["cursor"] if req["generation"] == tail.generation else 0
        return {"generation": tail.generation, "log": tail.slice(cursor)}
    if action == "click":
        return endpoint.click(req["x"], req["y"])
    if action == "press":
        return endpoint.press(req["key"], req["seconds"])
    if action == "frame":
        endpoint.frame(frame_path)
        return base64.b64encode(frame_path.read_bytes()).decode("ascii")
    raise ValueError(f"Unknown action {action!r}")


def serve(
    endpoint, *, lines: Iterable[str] | None = None, output: TextIO | None = None,
    temp_factory: Callable = tempfile.TemporaryDirectory,
) -> None:
    """Answer requests until stdin closes. Anything an action prints goes to stderr."""
    lines = sys.stdin if lines is None else lines
    output = sys.stdout if output is None else output
    with temp_factory(prefix="waw-coop-peer-") as temp:
        frame = Path(temp) / "frame.png"
        for line in lines:
            if not line.strip():
                continue
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    result = handle(endpoint, json.loads(line), frame)
                reply = {"result": result}
            except Exception as exc:  # noqa: BLE001 - the host decides what a failed action means
                reply = {"error": f"{type(exc).__name__}: {exc}"}
            print(json.dumps(reply), file=output, flush=True)
