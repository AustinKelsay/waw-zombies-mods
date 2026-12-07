"""Offline contracts for the test-only local game combat boundary."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_audit
from waw_harness import bridge, playerbot


class CombatBoundaryTests(unittest.TestCase):
    def test_only_named_consumer_can_request_combat_sample(self):
        audit = playerbot.AttemptAudit()
        self.assertEqual(audit.check_command("probe combat_sample", owner="combat"), "probe combat_sample")
        for command in ("probe combat_sample extra", "p0 probe combat_sample",
                        "p1 probe combat_sample", "face 90", "probe world"):
            with self.subTest(command=command), self.assertRaises(playerbot.IntegrityError):
                audit.check_command(command, owner="combat")
        with self.assertRaises(playerbot.IntegrityError):
            audit.check_command("probe combat_sample")
        self.assertEqual(audit.report()["eligibility"], "contaminated")
        self.assertEqual(bridge.validate_command("probe world"), "probe world")
        with self.assertRaises(bridge.BridgeError):
            bridge.validate_command("probe combat_sample")

    def test_release_leak_is_detected_even_in_stock_script(self):
        leak = 'x() { y = "combat_sample"; z = "COMBAT_SHOT"; w = "COMBAT_SCORE"; }'
        findings = build_audit.audit_forbidden_symbols({"maps/stock.gsc": leak}, owned=set())
        self.assertEqual({f["match"].lower() for f in findings},
                         {"combat_sample", "combat_shot", "combat_score"})


if __name__ == "__main__":
    unittest.main()
