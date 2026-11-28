"""Every events lifecycle name the app fires has an email template for both audiences.

Four approval-flow names (pending approval, waitlisted, approved, rejected) were catalogued
and fired but missing from the registry, so with the Events email channel on their staff
emails raised KeyError in render() and were dropped silently.
"""
from apps.integrations.email_templates_registry import get_entry
from apps.integrations.models import NotificationFeature
from apps.integrations.notification_catalog import FEATURE_EVENTS


def test_every_fired_events_name_has_staff_and_requester_templates():
    missing = [
        (audience, name)
        for name in FEATURE_EVENTS[NotificationFeature.EVENTS]
        for audience in ("staff", "requester")
        if get_entry("events", audience, name) is None
    ]
    assert missing == []
