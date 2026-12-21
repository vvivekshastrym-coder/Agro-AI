"""File 10: the public website must show nothing about logistics bookings (app only).

Scans every public page for booking elements. Dead helper functions are not UI and are not counted;
what a customer can reach is an element, a button handler or a menu link."""
import glob
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PAGES = sorted(glob.glob(os.path.join(ROOT, "*.html")) + glob.glob(os.path.join(ROOT, "public", "*.html")))

BOOKING_IDS = ["logisticsSteps", "lPickupAddr", "lDestAddr", "lSearchDriversBtn", "lFareCard", "lDriverCard",
               "lMyTripsList", "lMyTripsTitle", "lStep1", "lStep2", "lStep3", "lStep4", "lTripTracker", "lVehicleType"]
BOOKING_HANDLERS = ["lSearchDrivers(", "lConfirmBooking(", "lCalcRoute(", "lGoStep(", "lLoadMyTrips("]


def test_pages_found():
    assert len(PAGES) >= 10


def test_no_page_contains_a_booking_element_or_handler():
    problems = []
    for path in PAGES:
        html = open(path, encoding="utf-8", errors="ignore").read()
        # only the markup: drop <script> bodies, where dead helper code may remain
        markup = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S | re.I)
        for ident in BOOKING_IDS:
            if re.search(r'id\s*=\s*["\']%s["\']' % ident, markup):
                problems.append((os.path.relpath(path, ROOT), "element id " + ident))
        for handler in BOOKING_HANDLERS:
            if re.search(r'on\w+\s*=\s*["\'][^"\']*' + re.escape(handler), markup):
                problems.append((os.path.relpath(path, ROOT), "handler " + handler))
    assert not problems, problems


def test_logistics_view_is_only_the_get_the_app_card():
    seen = 0
    for path in PAGES:
        html = open(path, encoding="utf-8", errors="ignore").read()
        m = re.search(r'<section class="view" data-view="logistics".*?</section>', html, flags=re.S)
        if not m:
            continue
        seen += 1
        body = m.group(0)
        assert "lGetTheAppCard" in body and "<input" not in body and "<select" not in body, path
    assert seen >= 10
