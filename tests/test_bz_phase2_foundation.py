"""Offline TDD contract suite for P2-T1 (#23): Zero-FX Cloned Primary Weapons,
Phase 2 Rules/State, Mystery Box Wiring, Arsenal Station Phase 2 Popup, and
Enhancements Menu Presets.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import tempfile
from typing import Any
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from tests.gsc_runtime import (  # noqa: E402
    FakeDvarStore,
    GscArray,
    GscRuntime,
    GscStruct,
    UNDEFINED,
    tokenize,
)
from tests.test_bz_hooks_and_build import (  # noqa: E402
    BZ_HOOKS_MOD,
    BzGscRuntime,
    FakeEntity,
    _ast_contains_method_call,
)

import box_weapons  # noqa: E402

# Every stock gun some map's Mystery Box imports (Base Zombies ADR-0012).
BOX_IMPORTS = set(box_weapons.all_import_weapons())
RULES_MOD = "maps\\_bz_rules"
STATE_MOD = "maps\\_bz_state"
STATIONS_MOD = "maps\\_bz_stations"

SYNTHETIC_RAY_GUN = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_RAY_GUN"
    "\\inventoryType\\primary"
    "\\ammoName\\ray_gun"
    "\\clipName\\ray_gun"
    "\\damage\\1500"
    "\\minDamage\\1000"
    "\\explosionInnerDamage\\1500"
    "\\explosionOuterDamage\\300"
    "\\explosionRadius\\128"
    "\\clipSize\\20"
    "\\maxAmmo\\160"
    "\\startAmmo\\160"
    "\\dropAmmoMin\\20"
    "\\dropAmmoMax\\40"
    "\\gunModel\\viewmodel_usa_ray_gun"
    "\\worldModel\\weapon_usa_ray_gun"
    "\\viewFlashEffect\\weapon/muzzleflashes/fx_raygun_custom_disallowed"
    "\\worldFlashEffect\\weapon/muzzleflashes/fx_raygun_world_disallowed"
    "\\viewShellEjectEffect\\weapon/shellejects/fx_custom_shell"
    "\\worldShellEjectEffect\\weapon/shellejects/fx_custom_shell_w"
    "\\projTrailEffect\\misc/fx_trail_raygun_geotrail"
    "\\projExplosionEffect\\misc/fx_exp_raygun_impact"
    "\\customTracerFx\\weapon/tracers/fx_not_in_intersection"
)

SYNTHETIC_M1GARAND_GL = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_M1GARAND_GL"
    "\\inventoryType\\primary"
    "\\altWeapon\\m7_launcher"
    "\\ammoName\\m1garand"
    "\\clipName\\m1garand"
    "\\damage\\180"
    "\\minDamage\\120"
    "\\explosionInnerDamage\\250"
    "\\explosionOuterDamage\\50"
    "\\explosionRadius\\96"
    "\\clipSize\\8"
    "\\maxAmmo\\80"
    "\\startAmmo\\80"
    "\\dropAmmoMin\\8"
    "\\dropAmmoMax\\24"
    "\\gunModel\\viewmodel_usa_m1garand_rifle"
    "\\worldModel\\weapon_usa_m1garand_rifle"
    "\\viewFlashEffect\\weapon/muzzleflashes/rifleflash"
    "\\worldFlashEffect\\weapon/muzzleflashes/rifleflash_world"
)

SYNTHETIC_KAR98K = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_KAR98K"
    "\\inventoryType\\primary"
    "\\ammoName\\kar98k"
    "\\clipName\\kar98k"
    "\\damage\\160"
    "\\minDamage\\100"
    "\\clipSize\\5"
    "\\maxAmmo\\50"
    "\\startAmmo\\50"
    "\\dropAmmoMin\\5"
    "\\dropAmmoMax\\15"
    "\\gunModel\\viewmodel_ger_kar98k_rifle"
    "\\worldModel\\weapon_ger_kar98k_rifle"
    "\\viewFlashEffect\\weapon/muzzleflashes/rifleflash"
    "\\worldFlashEffect\\weapon/muzzleflashes/rifleflash_world"
)

SYNTHETIC_ZOMBIE_COLT = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_COLT"
    "\\inventoryType\\primary"
    "\\ammoName\\colt"
    "\\clipName\\colt"
    "\\damage\\40"
    "\\minDamage\\20"
    "\\clipSize\\8"
    "\\maxAmmo\\80"
    "\\startAmmo\\32"
    "\\dropAmmoMin\\8"
    "\\dropAmmoMax\\16"
    "\\idleAnim\\viewmodel_colt45_idle"
    "\\emptyIdleAnim\\viewmodel_colt45_idle"
    "\\fireAnim\\viewmodel_colt45_fire"
    "\\lastShotAnim\\viewmodel_colt45_lastshot"
    "\\raiseAnim\\viewmodel_colt45_pullout"
    "\\dropAnim\\viewmodel_colt45_putaway"
    "\\reloadAnim\\viewmodel_colt45_reload_notempty"
    "\\reloadEmptyAnim\\viewmodel_colt45_reload"
    "\\adsUpAnim\\viewmodel_colt45_missing_ads_up"
    "\\gunModel\\viewmodel_usa_colt45_pistol"
    "\\worldModel\\weapon_usa_colt45_pistol"
    "\\viewFlashEffect\\weapon/muzzleflashes/pistolflash"
    "\\worldFlashEffect\\weapon/muzzleflashes/pistolflash_world"
)

SYNTHETIC_M2_FLAMETHROWER_ZOMBIE = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_M2_FLAMETHROWER"
    "\\inventoryType\\primary"
    "\\weaponType\\gas"
    "\\weaponClass\\gas"
    "\\fireType\\Full Auto"
    "\\ammoName\\fuel"
    "\\clipName\\fuel"
    "\\damage\\30"
    "\\minDamage\\30"
    "\\explosionInnerDamage\\0"
    "\\explosionOuterDamage\\0"
    "\\explosionRadius\\0"
    "\\clipSize\\100"
    "\\maxAmmo\\300"
    "\\startAmmo\\300"
    "\\dropAmmoMin\\100"
    "\\dropAmmoMax\\300"
    "\\fireTime\\0.05"
    "\\aimDownSight\\1"
    "\\adsFire\\1"
    "\\adsUpAnim\\viewmodel_usa_flamethrower_ADS_up"
    "\\adsDownAnim\\viewmodel_usa_flamethrower_ADS_down"
    "\\adsFireAnim\\viewmodel_usa_flamethrower_ADS_fire"
    "\\adsLastShotAnim\\viewmodel_usa_flamethrower_ADS_lastshot"
    "\\adsRechamberAnim\\viewmodel_usa_flamethrower_ADS_rechamber"
    "\\idleAnim\\viewmodel_usa_flamethrower_idle"
    "\\fireAnim\\viewmodel_usa_flamethrower_fire"
    "\\fireSound\\weap_flamethrower_fire"
    "\\fireSoundPlayer\\weap_flamethrower_fire_plr"
    "\\gunModel\\viewmodel_usa_flamethrower"
    "\\worldModel\\weapon_usa_flamethrower"
    "\\viewFlashEffect\\weapon/flamethrower/fx_flamethrower_disallowed"
    "\\worldFlashEffect\\weapon/flamethrower/fx_flamethrower_world_disallowed"
)

SYNTHETIC_TESLA_GUN = (
    "WEAPONFILE"
    "\\displayName\\ZOMBIE_TESLA_GUN"
    "\\inventoryType\\primary"
    "\\weaponType\\projectile"
    "\\weaponClass\\rifle"
    "\\fireType\\Single Shot"
    "\\ammoName\\tesla"
    "\\clipName\\tesla"
    "\\damage\\1000"
    "\\minDamage\\1000"
    "\\explosionInnerDamage\\1"
    "\\explosionOuterDamage\\1"
    "\\explosionRadius\\110"
    "\\clipSize\\3"
    "\\maxAmmo\\15"
    "\\startAmmo\\15"
    "\\dropAmmoMin\\3"
    "\\dropAmmoMax\\9"
    "\\fireTime\\1.0"
    "\\adsUpAnim\\viewmodel_usa_tesla_ADS_up"
    "\\adsDownAnim\\viewmodel_usa_tesla_ADS_down"
    "\\adsFireAnim\\viewmodel_usa_tesla_ADS_fire"
    "\\idleAnim\\viewmodel_usa_tesla_idle"
    "\\fireAnim\\viewmodel_usa_tesla_fire"
    "\\gunModel\\viewmodel_usa_tesla_gun"
    "\\worldModel\\weapon_usa_tesla"
    "\\viewFlashEffect\\maps/zombie/fx_zombie_tesla_muzzle_disallowed"
    "\\worldFlashEffect\\maps/zombie/fx_zombie_tesla_muzzle_world_disallowed"
    "\\projTrailEffect\\maps/zombie/fx_zombie_tesla_trail_disallowed"
    "\\projExplosionEffect\\maps/zombie/fx_zombie_tesla_impact_disallowed"
)

SYNTHETIC_M7_LAUNCHER_ZOMBIE = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_M7_LAUNCHER"
    "\\inventoryType\\primary"
    "\\weaponType\\grenade"
    "\\weaponClass\\grenade"
    "\\fireType\\Single Shot"
    "\\altWeapon\\m1garand_gl_zombie"
    "\\ammoName\\m7_launcher"
    "\\clipName\\m7_launcher"
    "\\damage\\250"
    "\\minDamage\\150"
    "\\explosionInnerDamage\\300"
    "\\explosionOuterDamage\\100"
    "\\explosionRadius\\192"
    "\\clipSize\\1"
    "\\maxAmmo\\10"
    "\\startAmmo\\10"
    "\\dropAmmoMin\\1"
    "\\dropAmmoMax\\4"
    "\\fireTime\\1.25"
    "\\adsUpAnim\\viewmodel_m1garand_gl_ADS_up"
    "\\adsFireAnim\\viewmodel_m1garand_gl_ADS_fire"
    "\\idleAnim\\viewmodel_m1garand_gl_idle"
    "\\fireAnim\\viewmodel_m1garand_gl_fire"
    "\\gunModel\\viewmodel_zombie_m1garand_rifle_grenade"
    "\\worldModel\\weapon_zombie_m1garand_rifle_grenade"
    "\\viewFlashEffect\\weapon/muzzleflashes/rifleflash_disallowed"
    "\\projTrailEffect\\weapon/grenade/fx_trail_rifle_grenade"
)

SYNTHETIC_ZOMBIE_DOUBLEBARREL_SAWED = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_DOUBLEBARREL_SAWED"
    "\\inventoryType\\primary"
    "\\weaponType\\bullet"
    "\\weaponClass\\spread"
    "\\fireType\\Single Shot"
    "\\ammoName\\doublebarrel"
    "\\clipName\\doublebarrel"
    "\\damage\\150"
    "\\minDamage\\100"
    "\\clipSize\\2"
    "\\maxAmmo\\60"
    "\\startAmmo\\60"
    "\\fireTime\\0.35"
    "\\reloadTime\\1.8"
    "\\reloadEmptyTime\\1.8"
    "\\aimDownSight\\1"
    "\\adsFire\\1"
    "\\adsUpAnim\\viewmodel_doublebarrel_missing_ads_up"
    "\\idleAnim\\viewmodel_doublebarrel_idle"
    "\\emptyIdleAnim\\viewmodel_doublebarrel_idle"
    "\\fireAnim\\viewmodel_doublebarrel_fire"
    "\\reloadAnim\\viewmodel_doublebarrel_reload"
    "\\reloadEmptyAnim\\viewmodel_doublebarrel_reload"
    "\\fireSound\\weap_dbshotgun_fire"
    "\\fireSoundPlayer\\weap_dbshotgun_fire_plr"
    "\\gunModel\\viewmodel_usa_sawed_off_shotgun"
    "\\worldModel\\weapon_usa_sawed_off_shotgun"
    "\\viewFlashEffect\\weapon/muzzleflashes/shotgunflash_disallowed"
)

SYNTHETIC_FG42_SCOPED = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_FG42_SCOPED"
    "\\inventoryType\\primary"
    "\\weaponType\\bullet"
    "\\weaponClass\\rifle"
    "\\fireType\\Full Auto"
    "\\ammoName\\fg42"
    "\\clipName\\fg42"
    "\\damage\\160"
    "\\minDamage\\100"
    "\\explosionInnerDamage\\0"
    "\\explosionOuterDamage\\0"
    "\\explosionRadius\\0"
    "\\clipSize\\20"
    "\\maxAmmo\\160"
    "\\startAmmo\\160"
    "\\dropAmmoMin\\20"
    "\\dropAmmoMax\\40"
    "\\fireTime\\0.1"
    "\\adsUpAnim\\viewmodel_fg42_ADS_up"
    "\\adsFireAnim\\viewmodel_fg42_ADS_fire"
    "\\idleAnim\\viewmodel_fg42_idle"
    "\\fireAnim\\viewmodel_fg42_fire"
    "\\reloadAnim\\viewmodel_fg42_reload"
    "\\gunModel\\viewmodel_ger_fg42_scoped_lmg"
    "\\worldModel\\weapon_ger_fg42_scoped_lmg"
    "\\viewFlashEffect\\weapon/muzzleflashes/rifleflash_disallowed"
    "\\fireSound\\weap_fg42_fire"
    "\\fireSoundPlayer\\weap_fg42_fire_plr"
)

SYNTHETIC_M1CARBINE_BAYONET = (
    "WEAPONFILE"
    "\\displayName\\WEAPON_M1CARBINE_BAYONET"
    "\\inventoryType\\primary"
    "\\weaponType\\bullet"
    "\\weaponClass\\rifle"
    "\\fireType\\Single Shot"
    "\\ammoName\\m1carbine"
    "\\clipName\\m1carbine"
    "\\damage\\120"
    "\\minDamage\\80"
    "\\clipSize\\15"
    "\\maxAmmo\\150"
    "\\startAmmo\\60"
    "\\fireTime\\0.15"
    "\\reloadTime\\1.8"
    "\\reloadEmptyTime\\2.2"
    "\\idleAnim\\viewmodel_carbine_idle"
    "\\emptyIdleAnim\\viewmodel_carbine_empty_idle"
    "\\fireAnim\\viewmodel_carbine_fire"
    "\\lastShotAnim\\viewmodel_carbine_fire"
    "\\meleeAnim\\viewmodel_carbine_bayonet_swipe"
    "\\reloadAnim\\viewmodel_carbine_reload"
    "\\reloadEmptyAnim\\viewmodel_carbine_reload_empty"
    "\\raiseAnim\\viewmodel_carbine_pullout"
    "\\dropAnim\\viewmodel_carbine_putaway"
    "\\adsUpAnim\\viewmodel_carbine_ADS_up"
    "\\gunModel\\viewmodel_usa_m1carbine_rifle_bayonet"
    "\\worldModel\\weapon_usa_m1carbine_rifle_bayonet"
    "\\viewFlashEffect\\weapon/muzzleflashes/rifleflash_disallowed"
    "\\fireSound\\weap_m1carbine_fire"
    "\\fireSoundPlayer\\weap_m1carbine_fire_plr"
)

SYNTHETIC_ZOMBIE_BOWIE_FLOURISH = (
    "WEAPONFILE"
    "\\displayName\\ZOMBIE_BOWIE_FLOURISH"
    "\\inventoryType\\item"
    "\\weaponType\\bullet"
    "\\weaponClass\\rifle"
    "\\fireType\\Full Auto"
    "\\ammoName\\bowie"
    "\\clipName\\bowie"
    "\\damage\\150"
    "\\minDamage\\150"
    "\\clipSize\\1"
    "\\maxAmmo\\1"
    "\\startAmmo\\1"
    "\\fireTime\\1.0"
    "\\reloadTime\\1.5"
    "\\aimDownSight\\1"
    "\\adsFire\\1"
    "\\adsUpAnim\\viewmodel_knife_bowie_missing_ads_up"
    "\\idleAnim\\viewmodel_zombie_perksacola_idle"
    "\\emptyIdleAnim\\viewmodel_zombie_perksacola_idle"
    "\\fireAnim\\viewmodel_zombie_perksacola_idle"
    "\\raiseAnim\\viewmodel_zombie_bowie"
    "\\dropAnim\\viewmodel_zombie_perksacola_lower"
    "\\fireSound\\weap_colt_fire"
    "\\fireSoundPlayer\\weap_colt_fire_plr"
    "\\gunModel\\viewmodel_knife_bowie"
    "\\worldModel\\viewmodel_knife_bowie"
    "\\viewFlashEffect\\weapon/muzzleflashes/pistolflash_disallowed"
)


class TestZeroFxWeaponClonerAndBuildStaging(unittest.TestCase):
    """Slice 1: Deterministic zero-FX weapon file cloning, staging, and mod.csv registration."""

    def setUp(self) -> None:
        import build_mod

        self.bm = build_mod

    def test_clone_zero_fx_weapon_file_strips_disallowed_fx_and_preserves_allowed_intersection(self) -> None:
        allowed = {
            "misc/fx_trail_raygun_geotrail",
            "misc/fx_exp_raygun_impact",
        }
        cloned = self.bm.clone_zero_fx_weapon_file(
            SYNTHETIC_RAY_GUN,
            overrides={
                "inventoryType": "primary",
                "ammoName": "bz_acid",
                "clipName": "bz_acid",
                "displayName": "BZ_ACID_SPRAYER",
                "clipSize": "20",
                "maxAmmo": "120",
                "startAmmo": "120",
                "viewFlashEffect": "maps/zombie/fx_not_cross_map",
            },
            allowed_fx_set=allowed,
        )
        pairs = dict(self.bm.parse_weapon_file(cloned))

        self.assertTrue(cloned.startswith("WEAPONFILE\\"))
        self.assertEqual(pairs["inventoryType"], "primary")
        self.assertEqual(pairs["ammoName"], "bz_acid")
        self.assertEqual(pairs["clipName"], "bz_acid")
        self.assertEqual(pairs["displayName"], "BZ_ACID_SPRAYER")
        self.assertEqual(pairs["clipSize"], "20")
        self.assertEqual(pairs["maxAmmo"], "120")
        self.assertEqual(pairs["startAmmo"], "120")

        # Allowed all-4-map intersection FX preserved verbatim
        self.assertEqual(pairs["projTrailEffect"], "misc/fx_trail_raygun_geotrail")
        self.assertEqual(pairs["projExplosionEffect"], "misc/fx_exp_raygun_impact")

        # Every disallowed *Effect / *Fx field (including disallowed overrides) cleared to ""
        self.assertEqual(pairs["viewFlashEffect"], "")
        self.assertEqual(pairs["worldFlashEffect"], "")
        self.assertEqual(pairs["viewShellEjectEffect"], "")
        self.assertEqual(pairs["worldShellEjectEffect"], "")
        self.assertEqual(pairs["customTracerFx"], "")

        # Deterministic output across repeated calls
        cloned_again = self.bm.clone_zero_fx_weapon_file(
            SYNTHETIC_RAY_GUN,
            overrides={
                "inventoryType": "primary",
                "ammoName": "bz_acid",
                "clipName": "bz_acid",
                "displayName": "BZ_ACID_SPRAYER",
                "clipSize": "20",
                "maxAmmo": "120",
                "startAmmo": "120",
                "viewFlashEffect": "maps/zombie/fx_not_cross_map",
            },
            allowed_fx_set=allowed,
        )
        self.assertEqual(cloned, cloned_again)

        # Rejects malformed non-WEAPONFILE payloads
        with self.assertRaises(ValueError):
            self.bm.clone_zero_fx_weapon_file("NOT_A_WEAPONFILE\\foo\\bar", {}, allowed)

        # Explicitly strips altWeapon (e.g. m1garand_gl -> m7_launcher) so no alt-weapon assets leak into mod.ff
        cloned_gl = self.bm.clone_zero_fx_weapon_file(SYNTHETIC_M1GARAND_GL, {}, allowed)
        gl_pairs = dict(self.bm.parse_weapon_file(cloned_gl))
        self.assertEqual(gl_pairs["altWeapon"], "")

    def test_stage_bz_element_weapons_generates_all_three_distinct_zero_fx_primaries_and_mod_csv(self) -> None:
        # Verify canonical primary template specs are distinct per weapon
        spec_templates = {
            weap_name: templates
            for weap_name, templates, _overrides in self.bm.BZ_ELEMENT_WEAPON_SPECS
        }
        self.assertEqual(
            spec_templates["bz_acid_sprayer"],
            ("m2_flamethrower_zombie",),
        )
        self.assertEqual(
            spec_templates["bz_cryo_cannon"],
            ("tesla_gun",),
        )
        self.assertEqual(
            spec_templates["bz_multi_crossbow"],
            ("fg42_scoped",),
        )
        # The Blade Boomerang is a Melee Slot item now (ADR-0011), staged with the item-slot weapons.
        self.assertNotIn("bz_blade_boomerang", spec_templates)
        self.assertEqual(
            len({templates[0] for templates in spec_templates.values()}),
            3,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_sp = root / "tools" / "raw" / "weapons" / "sp"
            raw_sp.mkdir(parents=True)
            (raw_sp / "m2_flamethrower_zombie").write_text(
                SYNTHETIC_M2_FLAMETHROWER_ZOMBIE, encoding="latin1"
            )
            (raw_sp / "tesla_gun").write_text(SYNTHETIC_TESLA_GUN, encoding="latin1")
            (raw_sp / "fg42_scoped").write_text(
                SYNTHETIC_FG42_SCOPED, encoding="latin1"
            )
            (raw_sp / "m1carbine_bayonet").write_text(
                SYNTHETIC_M1CARBINE_BAYONET, encoding="latin1"
            )
            # Also include fallback templates to prove primary distinct templates win
            (raw_sp / "ray_gun").write_text(SYNTHETIC_RAY_GUN, encoding="latin1")
            (raw_sp / "m1garand_gl").write_text(SYNTHETIC_M1GARAND_GL, encoding="latin1")
            (raw_sp / "zombie_colt").write_text(SYNTHETIC_ZOMBIE_COLT, encoding="latin1")

            stage_dir = root / "stage"
            stage_dir.mkdir(parents=True)

            staged_relpaths = self.bm.stage_bz_element_weapons(root / "tools", stage_dir)
            self.assertEqual(
                staged_relpaths,
                [
                    "weapons/sp/bz_acid_sprayer",
                    "weapons/sp/bz_cryo_cannon",
                    "weapons/sp/bz_multi_crossbow",
                ],
            )

            expected_specs = {
                "bz_acid_sprayer": (
                    "bz_acid",
                    "Acid Sprayer",
                    "100",
                    "360",
                    "120",
                    "viewmodel_bz_acid_sprayer",
                    "world_bz_acid_sprayer",
                    "0.10",
                ),
                "bz_cryo_cannon": (
                    "bz_cryo",
                    "Cryo Cannon",
                    "8",
                    "288",
                    "96",
                    "viewmodel_bz_cryo_cannon",
                    "world_bz_cryo_cannon",
                    "0.55",
                ),
                "bz_multi_crossbow": (
                    "bz_xbow",
                    "Multi-Crossbow",
                    "6",
                    "108",
                    "36",
                    "viewmodel_bz_multi_crossbow",
                    "world_bz_multi_crossbow",
                    "0.52",
                ),
            }
            seen_ammo: set[str] = set()
            seen_gun_models: set[str] = set()
            seen_world_models: set[str] = set()
            allowed_norm = {fx.lower() for fx in self.bm.VERIFIED_ALL_4_MAP_FX}
            staged_pairs: dict[str, dict[str, str]] = {}

            for (
                weap_name,
                (ammo, disp, clip, max_ammo, start_ammo, gun_model, world_model, fire_time),
            ) in expected_specs.items():
                weap_path = stage_dir / "weapons" / "sp" / weap_name
                self.assertTrue(weap_path.is_file(), f"Missing staged weapon file: {weap_path}")
                pairs = dict(self.bm.parse_weapon_file(weap_path.read_text(encoding="latin1")))
                staged_pairs[weap_name] = pairs
                self.assertEqual(pairs["inventoryType"], "primary")
                expected_wtype = "gas" if weap_name == "bz_acid_sprayer" else "bullet"
                self.assertEqual(pairs["weaponType"], expected_wtype)
                self.assertEqual(pairs["ammoName"], ammo)
                self.assertEqual(pairs["clipName"], ammo)
                self.assertEqual(pairs["displayName"], disp)
                self.assertTrue(disp.isascii())
                self.assertEqual(pairs["altWeapon"], "")
                expected_base_dmg = "15" if weap_name == "bz_acid_sprayer" else "1"
                self.assertEqual(pairs["damage"], expected_base_dmg)
                self.assertEqual(pairs["minDamage"], expected_base_dmg)
                for loc_key, loc_val in self.bm.BZ_ELEMENT_LOC_MULTIPLIERS.items():
                    self.assertEqual(
                        pairs.get(loc_key),
                        loc_val,
                        f"{weap_name} must define {loc_key}={loc_val} so bullet hits and DoDamage(..., player) are not zeroed",
                    )
                self.assertEqual(pairs["explosionInnerDamage"], "0")
                self.assertEqual(pairs["explosionOuterDamage"], "0")
                self.assertEqual(pairs["explosionRadius"], "0")
                self.assertEqual(pairs["clipSize"], clip)
                self.assertEqual(pairs["maxAmmo"], max_ammo)
                self.assertEqual(pairs["startAmmo"], start_ammo)
                self.assertEqual(pairs["fireTime"], fire_time)
                self.assertEqual(pairs["gunModel"], gun_model)
                self.assertEqual(pairs["worldModel"], world_model)
                seen_ammo.add(ammo)
                seen_gun_models.add(gun_model)
                seen_world_models.add(world_model)

                # Zero added FX: every *Effect / *Fx field must be empty or in the all-4-map intersection
                for k, v in pairs.items():
                    kl = k.lower()
                    if kl.endswith("effect") or kl.endswith("fx"):
                        val_norm = v.strip().replace("\\", "/").lower()
                        self.assertTrue(
                            val_norm == "" or val_norm in allowed_norm,
                            f"{weap_name} field {k}={v!r} is not in VERIFIED_ALL_4_MAP_FX",
                        )

            self.assertEqual(len(seen_ammo), 3)
            self.assertEqual(len(seen_gun_models), 3)
            self.assertEqual(len(seen_world_models), 3)

            # Weapon-specific feel, ADS, and audio overrides
            acid = staged_pairs["bz_acid_sprayer"]
            self.assertEqual(acid["weaponType"], "gas")
            self.assertEqual(acid["weaponClass"], "gas")
            self.assertEqual(acid["fireType"], "Full Auto")
            self.assertEqual(acid["flameTableFirstPerson"], "bz_acid_flame_firstperson")
            self.assertEqual(acid["flameTableThirdPerson"], "bz_acid_flame_thirdperson")
            self.assertEqual(acid["aimDownSight"], "0")
            self.assertEqual(acid["adsFire"], "0")
            for ads_key in ("adsUpAnim", "adsDownAnim", "adsFireAnim", "adsLastShotAnim", "adsRechamberAnim"):
                self.assertEqual(acid[ads_key], "")
            self.assertEqual(acid["fireSound"], "")
            self.assertEqual(acid["fireSoundPlayer"], "")
            self.assertEqual(acid["emptyIdleAnim"], "viewmodel_flamethrower_idle")
            self.assertEqual(acid["reloadAnim"], "viewmodel_flamethrower_reload")
            self.assertEqual(acid["reloadEmptyAnim"], "viewmodel_flamethrower_reload")
            for ft_name in ("bz_acid_flame_firstperson", "bz_acid_flame_thirdperson"):
                ft_path = stage_dir / "weapons" / "sp" / ft_name
                self.assertTrue(ft_path.is_file(), f"Missing staged flametable: {ft_path}")
                ft_text = ft_path.read_text(encoding="latin1")
                self.assertTrue(ft_text.startswith("FLAMETABLEFILE\\"))
                self.assertIn("\\streamFuel\\mtl_bz_acid_stream", ft_text)
                self.assertIn("\\flameVar_streamPrimaryLightG\\0.95", ft_text)

            xbow = staged_pairs["bz_multi_crossbow"]
            self.assertEqual(xbow["fireType"], "Single Shot")
            self.assertEqual(xbow["fireTime"], "0.52")
            self.assertEqual(xbow["fireSound"], "gr_kar98_bolt_front_plr")
            self.assertEqual(xbow["fireSoundPlayer"], "gr_kar98_bolt_front_plr")

            # The Melee Slot Blade Boomerang has no Pack-a-Punch tiers (ADR-0011).
            self.assertEqual(
                [name for name, _tpl, _ov in self.bm.BZ_PAP_VARIANT_WEAPON_SPECS if "blade_boomerang" in name], []
            )

            # It stages as an item-slot weapon: its viewmodel is borrowed for the throw, never a primary.
            item_relpaths = self.bm.stage_bz_special_item_weapons(root / "tools", stage_dir)
            self.assertIn("weapons/sp/bz_blade_boomerang", item_relpaths)
            blade = dict(
                self.bm.parse_weapon_file(
                    (stage_dir / "weapons" / "sp" / "bz_blade_boomerang").read_text(encoding="latin1")
                )
            )
            self.assertEqual(blade["inventoryType"], "item")
            self.assertEqual(blade["displayName"], "Blade Boomerang")
            self.assertEqual(blade["clipSize"], "1")
            self.assertEqual(blade["maxAmmo"], "0")
            self.assertEqual(blade["gunModel"], "viewmodel_bz_blade_boomerang")
            self.assertEqual(blade["worldModel"], "world_bz_blade_boomerang")
            self.assertEqual(blade["weaponClass"], "rifle")
            self.assertEqual(blade["shotCount"], "1")
            self.assertEqual(blade["fireType"], "Single Shot")
            self.assertEqual(blade["reloadTime"], "0.25")
            self.assertEqual(blade["reloadEmptyTime"], "0.25")
            self.assertEqual(blade["aimDownSight"], "0")
            self.assertEqual(blade["adsFire"], "0")
            for sound_key in ("fireSound", "fireSoundPlayer", "lastShotSound", "lastShotSoundPlayer"):
                self.assertEqual(blade[sound_key], "attack_whoosh", sound_key)
            for sound_key in (
                "emptyFireSound", "emptyFireSoundPlayer", "reloadSound", "reloadSoundPlayer",
                "reloadEmptySound", "reloadEmptySoundPlayer",
            ):
                self.assertEqual(blade[sound_key], "", sound_key)
            for sound_key, sound_value in blade.items():
                if sound_key.lower().endswith("sound") or sound_key.lower().endswith("soundplayer"):
                    self.assertNotIn("colt", sound_value.lower(), sound_key)
            self.assertEqual(blade["fireAnim"], "viewmodel_germangrenade_throw")
            self.assertEqual(blade["lastShotAnim"], "viewmodel_germangrenade_throw")
            # The raise IS the throw (the ADR-0006 War Club pattern): switching to it shows the throw.
            for raise_key in ("raiseAnim", "firstRaiseAnim", "quickRaiseAnim"):
                self.assertEqual(blade[raise_key], "viewmodel_germangrenade_throw", raise_key)

            # generate_staged_mod_csv appends weapon,sp/bz_* entries cleanly without duplicates
            base_csv = (MOD_ROOT / "mod.csv").read_text(encoding="latin1")
            staged_csv = self.bm.generate_staged_mod_csv(
                base_csv,
                ["maps/_bz_hooks.gsc"],
                staged_weapon_relpaths=staged_relpaths,
            )
            for weap_name in expected_specs:
                self.assertNotIn(f"weapon,sp/{weap_name}", base_csv)
                self.assertEqual(staged_csv.count(f"weapon,sp/{weap_name}"), 1)

            # Idempotent if run again on already-augmented csv
            staged_csv_2 = self.bm.generate_staged_mod_csv(
                staged_csv,
                ["maps/_bz_hooks.gsc"],
                staged_weapon_relpaths=staged_relpaths,
            )
            for weap_name in expected_specs:
                self.assertEqual(staged_csv_2.count(f"weapon,sp/{weap_name}"), 1)

    def test_clone_zero_fx_weapon_file_resolves_linux_xanim_case_clears_missing_ads_and_falls_back_fire_anim(
        self,
    ) -> None:
        stock_fg42 = (
            "WEAPONFILE"
            "\\displayName\\WEAPON_FG42_SCOPED"
            "\\inventoryType\\primary"
            "\\playerAnimType\\rifle"
            "\\idleAnim\\viewmodel_fg42_IDLE"
            "\\fireAnim\\viewmodel_fg42_fire"
            "\\adsUpAnim\\viewmodel_ray_gun_ADS_up"
            "\\adsFireAnim\\viewmodel_fg42_ADS_fire"
            "\\adsDownAnim\\viewmodel_fg42_MISSING_ADS_down"
            "\\adsLastShotAnim\\viewmodel_fg42_MISSING_ADS_lastshot"
            "\\adsRechamberAnim\\viewmodel_fg42_MISSING_ADS_rechamber"
        )
        xanim_case_map = {
            "viewmodel_fg42_idle": "viewmodel_fg42_idle",
            "viewmodel_fg42_fire": "viewmodel_fg42_fire",
            "viewmodel_ray_gun_ads_up": "viewmodel_ray_gun_ads_up",
            "viewmodel_fg42_ads_fire": "viewmodel_fg42_ads_fire",
        }

        cloned = self.bm.clone_zero_fx_weapon_file(
            stock_fg42,
            overrides={"displayName": "Multi-Crossbow"},
            xanim_case_map=xanim_case_map,
        )
        pairs = dict(self.bm.parse_weapon_file(cloned))

        # Uppercase _ADS_ and _IDLE names resolve to exact lowercase on-disk filenames
        self.assertEqual(pairs["idleAnim"], "viewmodel_fg42_idle")
        self.assertEqual(pairs["fireAnim"], "viewmodel_fg42_fire")
        self.assertEqual(pairs["adsUpAnim"], "viewmodel_ray_gun_ads_up")
        self.assertEqual(pairs["adsFireAnim"], "viewmodel_fg42_ads_fire")
        # Non-*Anim fields like playerAnimType are untouched
        self.assertEqual(pairs["playerAnimType"], "rifle")
        # Missing optional ADS anims are cleared to "" so linker_pc.exe never errors
        self.assertEqual(pairs["adsDownAnim"], "")
        self.assertEqual(pairs["adsLastShotAnim"], "")
        self.assertEqual(pairs["adsRechamberAnim"], "")

        # fireAnim override falls back to template's existing anim when absent from xanim_case_map
        cloned_blade_fallback = self.bm.clone_zero_fx_weapon_file(
            SYNTHETIC_ZOMBIE_BOWIE_FLOURISH,
            overrides={"fireAnim": "viewmodel_knife_slash"},
            xanim_case_map={
                "viewmodel_zombie_perksacola_idle": "viewmodel_zombie_perksacola_idle",
                "viewmodel_zombie_bowie": "viewmodel_zombie_bowie",
                "viewmodel_zombie_perksacola_lower": "viewmodel_zombie_perksacola_lower",
            },
        )
        blade_fb_pairs = dict(self.bm.parse_weapon_file(cloned_blade_fallback))
        self.assertEqual(blade_fb_pairs["fireAnim"], "viewmodel_zombie_perksacola_idle")
        self.assertEqual(blade_fb_pairs["adsUpAnim"], "")

        # When viewmodel_knife_slash IS present on disk, override resolves to exact on-disk casing
        cloned_blade_present = self.bm.clone_zero_fx_weapon_file(
            SYNTHETIC_ZOMBIE_BOWIE_FLOURISH,
            overrides={"fireAnim": "viewmodel_knife_slash"},
            xanim_case_map={
                "viewmodel_zombie_perksacola_idle": "viewmodel_zombie_perksacola_idle",
                "viewmodel_zombie_bowie": "viewmodel_zombie_bowie",
                "viewmodel_zombie_perksacola_lower": "viewmodel_zombie_perksacola_lower",
                "viewmodel_knife_slash": "viewmodel_knife_slash",
            },
        )
        blade_ok_pairs = dict(self.bm.parse_weapon_file(cloned_blade_present))
        self.assertEqual(blade_ok_pairs["fireAnim"], "viewmodel_knife_slash")

    def test_stage_bz_element_weapons_auto_wires_raw_xanim_case_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_sp = root / "tools" / "raw" / "weapons" / "sp"
            raw_xanim = root / "tools" / "raw" / "xanim"
            raw_sp.mkdir(parents=True)
            raw_xanim.mkdir(parents=True)

            (raw_sp / "m2_flamethrower_zombie").write_text(
                SYNTHETIC_M2_FLAMETHROWER_ZOMBIE, encoding="latin1"
            )
            (raw_sp / "tesla_gun").write_text(SYNTHETIC_TESLA_GUN, encoding="latin1")
            (raw_sp / "fg42_scoped").write_text(
                SYNTHETIC_FG42_SCOPED, encoding="latin1"
            )
            (raw_sp / "zombie_colt").write_text(
                SYNTHETIC_ZOMBIE_COLT, encoding="latin1"
            )

            # Populate Linux lowercase xanim files (deliberately omitting tesla adsDownAnim & colt adsUpAnim)
            for anim_name in (
                "viewmodel_usa_flamethrower_idle",
                "viewmodel_usa_flamethrower_fire",
                "viewmodel_flamethrower_idle",
                "viewmodel_flamethrower_reload",
                "viewmodel_usa_tesla_idle",
                "viewmodel_usa_tesla_fire",
                "viewmodel_usa_tesla_ads_up",
                "viewmodel_usa_tesla_ads_fire",
                "viewmodel_fg42_idle",
                "viewmodel_fg42_fire",
                "viewmodel_fg42_reload",
                "viewmodel_fg42_ads_up",
                "viewmodel_fg42_ads_fire",
                "viewmodel_colt45_idle",
                "viewmodel_colt45_fire",
                "viewmodel_colt45_pullout",
                "viewmodel_colt45_putaway",
                "viewmodel_colt45_reload",
                "viewmodel_ray_gun_idle",
                "viewmodel_ray_gun_raise",
                "viewmodel_ray_gun_drop",
                "viewmodel_germangrenade_idle",
                "viewmodel_germangrenade_throw",
            ):
                (raw_xanim / anim_name).write_bytes(b"XANIM")

            stage_dir = root / "stage"
            stage_dir.mkdir(parents=True)
            self.bm.stage_bz_element_weapons(root / "tools", stage_dir)

            cryo = dict(
                self.bm.parse_weapon_file(
                    (stage_dir / "weapons" / "sp" / "bz_cryo_cannon").read_text(encoding="latin1")
                )
            )
            self.assertEqual(cryo["adsUpAnim"], "viewmodel_usa_tesla_ads_up")
            self.assertEqual(cryo["adsFireAnim"], "viewmodel_usa_tesla_ads_fire")
            # Missing optional adsDownAnim cleared to ""
            self.assertEqual(cryo["adsDownAnim"], "")

            xbow = dict(
                self.bm.parse_weapon_file(
                    (stage_dir / "weapons" / "sp" / "bz_multi_crossbow").read_text(encoding="latin1")
                )
            )
            self.assertEqual(xbow["adsUpAnim"], "viewmodel_fg42_ads_up")
            self.assertEqual(xbow["adsFireAnim"], "viewmodel_fg42_ads_fire")



class TestMysteryBoxAndElementHookSeams(unittest.TestCase):
    """Slice 1b: Mystery Box registration, precaching, and weapon_fired hook seam."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzGscRuntime(MOD_ROOT, self.dvars)
        self.player = FakeEntity("HostPlayer", ent_num=0)
        self.gsc.players.append(self.player)

    def test_box_registration_and_precache_are_strict_noops_when_elements_disabled(self) -> None:
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_elements_enabled", "0")

        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_register_box_weapons")

        # The Mystery Box union's stock imports are gated by bz_enabled, not Elements (Base Zombies ADR-0012).
        self.assertEqual([w for w in self.gsc.precached_items if w not in BOX_IMPORTS], [])
        self.assertIs(self.gsc.level.get_field("zombie_weapons"), UNDEFINED)

    def test_box_registration_and_precache_add_all_three_primaries_when_elements_enabled(self) -> None:
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_elements_enabled", "1")

        # Pre-seed level.zombie_include_weapons to verify box inclusion table updates cleanly too
        self.gsc.level.set_field("zombie_include_weapons", GscArray())

        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.assertEqual(
            [w for w in self.gsc.precached_items if w not in BOX_IMPORTS],
            [
                "bz_acid_sprayer",
                "bz_cryo_cannon",
                "bz_multi_crossbow",
                "bz_portal_grenade",
                "bz_war_club",
                # The Melee Slot throw viewmodel (ADR-0011); never a box weapon.
                "bz_blade_boomerang",
            ],
        )

        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        zw = self.gsc.level.get_field("zombie_weapons")
        inc = self.gsc.level.get_field("zombie_include_weapons")
        expected_hints = {
            "bz_acid_sprayer": "Press &&1 for Acid Sprayer",
            "bz_cryo_cannon": "Press &&1 for Cryo Cannon",
            "bz_multi_crossbow": "Press &&1 for Multi-Crossbow",
        }
        # The Blade Boomerang is a melee wall buy, never a box gun (Base Zombies ADR-0012).
        self.assertIs(zw["bz_blade_boomerang"], UNDEFINED)
        for weap, expected_hint in expected_hints.items():
            entry = zw[weap]
            self.assertIsNot(entry, UNDEFINED, f"{weap} missing from level.zombie_weapons")
            self.assertTrue(entry.get_field("is_in_box"), f"{weap} must have is_in_box=true")
            self.assertEqual(entry.get_field("weapon_name"), weap)
            self.assertEqual(entry.get_field("hint"), expected_hint)
            # upgrade_name MUST stay undefined so stock Der Riese can_upgrade_weapon() never eats the weapon
            self.assertIs(entry.get_field("upgrade_name"), UNDEFINED, f"{weap} must leave upgrade_name undefined")
            self.assertTrue(inc[weap], f"{weap} missing from level.zombie_include_weapons")
        # The Blade Boomerang lives in the Melee Slot and is sold from wall buys, never from the box.
        self.assertIs(zw["bz_blade_boomerang"], UNDEFINED)

        # Calling again is idempotent
        ev_count = len(self.gsc.emitted_events)
        self.gsc.call(BZ_HOOKS_MOD, "bz_register_box_weapons")
        self.assertEqual(len(self.gsc.emitted_events), ev_count)

    def test_weapon_fired_hook_dispatches_only_under_elements_gate(self) -> None:
        fired_log: list[tuple[str, str]] = []
        self.gsc.call(
            BZ_HOOKS_MOD,
            "bz_register_hook",
            "weapon_fired",
            self.gsc.register_py_callback(
                "on_wf",
                lambda _s, player, weap: fired_log.append((player.get_field("name"), weap)),
            ),
            "elements",
        )

        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_elements_enabled", "0")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", self.player, "bz_acid_sprayer")
        self.assertEqual(fired_log, [])

        self.dvars.set("bz_elements_enabled", "1")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", self.player, "bz_acid_sprayer")
        self.assertEqual(fired_log, [("HostPlayer", "bz_acid_sprayer")])


