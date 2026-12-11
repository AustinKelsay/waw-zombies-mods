"""Offline unit tests for scripts/verify_base_zombies_p3.py log analyzers (#113)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_base_zombies_p3 as vb3  # noqa: E402

VALID_P3_FACTORY_LOG = """
Loading fastfile 'mod'
      dvar set bz_event BZ_EVENT|COMPANION_INIT|map=nazi_zombie_factory;cap=4;price=5000;weapon=zombie_m1garand
      dvar set bz_event BZ_EVENT|BZ_INIT|map=nazi_zombie_factory;perks=1;classes=1;pap=1;elements=1;companions=1
      dvar set gauntlet_event GAUNTLET_EVENT|MOD_LOADED|map=nazi_zombie_factory;gauntlet_enabled=0
      dvar set bz_event BZ_EVENT|COMPANION_SPAWN|player=WaveTest;id=1;character=Nikolai;model=char_rus_guard_chernova_zomb;attach=0;squad=2;weapon=zombie_m1garand
      dvar set bz_event BZ_EVENT|STATION_PURCHASE|player=WaveTest;menu=bz_station_arsenal;category=companion;item=hire;status=ok;cost=5000;score=45000
      dvar set bz_event BZ_EVENT|COMPANION_UPGRADE|player=WaveTest;id=1;tier=SMG;weapon=zombie_thompson;cost=3000
      dvar set bz_event BZ_EVENT|STATION_PURCHASE|player=WaveTest;menu=bz_station_arsenal;category=companion;item=upgrade_1;status=ok;cost=3000;score=47000
      dvar set bz_event BZ_EVENT|COMPANION_ANIM|id=1;state=idle;anim=pb_stand_alert
      dvar set bz_event BZ_EVENT|COMPANION_WARP|id=1;reason=teleport;dist=62
      dvar set bz_event BZ_EVENT|COMPANION_ANIM|id=1;state=run;anim=pb_combatrun_forward_loop_rifles
      dvar set bz_event BZ_EVENT|COMPANION_ANIM|id=1;state=fire;anim=pb_stand_ads+pt_stand_shoot_ads
      dvar set bz_event BZ_EVENT|COMPANION_FIRE|id=1;owner=WaveTest;weapon=zombie_thompson;held=zombie_thompson;dist=410
      dvar set bz_event BZ_EVENT|COMPANION_HIT|id=1;owner=WaveTest;src=bullet;weapon=zombie_thompson;held=zombie_thompson;dmg=110;zombies=1;killed=0
      dvar set bz_event BZ_EVENT|COMPANION_DOWN|id=1;tier=SMG;reason=selftest
      dvar set bz_event BZ_EVENT|COMPANION_RESPAWN|id=1;tier=SMG;weapon=zombie_thompson;dist=62
      dvar set bz_event BZ_EVENT|COMPANION_REMOVE|id=1;reason=selftest
      dvar set bz_event BZ_EVENT|BZ_P3_SELFTEST_PASS|map=nazi_zombie_factory;checks=18;model=char_rus_guard_chernova_zomb;cap=3;follow_dist=62;points=0;cleanup=1;staged=0;upgrade=zombie_thompson;down=1;respawn=1;kills=1
