"""The booking phone number the app shows: a setting, checked on save, changed only through approval."""
import pytest

import test_logistics_core_phase1 as P
from test_logistics_core_phase1 import setup_module_state  # noqa: F401  (same setup)

client, API = P.client, P.API


def test_booking_phone_is_empty_until_set_then_reaches_the_app():
    sa = P._super()
    assert client.get(f"{API}/config").json()["booking_phone"] == ""
    P._gov(sa, "lg_settings", {"booking_phone": "+91 80 0000 0000"})
    try:
        assert client.get(f"{API}/config").json()["booking_phone"] == "+91 80 0000 0000"
    finally:
        P._gov(sa, "lg_settings", {"booking_phone": ""})


@pytest.mark.parametrize("bad", ["call us", "12345", "98765-43210; DROP", 9876543210])
def test_bad_booking_phone_is_refused(bad):
    sa = P._super()
    r = client.post("/api/admin/governance/changes", headers=sa,
                    json={"change_type": "lg_settings", "reason": "phone for bookings", "payload": {"booking_phone": bad}})
    assert r.status_code == 422, r.text