class TestPhase2RulesAndStatusMath(unittest.TestCase):
    """Slice 2a: Phase 2 catalog IDs, pricing, prerequisites, and pure combat/status math."""

    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_element_ammo_cost_is_half_the_weapon_price_and_zero_for_invalid_ids(self) -> None:
        for item_id in ("acid_sprayer", "cryo_cannon", "multi_crossbow"):
            with self.subTest(item_id=item_id):
                weapon_cost = self.gsc.call(RULES_MOD, "bz_get_element_weapon_price", item_id)
                self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_element_ammo_cost", item_id.upper()), weapon_cost // 2)

        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_element_ammo_cost", "blade_boomerang"), 0)

        for item_id in ("", "ray_gun", "portal_grenade", "bz_acid_sprayer", UNDEFINED):
            with self.subTest(item_id=item_id):
                self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_element_ammo_cost", item_id), 0)

    def test_phase2_element_weapons_and_special_gear_catalog_prices_and_metadata(self) -> None:
        elem_ids = self.gsc.call(RULES_MOD, "bz_get_element_weapon_ids").to_list()
        self.assertEqual(
            elem_ids,
            ["acid_sprayer", "cryo_cannon", "multi_crossbow"],
        )

        expected_elems = [
            ("acid_sprayer", "bz_acid_sprayer", 5000, "Acid Sprayer"),
            ("cryo_cannon", "bz_cryo_cannon", 5000, "Cryo Cannon"),
            ("multi_crossbow", "bz_multi_crossbow", 5000, "Multi-Crossbow"),
        ]
        for item_id, weap_name, price, display_name in expected_elems:
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_element_weapon", item_id))
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_element_weapon", item_id.upper()))
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_element_weapon_name", item_id), weap_name)
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_element_weapon_id_from_weapon", weap_name), item_id)
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_element_weapon_price", item_id), price)
            disp = self.gsc.call(RULES_MOD, "bz_get_item_display_name", "element_weapon", item_id)
            self.assertEqual(disp, display_name)
            self.assertTrue(disp.isascii())

            info = self.gsc.call(RULES_MOD, "bz_get_item_info", "element_weapon", item_id)
            self.assertEqual(info.category, "element_weapon")
            self.assertEqual(info.id, item_id)
            self.assertEqual(info.price, price)
            self.assertEqual(info.display_name, display_name)
            self.assertEqual(info.weapon_name, weap_name)

        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_element_weapon", "blade_boomerang"))
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_element_weapon", "ray_gun"))
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_element_weapon_price", "ray_gun"), UNDEFINED)
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_element_weapon_name", "ray_gun"), UNDEFINED)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_element_weapon_id_from_weapon", "ray_gun"), "")

        gear_ids = self.gsc.call(RULES_MOD, "bz_get_special_gear_ids").to_list()
        # The wall-buy gear (ADR-0011): the three Melee Slot weapons and the Portal Grenade.
        self.assertEqual(gear_ids, ["equip_bowie", "war_club", "blade_boomerang", "portal_grenade"])

        expected_gear = [
            ("equip_bowie", 3000, "", "Bowie Knife"),
            ("war_club", 5000, "", "War Club"),
            ("blade_boomerang", 5000, "", "Blade Boomerang"),
            ("portal_grenade", 5000, "", "Portal Grenade"),
        ]
        for gear_id, price, prereq, display_name in expected_gear:
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_special_gear", gear_id))
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_special_gear_price", gear_id), price)
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_special_gear_prereq", gear_id), prereq)
            disp = self.gsc.call(RULES_MOD, "bz_get_item_display_name", "special_gear", gear_id)
            self.assertEqual(disp, display_name)
            self.assertTrue(disp.isascii())

            info = self.gsc.call(RULES_MOD, "bz_get_item_info", "special_gear", gear_id)
            self.assertEqual(info.category, "special_gear")
            self.assertEqual(info.id, gear_id)
            self.assertEqual(info.price, price)
            self.assertEqual(info.prereq, prereq)

        for slot_gear, slot in (("equip_bowie", "bowie"), ("war_club", "war_club"), ("blade_boomerang", "boomerang"),
                                ("portal_grenade", ""), ("pap_war_club", "")):
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_melee_slot_for_gear", slot_gear), slot)
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_special_gear", "pap_war_club"))
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_special_gear", "chainsaw"))
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_special_gear_price", "chainsaw"), UNDEFINED)

    def test_phase2_status_effect_and_combat_math_helpers(self) -> None:
        # Acid Sprayer: 6s puddle, 40% slow (0.60 move scale), +25% brittle (1.25x incoming damage)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_acid_puddle_duration"), 6.0, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_acid_slow_scale"), 0.60, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_acid_brittle_mult"), 1.25, places=6)

        # Cryo Cannon: 5s freeze + 2.50x shatter damage multiplier
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_cryo_freeze_duration"), 5.0, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_cryo_shatter_mult"), 2.50, places=6)

        # Wunderwaffe DG-2 chain stun duration
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_wunderwaffe_stun_duration"), 3.5, places=6)

        # Enhanced Flamethrower close-range melt vs long-range % HP burn DOT (base vs upgraded)
        r1_long_base = self.gsc.call(RULES_MOD, "bz_calc_flame_dot_damage", 1, 150, False, False)
        r10_long_base = self.gsc.call(RULES_MOD, "bz_calc_flame_dot_damage", 10, 1045, False, False)
        r10_close_base = self.gsc.call(RULES_MOD, "bz_calc_flame_dot_damage", 10, 1045, True, False)
        r10_long_up = self.gsc.call(RULES_MOD, "bz_calc_flame_dot_damage", 10, 1045, False, True)
        r10_close_up = self.gsc.call(RULES_MOD, "bz_calc_flame_dot_damage", 10, 1045, True, True)
        r30_long_up = self.gsc.call(RULES_MOD, "bz_calc_flame_dot_damage", 30, 7000, False, True)
        # 15.4% (floor 84) far / 28% (floor 175) close, upgraded x1.5 (v0.11.0 nerf: 0.7x)
        self.assertEqual(r1_long_base, 84)
        self.assertEqual(r10_long_base, 160)
        self.assertEqual(r10_close_base, 292)
        self.assertEqual(r10_long_up, 241)
        self.assertEqual(r10_close_up, 438)
        self.assertEqual(r30_long_up, 1616)  # 7000 * 0.231 lands at 1616.99 in float math
        self.assertGreater(r10_close_base, r10_long_base)
        self.assertGreater(r10_close_up, r10_close_base)
        self.assertGreater(r30_long_up, r10_long_up)

        # War Club melee damage & AOE radius (ordinary vs the Brawler II heavy smash, ADR-0011)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_war_club_damage", 150, 150), 600)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_war_club_damage", 150, 2000), 1000)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_war_club_damage", 150, 4000), 2000)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_war_club_aoe_radius", False), 112)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_war_club_aoe_radius", True), 168)
        # Landing smash: 1.25x radius, 250 ms window, 100 ms min air, 2 s air wait
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_war_club_landing_radius", False), 140)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_war_club_landing_radius", True), 210)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_war_club_landing_window_ms"), 250)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_war_club_landing_min_air_ms"), 100)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_war_club_landing_air_wait_ms"), 2000)
        mode = lambda *a: self.gsc.call(RULES_MOD, "bz_calc_war_club_landing_mode", *a)
        self.assertEqual(mode(True, 0, 100), "landed")
        self.assertEqual(mode(True, 0, 250), "landed")
        self.assertEqual(mode(True, 0, 251), "none")
        self.assertEqual(mode(True, 0, -1), "none")  # standing still: never
        self.assertEqual(mode(False, 50, -1), "airborne")  # any air press waits for touchdown (#184)
        touchdown = lambda ms: self.gsc.call(RULES_MOD, "bz_calc_war_club_touchdown_is_landing", ms)
        self.assertFalse(touchdown(99))  # stair or slope flicker
        self.assertTrue(touchdown(100))

        # Multi-Crossbow: 3-bolt spread, round-scaled sticky explosive damage, +75% Double PaP
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_crossbow_bolt_count"), 3)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_crossbow_bolt_damage", 1, 150, False), 900)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_crossbow_bolt_damage", 1, 150, True), 1575)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_crossbow_bolt_damage", 20, 3000, False), 2400)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_crossbow_bolt_damage", 20, 3000, True), 4200)

        # Blade Boomerang (Melee Slot, no PaP tiers): max 6 pierces, round-scaled damage before Brawler
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_boomerang_max_pierce"), 6)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_boomerang_damage", 1, 150), 800)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_boomerang_damage", 20, 4000), 3000)

        # Portal Grenade constants
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_portal_duration"), 8.0, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_portal_cooldown"), 25.0, places=6)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_portal_max_charges"), 2)


