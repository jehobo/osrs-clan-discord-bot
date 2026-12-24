from types import SimpleNamespace

import pytest

from clanbot import point_logic as pl
from clanbot.config import FEATURES, Config, parse_features_off
from clanbot.points import Points


def test_features_off_from_env():
    assert parse_features_off("") == frozenset()
    assert parse_features_off("weekly") == {"weekly"}
    assert parse_features_off(" Weekly, wom_left  milestones") == {"weekly", "wom_left", "milestones"}
    with pytest.raises(SystemExit, match="unknown sotw"):
        parse_features_off("weekly, sotw")
    assert set(FEATURES) >= {"applications", "points", "weekly", "ranks", "name_changes", "wom_left", "nightly"}


def test_config_on():
    config = Config.__new__(Config)
    object.__setattr__(config, "features_off", frozenset({"weekly"}))
    assert config.on("points") and not config.on("weekly")


def _points(off):
    points = Points.__new__(Points)
    points.config = SimpleNamespace(loot_channel_id=1, community_channel_id=2, learner_channel_id=3,
                                    botw_channel_id=4, rankup_channel_id=5, on=lambda feature: feature not in off)
    return points


def test_weekly_off_leaves_the_botw_channel_alone():
    points = _points({"weekly"})
    assert points.form_of(4) is None and points.form_of(1) == pl.LOOT
    assert 4 not in points.channel_forms() and points.channel_forms()[5] == ["rank"]


def test_points_off_keeps_botw():
    points = _points({"points", "ranks"})
    assert points.form_of(1) is None and points.form_of(2) is None and points.form_of(4) == pl.BOTW
    assert points.channel_forms() == {4: [pl.BOTW]}
