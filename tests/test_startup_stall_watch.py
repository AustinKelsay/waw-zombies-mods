import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import smoke_verify  # noqa: E402

STALLED = "Unknown command \"updategamerprofile\"\n      dvar set sys_configSum 0\n"


class TestStartupStallWatch(unittest.TestCase):
    def test_flags_log_frozen_after_hardware_redetect(self) -> None:
        watch = smoke_verify.StartupStallWatch(t0=0.0)
        self.assertFalse(watch.stalled(STALLED, 1.0))
        self.assertFalse(watch.stalled(STALLED, 12.5))
        self.assertTrue(watch.stalled(STALLED, 13.1))

    def test_growing_log_or_loaded_common_is_not_a_stall(self) -> None:
        watch = smoke_verify.StartupStallWatch(t0=0.0)
        watch.stalled(STALLED, 1.0)
        self.assertFalse(watch.stalled(STALLED + "dvar set fs_homepath C:\\\n", 12.0))
        loaded = STALLED + "Loading fastfile 'common'\n"
        watch.stalled(loaded, 20.0)
        self.assertFalse(watch.stalled(loaded, 60.0))

    def test_quiet_log_without_redetect_marker_is_not_a_stall(self) -> None:
        watch = smoke_verify.StartupStallWatch(t0=0.0)
        watch.stalled("booting\n", 1.0)
        self.assertFalse(watch.stalled("booting\n", 60.0))


if __name__ == "__main__":
    unittest.main()
