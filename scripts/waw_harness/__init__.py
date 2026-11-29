"""Shared live-engine harness for waw_gauntlet verification (TH-T3, #140).

Python 3 standard library only (python-xlib / xdotool are optional rig tools). Modules:

- ``lease``: reentrant ``fcntl.flock`` leases on the shared linker workspace and each prefix.
- ``logtail``: incremental ``console.log`` reader, unified BZ_EVENT / GAUNTLET_EVENT / BZT
  parsing, map-load epochs, fresh-event cursors, and ``dvar set`` history.
- ``session``: Xvfb + xfwm4 display, Proton launch, startup-dialog responder, startup-stall
  retry, ``wineserver -k``/``-w`` teardown, and ``EngineSession``.
- ``bridge``: the F11 ``bzt_next.cfg`` command bridge to the test-only ``_bzt_agent.gsc``.
- ``input``: bounded XTest key presses/holds and calibrated menu clicks.
- ``menu_rects``: ``.menu`` rect parser and the 4:3 pillarbox screen transform.
- ``capture``: frame capture with real capture timestamps plus stdlib PNG region helpers.
- ``evidence``: per-scenario artifact bundles under ``.smoke_logs/scenarios/``.
- ``scenarios``: scenario registry (``tests/scenarios/*.py``) and the grouped runner.

Modules are imported explicitly (``from waw_harness import logtail``); this package does
not import them eagerly because ``build_mod`` itself imports ``lease`` and ``menu_rects``.
"""
