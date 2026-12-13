from collectpro.services.config import set_config
from collectpro.services.messaging import (
    default_template,
    list_messages,
    list_templates,
    mark_delivered,
    send_reminder,
)
from tests.conftest import utc


def test_default_template_comes_from_config(world):
    assert default_template(world) == "payment_reminder_v2"


def test_send_with_approved_template(world):
    msg = send_reminder(world, customer_id=1, now=utc(2026, 12, 1, 10, 0))
    assert msg.status == "SENT"
    assert msg.error_code is None
    mark_delivered(world, msg.id)
    assert list_messages(world, status="DELIVERED")[0]["id"] == msg.id


def test_send_with_rejected_template_fails(world):
    set_config(world, "messaging.default_template", "global", "payment_reminder_v3")
    msg = send_reminder(world, customer_id=1, now=utc(2026, 12, 1, 10, 0))
    assert msg.status == "FAILED"
    assert msg.error_code == "TEMPLATE_REJECTED"


def test_unknown_template_fails(world):
    set_config(world, "messaging.default_template", "global", "does_not_exist")
    msg = send_reminder(world, customer_id=2, now=utc(2026, 12, 1, 10, 0))
    assert msg.error_code == "TEMPLATE_NOT_FOUND"


def test_list_templates_sorted_with_status(world):
    names = [(t["name"], t["status"]) for t in list_templates(world)]
    assert names == [("payment_reminder_v2", "APPROVED"), ("payment_reminder_v3", "REJECTED")]


def test_list_messages_filters_by_status_and_since(world):
    send_reminder(world, customer_id=1, now=utc(2026, 11, 20, 10, 0))
    send_reminder(world, customer_id=2, now=utc(2026, 12, 2, 10, 0))
    recent = list_messages(world, since=utc(2026, 12, 1, 0, 0))
    assert [m["customer_id"] for m in recent] == [2]
    assert list_messages(world, status="FAILED") == []