class TestPhase2PlayerStateAndTransitions(unittest.TestCase):
    """Slice 2b: Phase 2 per-player state purchases, melee-slot free swaps, down persistence, round recharge."""

    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)
        self.player = GscStruct()
        self.player.set_field("score", 40000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", self.player)

    def test_init_defaults_and_element_weapon_purchases(self) -> None:
        self.assertEqual(self.player.get_field("bz_melee_slot"), "knife")
        self.assertFalse(self.player.get_field("bz_owns_war_club"))
        self.assertFalse(self.player.get_field("bz_owns_boomerang"))
        self.assertFalse(self.player.get_field("bz_owns_bowie"))
        self.assertFalse(self.player.get_field("bz_owns_portal_grenade"))
        self.assertEqual(self.player.get_field("bz_portal_charges"), 0)

        # Buy Acid Sprayer (5000 test cap)
        res = self.gsc.call(STATE_MOD, "bz_try_buy_element_weapon", self.player, "acid_sprayer", False)
        self.assertTrue(res.ok)
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.cost, 5000)
        self.assertEqual(res.weapon_name, "bz_acid_sprayer")
        self.assertEqual(self.player.get_field("score"), 35000)

        # Already held rejection does not deduct score
        dup = self.gsc.call(STATE_MOD, "bz_try_buy_element_weapon", self.player, "acid_sprayer", True)
        self.assertFalse(dup.ok)
        self.assertEqual(dup.status, "already_owned")
        self.assertEqual(self.player.get_field("score"), 35000)

        # Invalid weapon ID rejected cleanly
        bad = self.gsc.call(STATE_MOD, "bz_try_buy_element_weapon", self.player, "bfg9000", False)
        self.assertFalse(bad.ok)
        self.assertEqual(bad.status, "invalid_item")

        # Insufficient points rejection
        self.player.set_field("score", 4999)
        poor = self.gsc.call(STATE_MOD, "bz_try_buy_element_weapon", self.player, "cryo_cannon", False)
        self.assertFalse(poor.ok)
        self.assertEqual(poor.status, "insufficient_points")
        self.assertEqual(self.player.get_field("score"), 4999)

    def test_melee_slot_holds_one_weapon_and_each_purchase_replaces_it(self) -> None:
        """ADR-0011: Bowie Knife (3000), War Club (5000) and Blade Boomerang (5000) share the one Melee Slot."""
        # The retired PaP War Club is no longer for sale.
        gone = self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", self.player, "pap_war_club", False)
        self.assertFalse(gone.ok)
        self.assertEqual(gone.status, "invalid_item")

        self.player.set_field("score", 2999)
        poor_bowie = self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", self.player, "equip_bowie", False)
        self.assertFalse(poor_bowie.ok)
        self.assertEqual(poor_bowie.status, "insufficient_points")
        self.assertEqual(poor_bowie.cost, 3000)
        self.assertEqual(self.player.get_field("bz_melee_slot"), "knife")
        self.player.set_field("score", 40000)

        steps = (
            ("equip_bowie", 3000, "bowie", "knife", 37000),
            ("war_club", 5000, "war_club", "bowie", 32000),
            ("blade_boomerang", 5000, "boomerang", "war_club", 27000),
            ("equip_bowie", 3000, "bowie", "boomerang", 24000),
        )
        for item, cost, slot, previous, score in steps:
            with self.subTest(item=item, previous=previous):
                res = self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", self.player, item, False)
                self.assertTrue(res.ok)
                self.assertEqual(res.cost, cost)
                self.assertEqual(res.previous_slot, previous)
                self.assertEqual(bool(res.swapped), previous != "knife")
                self.assertEqual(self.player.get_field("bz_melee_slot"), slot)
                self.assertEqual(self.player.get_field("score"), score)
                # Only the weapon in the slot is owned: the one it replaced is gone.
                self.assertEqual(self.player.get_field("bz_owns_bowie"), slot == "bowie")
                self.assertEqual(self.player.get_field("bz_owns_war_club"), slot == "war_club")
                self.assertEqual(self.player.get_field("bz_owns_boomerang"), slot == "boomerang")

        # Buying the weapon already in the slot is refused at no charge.
        dup = self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", self.player, "equip_bowie", False)
        self.assertFalse(dup.ok)
        self.assertEqual(dup.status, "already_owned")
        self.assertEqual(self.player.get_field("score"), 24000)

    def test_stock_wall_bowie_replaces_the_war_club_or_boomerang(self) -> None:
        for item in ("war_club", "blade_boomerang"):
            with self.subTest(item=item):
                self.gsc.call(STATE_MOD, "bz_state_init_player", self.player)
                self.player.set_field("score", 40000)
                self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", self.player, item, False).ok)
                self.assertFalse(self.player.get_field("bz_owns_bowie"))

                # Der Riese's stock Bowie wall buy grants specialty_altmelee outside our purchase path:
                # it fills the Melee Slot like any other melee purchase.
                self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_sync_bowie_ownership", self.player, True))
                self.assertTrue(self.player.get_field("bz_owns_bowie"))
                self.assertEqual(self.player.get_field("bz_melee_slot"), "bowie")
                self.assertFalse(self.player.get_field("bz_owns_war_club"))
                self.assertFalse(self.player.get_field("bz_owns_boomerang"))

                # A repeated sync while the Bowie is in the slot changes nothing.
                self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_sync_bowie_ownership", self.player, True))
                self.assertEqual(self.player.get_field("bz_melee_slot"), "bowie")

    def test_portal_grenade_purchase_consumption_round_recharge_and_down_persistence(self) -> None:
        # Buy perks + Blade Boomerang + Portal Grenade
        self.gsc.call(STATE_MOD, "bz_try_buy_perk", self.player, "juggernog")
        self.gsc.call(STATE_MOD, "bz_try_buy_perk", self.player, "mule_kick")
        self.gsc.call(STATE_MOD, "bz_try_buy_perk", self.player, "brawler")
        self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", self.player, "blade_boomerang", False)

        portal = self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", self.player, "portal_grenade", False)
        self.assertTrue(portal.ok)
        self.assertEqual(portal.cost, 5000)
        self.assertTrue(self.player.get_field("bz_owns_portal_grenade"))
        self.assertEqual(self.player.get_field("bz_portal_charges"), 2)

        # Consume both charges cleanly, 3rd returns False
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_try_consume_portal_charge", self.player))
        self.assertEqual(self.player.get_field("bz_portal_charges"), 1)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_try_consume_portal_charge", self.player))
        self.assertEqual(self.player.get_field("bz_portal_charges"), 0)
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_try_consume_portal_charge", self.player))

        # Down clears perks (Brawler included) but strictly preserves the Melee Slot weapon and Portal Grenade
        down_summary = self.gsc.call(STATE_MOD, "bz_state_on_player_downed", self.player, 3)
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_has_perk", self.player, "juggernog"))
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_has_perk", self.player, "mule_kick"))
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_has_perk", self.player, "brawler"))
        self.assertEqual(self.player.get_field("bz_melee_slot"), "boomerang")
        self.assertTrue(self.player.get_field("bz_owns_boomerang"))
        self.assertTrue(self.player.get_field("bz_owns_portal_grenade"))
        self.assertEqual(down_summary.preserved_melee_slot, "boomerang")
        self.assertTrue(down_summary.preserved_boomerang)
        self.assertFalse(down_summary.preserved_war_club)
        self.assertTrue(down_summary.preserved_portal_grenade)

        # Round start refills portal charges to max (2)
        round_summary = self.gsc.call(STATE_MOD, "bz_state_on_round_start", self.player)
        self.assertTrue(round_summary.portal_recharged)
        self.assertEqual(round_summary.portal_charges, 2)
        self.assertEqual(self.player.get_field("bz_portal_charges"), 2)


