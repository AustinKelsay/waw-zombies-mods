"""Host-only retail animation command / dvar probe for #123.

This is an opt-in diagnostic, not a remote-client acceptance scenario. A
listen server's local client is not a substitute for a network recipient.
"""
import re
import time

import _common as common
import _visuals as visuals
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="hellhound_anim_probe",
    title="Retail native animation dvar and local Hellhound command diagnostics",
    map_name="nazi_zombie_factory",
    tiers=(),  # deliberate, noisy diagnostic; run by explicit scenario ID
    dvars=(*common.ENHANCED_DVARS, ("developer", "1"), ("monkeytoy", "0"), ("net_port", "28969")),
    launch_cmd="+devmap",  # diagnostic only: native dump dvars are cheat-protected
    fresh_boot=True,
    timeout_s=165,
)

# The built-in defaults observed in retail's registered dvar dump. A write
# test changes a value and restores it; no cheats or session flags are forced.
DVARS = (
    ("sv_useAnimCulling", "1", "0"),
    ("sv_useAnimAcks", "1", "0"),
    ("sv_netcull_animcmdsize_threshold", "2000", "2200"),
    ("sv_netcull_msgsize_threshold", "3000", "3200"),
    ("g_dumpAnims", "-1", "1"),
    ("g_dumpAnimsNetwork", "-1", "1"),
    ("g_dumpAnimsCommands", "-1", "1"),
    ("sv_showAverageBPS", "0", "1"),
)


def console_cfg(ctx, lines):
    """Run fixed diagnostic console commands on the owned test client's display."""
    path = ctx.session.appdata / "main" / "animprobe.cfg"
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    cursor = ctx.tail.cursor()
    try:
        ctx.refocus()
        ctx.input.press("grave")
        time.sleep(0.2)
        for char in "exec animprobe.cfg":
            key = {" ": "space", ".": "period"}.get(char, char)
            ctx.input.press(key, 0.025)
            time.sleep(0.015)
        ctx.input.press("Return")
        time.sleep(0.3)
        ctx.input.press("grave")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            ctx.tail.poll()
            if "execing animprobe.cfg" in ctx.tail.slice(cursor):
                break
            time.sleep(0.1)
        else:
            ctx.require("console_exec_echo", False, "diagnostic cfg did not execute")
        time.sleep(0.3)
    finally:
        path.unlink(missing_ok=True)


def dump(ctx, entnum, selector):
    console_cfg(ctx, [f"set g_dumpAnims {entnum}", f"set g_dumpAnimsNetwork {selector}",
                      f"set g_dumpAnimsCommands {selector}", "set sv_showAverageBPS 1",
                      "g_dumpAnims", "g_dumpAnimsNetwork", "g_dumpAnimsCommands", "sv_showAverageBPS"])


RUN_COMMAND = re.compile(r"^(Set\w+) \(tree=dog anim=(zombie_dog_run(?:_knob|_lean_[LR])?)\b.*level time=(\d+)\)", re.MULTILINE | re.IGNORECASE)


def run_command_counts(log):
    """Count server animation API commands; this is not a packet decoder."""
    matches = RUN_COMMAND.findall(log)
    return {"run_calls": len(matches), "restart_calls": sum("restart" in kind.lower() for kind, _, _ in matches),
            "ordinary_calls": sum("restart" not in kind.lower() for kind, _, _ in matches),
            "ticks": sorted({int(t) for _, _, t in matches})}


def record_run(ctx, label, cursor):
    ctx.tail.poll()
    counts = run_command_counts(ctx.tail.slice(cursor))
    common.record(ctx, label, counts)
    ctx.require(f"{label}_run_commands", counts["run_calls"] > 0, str(counts))


def run(ctx):
    lane = visuals.FACTORY_LANE
    with ctx.step("arrange_developer_map"):
        common.arrange_solo(ctx, points=500, freeze=False)
        console_cfg(ctx, ["sv_cheats", "developer", "g_dumpAnims", "g_dumpAnimsNetwork", "g_dumpAnimsCommands"])
    with ctx.step("visible_host_run_entity_dump"):
        ctx.send("teleport {} {} {} {} {}".format(*lane.camera))
        time.sleep(visuals.INTRO_S)
        ctx.capture("background")
        reply = ctx.send(lane.spawn_command())
        entnum = reply.ack.fields["entnum"]
        time.sleep(2.2)
        dump(ctx, entnum, entnum)
        # With no enemy, a healthy arranged dog trots. Use the stock enemy
        # or health predicate to enter its real run branch.
        cursor = ctx.tail.cursor()
        # First give stock AI a real player enemy directly ahead, then move
        # the camera back to the calibrated lane and give the dog its goal.
        ctx.send("teleport 140 -460 1 90 0")
        ctx.send("spawn_dog_at 140 -190 1 270")
        time.sleep(1.0)
        ctx.tail.poll()
        if not run_command_counts(ctx.tail.slice(cursor))["run_calls"]:
            # Fallback: a real nonlethal damage event, not an animation write.
            wound = ctx.send("anim_diag wound 1").ack.fields
            common.record(ctx, "wound", dict(wound))
            time.sleep(0.7)
        ctx.send("teleport {} {} {} {} {}".format(*lane.camera))
        ctx.send(lane.spawn_command())
        ctx.probe("ai")
        time.sleep(1.2)
        ctx.probe("ai")
        ctx.capture("visible_run")
        record_run(ctx, "visible", cursor)
    with ctx.step("out_of_view_run_entity_dump"):
        ctx.send("face 180 6")
        cursor = ctx.tail.cursor()
        ctx.send(lane.spawn_command())
        ctx.probe("ai")
        time.sleep(2)
        ctx.probe("ai")
        ctx.capture("out_of_view")
        record_run(ctx, "out_of_view", cursor)
    with ctx.step("hidden_run_entity_dump"):
        ctx.send("teleport {} {} {} {} {}".format(*lane.camera))
        ctx.send("anim_diag visibility 0")
        cursor = ctx.tail.cursor()
        ctx.send(lane.spawn_command())
        ctx.probe("ai")
        time.sleep(2)
        ctx.probe("ai")
        ctx.capture("hidden")
        record_run(ctx, "hidden", cursor)
        ctx.send("anim_diag visibility 1")
    with ctx.step("visible_run_network_and_commands_selector_one"):
        dump(ctx, entnum, "1")
        ctx.send(lane.spawn_command())
        ctx.probe("ai")
        time.sleep(2)
        ctx.probe("ai")
    with ctx.step("restore_dump_controls"):
        console_cfg(ctx, ["set g_dumpAnims -1", "set g_dumpAnimsNetwork -1", "set g_dumpAnimsCommands -1", "set sv_showAverageBPS 0"])
