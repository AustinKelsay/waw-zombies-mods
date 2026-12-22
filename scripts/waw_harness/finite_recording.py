"""Record only the leased Xvfb game client, with its own optional Pulse sink."""
from contextlib import contextmanager
import os
import shutil
import subprocess
import time


@contextmanager
def game_audio():
    """Route only this process's Wine children to a disposable audio device."""
    if not shutil.which("pactl"):
        yield None
        return
    name = f"waw_finite_{os.getpid()}"
    module = subprocess.run(["pactl", "load-module", "module-null-sink", f"sink_name={name}",
                             "sink_properties=device.description=WaW-Playtest", "rate=48000", "channels=2"],
                            capture_output=True, text=True, timeout=8)
    if module.returncode or not module.stdout.strip().isdigit():
        yield None
        return
    # Wine can open either PulseAudio or the PipeWire ALSA plugin.
    previous = {key: os.environ.get(key) for key in ("PULSE_SINK", "PIPEWIRE_NODE")}
    try:
        for key in previous:
            os.environ[key] = name
        yield name + ".monitor"
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        subprocess.run(["pactl", "unload-module", module.stdout.strip()], check=True, timeout=8)


@contextmanager
def record(display, window, out, monitor=None):
    x, y = window.client_origin
    w, h = window.client_size
    if not display.startswith(":") or not display[1:].isdigit() or (w, h) != (1280, 720):
        raise RuntimeError("Expected a local Xvfb game client at 1280x720")
    raw = out / "gameplay.mkv"
    final = out / "gameplay.mp4"
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "warning", "-n",
           "-thread_queue_size", "64", "-f", "x11grab", "-framerate", "30",
           "-video_size", f"{w}x{h}", "-draw_mouse", "0", "-i", f"{display}+{x},{y}"]
    if monitor:
        cmd += ["-thread_queue_size", "256", "-f", "pulse", "-i", monitor,
                "-af", "aresample=async=1000:first_pts=0", "-c:a", "aac", "-b:a", "128k"]
    cmd += ["-c:v", "libx264", "-threads", "4", "-preset", "veryfast", "-crf", "21",
            "-pix_fmt", "yuv420p", "-g", "60", "-fps_mode", "cfr", "-r", "30", str(raw)]
    with (out / "recording.log").open("wb") as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log)
        try:
            time.sleep(.8)
            if proc.poll() is not None:
                raise RuntimeError("Could not start screen recording. See recording.log")
            yield proc
        finally:
            try:
                proc.communicate(b"q\n", timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            if proc.returncode or not raw.is_file():
                raise RuntimeError(f"Screen recording failed. Check {out / 'recording.log'}")
            subprocess.run(["ffmpeg", "-loglevel", "warning", "-n", "-i", str(raw),
                            "-c", "copy", "-movflags", "+faststart", str(final)],
                           check=True, timeout=120, stderr=log)
            raw.unlink()
