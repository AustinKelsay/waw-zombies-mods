"""Bonus Points earned after the last hit must reach the stock match stats."""

from tests.test_bz_bonus_points import BonusPointsCase, POWERUPS
from tests.waw_sim import GscArray, UNDEFINED


class TestBonusPointsMatchStats(BonusPointsCase):
    def test_last_pickup_counts_for_both_players_without_another_hit(self) -> None:
        rt = self.boot(players=2)
        rt.level.set_field("round_number", 20)
        host, guest = self.players
        # The host spent 1,000. The guest still has the starting 500 and
        # stock onPlayerSpawned initializes their earned-points stat to zero.
        host.set_field("score", 800)
        host.set_field("score_total", 1800)
        for player, earned in ((host, 1800), (guest, 0)):
            stats = GscArray()
            stats.set_item("score", earned)
            player.set_field("stats", stats)

        rt.call(POWERUPS, "bz_powerups_on_grab", "bonus_points", (0, 0, 0), host)

        self.assertEqual(self.scores(), [1800, 1500])
        self.assertEqual([p.get_field("score_total") for p in self.players], [2800, 1500])
        # Shi No Numa and Der Riese read this field in nazizombies_set_new_zombie_stats.
        self.assertEqual([p.get_field("stats")["score"] for p in self.players], [2800, 1000])

    def test_pickup_does_not_create_missing_stock_stats(self) -> None:
        rt = self.boot(players=2, factory=False)
        host, guest = self.players
        guest.set_field("stats", GscArray())
        rt.call(POWERUPS, "bz_bonus_points_pay")
        self.assertEqual(self.scores(), [1000, 1000])
        self.assertIs(host.get_field("stats"), UNDEFINED)
        self.assertIs(guest.get_field("stats")["score"], UNDEFINED)