class TestArsenalStationPhase2AndMenus(unittest.TestCase):
    """Slice 3: wall buys end-to-end (ADR-0011), the Companion-only Squad Station, bz_menus.inc, WaW 1.7 compliance."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzGscRuntime(MOD_ROOT, self.dvars)
        self.p1 = FakeEntity("PlayerOne", ent_num=0)
        self.p1.set_field("score", 80000)
        self.p1.give_weapon("thompson", make_current=True)
        self.p1.give_perk("specialty_altmelee")
        self.p1.set_field("has_altmelee", True)
        self.gsc.players.append(self.p1)

    def wall_buy(self, item: str) -> bool:
        return bool(self.gsc.call(STATIONS_MOD, "bz_wallbuy_purchase", self.p1, item, ""))

    def test_squad_station_refuses_retired_weapon_tokens_and_wall_buys_respect_gates(self) -> None:
        self.p1.clear_perks()
        self.p1.set_field("has_altmelee", False)
        # Classic Mode (bz_enabled=0) -> strict noop for both the old Arsenal tokens and the wall buys
        self.dvars.set("bz_enabled", "0")
        self.dvars.set("bz_elements_enabled", "1")
        self.assertFalse(
            self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_arsenal", "buy_element:acid_sprayer")
        )
        self.assertFalse(self.wall_buy("war_club"))
        self.assertEqual(self.p1.get_field("score"), 80000)
        self.assertEqual(self.gsc.emitted_events, [])

        # Enhanced Mode: a forged Arsenal weapon token sells nothing at the Squad Station (ADR-0011).
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.dvars.set("bz_companions_enabled", "1")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        for token in ("buy_element:acid_sprayer", "buy_gear:war_club", "buy_gear:pap_war_club", "buy_pap:pap_knife",
                      "buy_pap:pap_bowie", "buy_pap:pap_cluster", "buy_pap:single_pap", "buy_class:titan"):
            with self.subTest(token=token):
                self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_arsenal", token)
                self.assertEqual(self.p1.get_field("score"), 80000)
        # A valid PaP row sent from the Squad Station is refused as a menu mismatch, not sold.
        self.assertTrue(any("item=pap_cluster;status=menu_mismatch" in e for e in self.gsc.emitted_events))
        self.assertFalse(any("item=pap_cluster;status=ok" in e for e in self.gsc.emitted_events))
        self.assertNotIn("bz_acid_sprayer", self.p1.weapons)
        self.assertEqual(self.p1.get_field("bz_melee_slot"), "knife")

        # bz_elements_enabled=0: the War Club, Boomerang and Portal Grenade walls do not sell; the Bowie
        # wall still does with Pack-a-Punch on, as the old Arsenal row did.
        self.dvars.set("bz_elements_enabled", "0")
        for item in ("war_club", "blade_boomerang", "portal_grenade"):
            with self.subTest(item=item):
                self.assertFalse(self.wall_buy(item))
        self.assertEqual(self.p1.get_field("score"), 80000)
        self.assertTrue(self.wall_buy("equip_bowie"))
        self.assertEqual(self.p1.get_field("score"), 77000)
        self.assertTrue(self.p1.has_perk("specialty_altmelee"))

    def test_a_held_use_meant_for_a_revive_buys_nothing_from_a_wall(self) -> None:
        """Wall-buy triggers are not in the engine's Use arbitration, so a revive must block them."""
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.dvars.set("bz_elements_enabled", "1")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        p2 = FakeEntity("PlayerTwo", ent_num=1)
        self.gsc.players.append(p2)
        self.assertFalse(self.gsc.call(STATIONS_MOD, "bz_stations_is_player_reviving", self.p1))

        # Stock gives the reviver a progress bar for the length of the revive.
        self.p1.set_field("reviveProgressBar", GscStruct())
        self.assertTrue(self.gsc.call(STATIONS_MOD, "bz_stations_is_player_reviving", self.p1))
        self.p1.set_field("reviveProgressBar", UNDEFINED)

        # Inside a downed teammate's revive trigger, before the bar appears.
        trigger = GscStruct()
        p2.set_field("revivetrigger", trigger)
        original = self.gsc._exec_method

        def touching(receiver, method, args, line):
            if method == "istouching":
                return receiver is self.p1 and args == [trigger]
            return original(receiver, method, args, line)

        self.gsc._exec_method = touching
        self.assertTrue(self.gsc.call(STATIONS_MOD, "bz_stations_is_player_reviving", self.p1))
        wall_ids = [sid for sid in ("wb_war_club", "wb_equip_bowie", "wb_blade_boomerang", "wb_portal_grenade")
                    if self.gsc.call(STATIONS_MOD, "bz_wallbuy_find", sid) is not UNDEFINED]
        self.assertTrue(wall_ids, "this map spawns at least one wall buy")
        self.assertFalse(self.gsc.call(STATIONS_MOD, "bz_stations_open_for_player", self.p1, wall_ids[0], "ui"))
        self.assertEqual(self.p1.get_field("score"), 80000)
        self.assertEqual([e for e in self.gsc.emitted_events if "WALLBUY_PURCHASE" in e], [])

    def test_wall_buys_fill_the_melee_slot_and_refuse_what_is_already_owned(self) -> None:
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.dvars.set("bz_elements_enabled", "1")
        self.p1.clear_perks()
        self.p1.set_field("has_altmelee", False)
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

        dispatched: list[tuple[str, str, int]] = []
        self.gsc.call(
            BZ_HOOKS_MOD,
            "bz_register_hook",
            "item_purchased",
            self.gsc.register_py_callback(
                "p2_wallbuy_cb",
                lambda _s, ctx: dispatched.append(
                    (ctx.get_field("category"), ctx.get_field("item_id"), int(ctx.get_field("result").get_field("cost")))
                ),
            ),
            "elements",
        )
        primaries_before = sorted(self.p1.weapons)

        # 1. Bowie Knife (3000): the engine alt melee.
        self.assertTrue(self.wall_buy("equip_bowie"))
        self.assertEqual(self.p1.get_field("score"), 77000)
        self.assertTrue(self.p1.has_perk("specialty_altmelee"))
        self.assertEqual(self.p1.client_dvars["ui_bz_melee_slot"], "MELEE: BOWIE")
        # Owned: a held Use at the same wall neither charges nor buzzes.
        self.assertFalse(self.wall_buy("equip_bowie"))
        self.assertEqual(self.p1.get_field("score"), 77000)

        # 2. War Club (5000) replaces the Bowie and takes the melee input over.
        self.assertTrue(self.wall_buy("war_club"))
        self.assertEqual(self.p1.get_field("score"), 72000)
        self.assertFalse(self.p1.has_perk("specialty_altmelee"))
        self.assertFalse(self.p1.get_field("has_altmelee"))
        self.assertFalse(self.p1.get_field("bz_owns_bowie"))
        self.assertEqual(self.p1.get_field("bz_melee_slot"), "war_club")
        self.assertEqual(self.p1.client_dvars["ui_bz_melee_slot"], "MELEE: WAR CLUB")
        self.assertEqual(self.p1.client_dvars["ui_bz_feedback"], "Purchased War Club (-5000 pts)")

        # 3. Blade Boomerang (5000) replaces the War Club, in the Melee Slot: no primary weapon is added.
        self.assertTrue(self.wall_buy("blade_boomerang"))
        self.assertEqual(self.p1.get_field("score"), 67000)
        self.assertEqual(self.p1.get_field("bz_melee_slot"), "boomerang")
        self.assertFalse(self.p1.get_field("bz_owns_war_club"))
        self.assertEqual(sorted(self.p1.weapons), primaries_before)
        self.assertEqual(self.p1.client_dvars["ui_bz_melee_slot"], "MELEE: BOOMERANG")
        self.assertFalse(self.wall_buy("blade_boomerang"))
        self.assertEqual(self.p1.get_field("score"), 67000)

        # 4. Portal Grenade (5000), then owned.
        self.assertTrue(self.wall_buy("portal_grenade"))
        self.assertEqual(self.p1.get_field("score"), 62000)
        self.assertTrue(self.p1.get_field("bz_owns_portal_grenade"))
        self.assertFalse(self.wall_buy("portal_grenade"))

        # 5. Too few points: refused, nothing changes.
        self.p1.set_field("score", 2999)
        self.assertFalse(self.wall_buy("equip_bowie"))
        self.assertEqual(self.p1.get_field("score"), 2999)
        self.assertEqual(self.p1.get_field("bz_melee_slot"), "boomerang")

        self.assertEqual(
            dispatched,
            [
                ("special_gear", "equip_bowie", 3000),
                ("special_gear", "war_club", 5000),
                ("special_gear", "blade_boomerang", 5000),
                ("special_gear", "portal_grenade", 5000),
            ],
        )
        purchases = [e for e in self.gsc.emitted_events if e.startswith("BZ_EVENT|WALLBUY_PURCHASE|")]
        self.assertIn(
            "BZ_EVENT|WALLBUY_PURCHASE|player=PlayerOne;wallbuy=wb_war_club;category=special_gear;item=war_club;"
            "status=ok;cost=5000;score=72000",
            purchases,
        )
        self.assertTrue(any("item=equip_bowie;status=insufficient_points" in e for e in purchases))

    def test_arsenal_menu_bz_menus_inc_and_waw17_gsc_compliance(self) -> None:
        import verify_hud_menus

        ui_dir = MOD_ROOT / "ui"
        arsenal_text = (ui_dir / "bz_station_arsenal.menu").read_text(encoding="latin1")
        bz_inc_text = (ui_dir / "bz_menus.inc").read_text(encoding="latin1")
        gauntlet_inc_text = (ui_dir / "gauntlet_menus.inc").read_text(encoding="latin1")

        # Brace balance & ASCII strictness
        for fname, content in (("bz_station_arsenal.menu", arsenal_text), ("bz_menus.inc", bz_inc_text)):
            self.assertEqual(verify_hud_menus.validate_menu_braces(content, filename=fname), [])
            non_ascii = [ch for ch in content if ord(ch) > 126 or (ord(ch) < 32 and ch not in "\t\r\n")]
            self.assertEqual(non_ascii, [], f"Non-ASCII chars in {fname}: {non_ascii!r}")

        # The Squad Station's clickable buttons in bz_station_arsenal.menu
        found_tokens = set(re.findall(r'scriptMenuResponse\s+"([^"]+)"\s*;', arsenal_text))
        # Gauntlet also exposes the three Requisitions (ADR-0005).
        expected_tokens = {
            "buy_requisition:supply_drop",
            "buy_requisition:adrenaline",
            "buy_requisition:apex_insurance",
            "buy_companion:hire",
            "buy_companion:upgrade_1",
            "buy_companion:upgrade_2",
            "buy_companion:upgrade_3",
            "close",
        }
        self.assertEqual(found_tokens, expected_tokens)
        self.assertIn("SQUAD COMPANIONS", arsenal_text)
        for line in arsenal_text.splitlines():
            if "exp" in line and "text(" in line:
                self.assertTrue(line.rstrip().endswith(";"), f"Missing semicolon: {line}")

        # Every direct Enhanced launch shares the same setup as the five-map picker.
        for suffix in ("", "_PROTOTYPE", "_ASYLUM", "_SUMPF", "_KINO"):
            self.assertIn(f"#define BZ_SOLO_START{suffix}_ACTION BZ_SOLO_SETUP_ACTION ", bz_inc_text)
        for macro in (
            "BZ_SOLO_SETUP_ACTION",
            "BZ_COOP_ACCEPT_ACTION",
        ):
            m = re.search(rf"#define\s+{macro}\b.*?(?:\n\n|\Z)", bz_inc_text, re.DOTALL)
            self.assertIsNotNone(m, f"Missing macro {macro}")
            self.assertIn("set bz_elements_enabled 1", m.group(0), f"{macro} must enable bz_elements_enabled 1")

        # Classic Mode macros keep bz_elements_enabled 0, while unified Zombie Gauntlet enables bz_elements_enabled 1 (ADR-0006).
        classic_m = re.search(r"#define\s+BZ_CLASSIC_MODE_ACTION\b.*?(?:\n\n|\Z)", bz_inc_text, re.DOTALL)
        self.assertIsNotNone(classic_m)
        self.assertIn("set bz_elements_enabled 0", classic_m.group(0))
        classic_gm = re.search(r"#define\s+GAUNTLET_CLASSIC_MODE_ACTION\b.*?(?:\n\n|\Z)", gauntlet_inc_text, re.DOTALL)
        self.assertIsNotNone(classic_gm)
        self.assertIn("set bz_elements_enabled 0", classic_gm.group(0))
        self.assertNotIn("set bz_elements_enabled 1", classic_gm.group(0))
        gauntlet_solo_m = re.search(r"#define\s+GAUNTLET_SOLO_START_ACTION\b.*?(?:\n\n|\Z)", gauntlet_inc_text, re.DOTALL)
        self.assertIsNotNone(gauntlet_solo_m)
        self.assertIn("set bz_elements_enabled 1", gauntlet_solo_m.group(0))
        self.assertNotIn("GAUNTLET_ENHANCED_SOLO_START_ACTION", gauntlet_inc_text)

        # WaW 1.7 GSC compliance: zero foreach, clean tokenization, zero endon in sync callers
        gsc = BzGscRuntime(MOD_ROOT, FakeDvarStore())
        for rel in ("_bz_rules.gsc", "_bz_state.gsc", "_bz_hooks.gsc", "_bz_stations.gsc"):
            path = MOD_ROOT / "maps" / rel
            src = path.read_text(encoding="latin1")
            tokenize(src, filename=str(path))
            code_only = "\n".join(line.split("//", 1)[0] for line in src.splitlines())
            self.assertIsNone(re.search(r"\bforeach\b", code_only), f"Forbidden foreach in {rel}")

        hooks_mod = gsc.load_module(BZ_HOOKS_MOD)
        for fn in ("bz_precache_element_weapons", "bz_register_box_weapons", "bz_on_weapon_fired"):
            self.assertIn(fn, hooks_mod)
            self.assertFalse(_ast_contains_method_call(hooks_mod[fn].body, "endon"))

        state_mod = gsc.load_module(STATE_MOD)
        for fn in ("bz_try_buy_element_weapon", "bz_try_buy_special_gear", "bz_state_on_player_downed", "bz_state_on_round_start"):
            self.assertIn(fn, state_mod)
            self.assertFalse(_ast_contains_method_call(state_mod[fn].body, "endon"))


if __name__ == "__main__":
    unittest.main()