"""


class TestVerifyBaseZombiesP3LogAnalyzer(unittest.TestCase):
    def test_valid_factory_log_passes(self) -> None:
        events, errors = vb3.analyze_bz_p3_log(VALID_P3_FACTORY_LOG)
        self.assertEqual(errors, [])
        self.assertTrue(any(e.event_type == "BZ_P3_SELFTEST_PASS" for e in events))

    def test_prototype_expects_marine_body(self) -> None:
        proto = VALID_P3_FACTORY_LOG.replace("nazi_zombie_factory", "nazi_zombie_prototype")
        _, errors = vb3.analyze_bz_p3_log(proto, map_name="nazi_zombie_prototype")
        self.assertTrue(any("char_usa_marine_player_body2_1" in e for e in errors))
        fixed = proto.replace("char_rus_guard_chernova_zomb", "char_usa_marine_player_body2_1")
        # Nacht ships no zombie_* weapon variants, so the Der Riese Rifle is wrong there.
        _, errors = vb3.analyze_bz_p3_log(fixed, map_name="nazi_zombie_prototype")
        self.assertTrue(any("thompson" in e for e in errors), errors)
        fixed = fixed.replace("zombie_thompson", "thompson")
        self.assertEqual(vb3.analyze_bz_p3_log(fixed, map_name="nazi_zombie_prototype")[1], [])

    def test_rejects_closed_gate_missing_fire_or_paid_points(self) -> None:
        for broken, needle in (
            (VALID_P3_FACTORY_LOG.replace("companions=1", "companions=0"), "companions"),
            (VALID_P3_FACTORY_LOG.replace("COMPANION_FIRE", "COMPANION_IDLE"), "COMPANION_FIRE"),
            # Companions pay no points (#397).
            (VALID_P3_FACTORY_LOG.replace("points=0;", "points=40;"), "points='40'"),
            (VALID_P3_FACTORY_LOG.replace("points=0;", ""), "points=None"),
            (VALID_P3_FACTORY_LOG.replace("status=ok;cost=5000", "status=gate_disabled;cost=0"), "5000-point"),
        ):
            with self.subTest(needle=needle):
                _, errors = vb3.analyze_bz_p3_log(broken)
                self.assertTrue(any(needle in e for e in errors), errors)

    def test_rejects_unbought_upgrade_or_upgraded_weapon_that_never_fired(self) -> None:
        for broken, needle in (
            (VALID_P3_FACTORY_LOG.replace("item=upgrade_1;status=ok", "item=upgrade_1;status=no_companion"), "upgrade_1"),
            (VALID_P3_FACTORY_LOG.replace("COMPANION_UPGRADE", "COMPANION_OTHER"), "COMPANION_UPGRADE"),
            (
                VALID_P3_FACTORY_LOG.replace("owner=WaveTest;weapon=zombie_thompson", "owner=WaveTest;weapon=zombie_m1garand"),
                "COMPANION_FIRE",
            ),
            # Fired is not enough: the Wonder tier logged fire for shots the engine refused.
            (VALID_P3_FACTORY_LOG.replace("COMPANION_HIT", "COMPANION_OTHER"), "COMPANION_HIT"),
            (VALID_P3_FACTORY_LOG.replace("held=zombie_thompson;dmg=110", "held=zombie_m1garand;dmg=110"), "COMPANION_HIT"),
            (VALID_P3_FACTORY_LOG.replace("src=bullet", "src=impact"), "COMPANION_HIT"),
            (VALID_P3_FACTORY_LOG.replace("dmg=110", "dmg=0"), "COMPANION_HIT"),
            (
                VALID_P3_FACTORY_LOG + "******* script runtime error *******\nMagicBullet(): Unhandled projectile weapClass.\n",
                "script runtime error",
            ),
        ):
            with self.subTest(needle=needle):
                _, errors = vb3.analyze_bz_p3_log(broken)
                self.assertTrue(any(needle in e for e in errors), errors)

    def test_rejects_missing_forced_down_or_respawn(self) -> None:
        for broken, needle in (
            (VALID_P3_FACTORY_LOG.replace("COMPANION_DOWN|", "COMPANION_OTHER|"), "COMPANION_DOWN"),
            (VALID_P3_FACTORY_LOG.replace("reason=selftest\n      dvar set bz_event BZ_EVENT|COMPANION_RESPAWN", "reason=zombie\n      dvar set bz_event BZ_EVENT|COMPANION_RESPAWN"), "forced down"),
            (VALID_P3_FACTORY_LOG.replace("COMPANION_RESPAWN|", "COMPANION_OTHER|"), "COMPANION_RESPAWN"),
            (VALID_P3_FACTORY_LOG.replace("COMPANION_RESPAWN|id=1;tier=SMG;weapon=zombie_thompson", "COMPANION_RESPAWN|id=1;tier=RIFLE;weapon=zombie_m1garand"), "COMPANION_RESPAWN with"),
            (VALID_P3_FACTORY_LOG.replace("down=1", "down=0"), "down='0'"),
            (VALID_P3_FACTORY_LOG.replace("respawn=1", "respawn=0"), "respawn='0'"),
        ):
            with self.subTest(needle=needle):
                _, errors = vb3.analyze_bz_p3_log(broken)
                self.assertTrue(any(needle in e for e in errors), errors)

    def _errors_after(self, old: str, new: str) -> list[str]:
        self.assertEqual(VALID_P3_FACTORY_LOG.count(old), 1, old)
        return vb3.analyze_bz_p3_log(VALID_P3_FACTORY_LOG.replace(old, new))[1]

    def test_each_hire_purchase_field_is_required_on_its_own(self) -> None:
        line = "menu=bz_station_arsenal;category=companion;item=hire;status=ok;cost=5000"
        for old, new in (
            ("bz_station_arsenal", "bz_station_perks"),
            ("category=companion", "category=weapon"),
            ("item=hire", "item=upgrade_2"),
            ("status=ok", "status=insufficient_points"),
            ("cost=5000", "cost=4999"),
            ("cost=5000", "cost=50000"),
            (";cost=5000", ""),
        ):
            with self.subTest(new=new or "no cost"):
                errors = self._errors_after(line, line.replace(old, new))
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("5000-point Companion hire", errors[0])

    def test_each_upgrade_purchase_field_is_required_on_its_own(self) -> None:
        line = "menu=bz_station_arsenal;category=companion;item=upgrade_1;status=ok;cost=3000"
        for old, new in (
            ("bz_station_arsenal", "bz_station_perks"),
            ("category=companion", "category=weapon"),
            ("item=upgrade_1", "item=upgrade_2"),
            ("status=ok", "status=insufficient_points"),
            ("cost=3000", "cost=2999"),
            ("cost=3000", "cost=0"),
            (";cost=3000", ""),
        ):
            with self.subTest(new=new or "no cost"):
                errors = self._errors_after(line, line.replace(old, new))
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("3000-point upgrade_1", errors[0])

    def test_each_upgrade_event_field_is_required_on_its_own(self) -> None:
        line = "tier=SMG;weapon=zombie_thompson;cost=3000"
        for old, new in (
            ("tier=SMG", "tier=LMG"),
            ("weapon=zombie_thompson", "weapon=zombie_m1garand"),
            ("weapon=zombie_thompson", "weapon=thompson"),
            ("cost=3000", "cost=0"),
        ):
            with self.subTest(new=new):
                errors = self._errors_after(line, line.replace(old, new))
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("COMPANION_UPGRADE", errors[0])

    def test_selftest_pass_must_name_the_upgraded_weapon(self) -> None:
        for new in (";upgrade=zombie_m1garand", ";upgrade=thompson", ""):
            with self.subTest(new=new):
                errors = self._errors_after(";upgrade=zombie_thompson", new)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("BZ_P3_SELFTEST_PASS upgrade=", errors[0])

    def test_rejects_stale_selftest(self) -> None:
        log = VALID_P3_FACTORY_LOG.replace("checks=18;", "checks=17;")
        _, errors = vb3.analyze_bz_p3_log(log, "nazi_zombie_factory")
        self.assertTrue(any("checks='17'" in e for e in errors), errors)
        # The pre-#397 self-test: owner-credited points and no Companion kill.
        stale = VALID_P3_FACTORY_LOG.replace("points=0;", "points=40;").replace(";kills=1", "")
        _, errors = vb3.analyze_bz_p3_log(stale, "nazi_zombie_factory")
        self.assertTrue(any("points='40'" in e for e in errors), errors)
        self.assertTrue(any("kills=''" in e for e in errors), errors)

    def test_requires_a_companion_kill_credited_to_its_owner(self) -> None:
        for new in (";kills=0", ";kills=", ""):
            with self.subTest(new=new):
                errors = self._errors_after(";kills=1", new)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("BZ_P3_SELFTEST_PASS kills=", errors[0])

    def test_requires_idle_run_fire_animation_and_rejects_xanim_errors(self) -> None:
        no_fire = VALID_P3_FACTORY_LOG.replace("state=fire;anim=pb_stand_ads+pt_stand_shoot_ads", "state=aim;anim=pb_stand_ads")
        _, errors = vb3.analyze_bz_p3_log(no_fire, "nazi_zombie_factory")
        self.assertTrue(any("state='fire'" in e for e in errors), errors)
        bad = VALID_P3_FACTORY_LOG + 'Error: Could not load xanim "pb_combatrun_forward_loop_rifles".\n'
        _, errors = vb3.analyze_bz_p3_log(bad, "nazi_zombie_factory")
        self.assertTrue(any("xanim load error" in e for e in errors), errors)

    def test_rejects_missing_companion_character_xmodel(self) -> None:
        log = VALID_P3_FACTORY_LOG + 'Error: Could not load xmodel "char_ger_ansel_head_zomb".\n'
        _, errors = vb3.analyze_bz_p3_log(log, "nazi_zombie_factory")
        self.assertTrue(any("Missing Companion character xmodel" in e for e in errors), errors)
        stock = VALID_P3_FACTORY_LOG + 'Error: Could not load xmodel "viewmodel_knife_bowie".\n'
        self.assertEqual(vb3.analyze_bz_p3_log(stock, "nazi_zombie_factory")[1], [])

    def test_rejects_selftest_fail_fatal_errors_and_missing_pass(self) -> None:
        failed = VALID_P3_FACTORY_LOG.replace(
            "BZ_P3_SELFTEST_PASS|map=nazi_zombie_factory;checks=18;model=char_rus_guard_chernova_zomb;cap=3;follow_dist=62;points=0;cleanup=1;staged=0;upgrade=zombie_thompson;down=1;respawn=1;kills=1",
            "BZ_P3_SELFTEST_FAIL|map=nazi_zombie_factory;passed=7;failed=1;reasons=teleport_catch_up",
        )
        _, errors = vb3.analyze_bz_p3_log(failed)
        self.assertTrue(any("teleport_catch_up" in e for e in errors))
        self.assertTrue(any("BZ_P3_SELFTEST_PASS" in e for e in errors))

        fatal = VALID_P3_FACTORY_LOG + "\nERROR: Exceeded limit of 400 'fx' assets.\n"
        self.assertNotEqual(vb3.analyze_bz_p3_log(fatal)[1], [])


if __name__ == "__main__":
    unittest.main()
