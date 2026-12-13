import pytest

from collectpro.services.config import ConfigNotFound, get_config, set_config


def test_read_and_write_app_config(world):
    assert get_config(world, "messaging.default_template") == "payment_reminder_v2"
    old = set_config(world, "messaging.default_template", "global", "payment_reminder_v3")
    assert old == "payment_reminder_v2"
    assert get_config(world, "messaging.default_template") == "payment_reminder_v3"


def test_new_key_is_created(world):
    assert set_config(world, "dashboard.cache_ttl_seconds", "global", 120) is None
    assert get_config(world, "dashboard.cache_ttl_seconds") == 120


def test_calling_policy_keys_map_to_the_policy_table(world):
    assert get_config(world, "calling_policy.window_end", "team:West-2") == "19:00"
    assert set_config(world, "calling_policy.window_end", "team:West-2", "18:30") == "19:00"
    assert get_config(world, "calling_policy.window_end", "team:West-2") == "18:30"


def test_unknown_key_raises(world):
    with pytest.raises(ConfigNotFound):
        get_config(world, "nope")
    with pytest.raises(ConfigNotFound):
        get_config(world, "calling_policy.window_end", "global")
