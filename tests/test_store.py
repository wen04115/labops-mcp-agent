import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from mcp_servers import db


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.connection = db.connect(Path(self.tmp.name) / "labops.sqlite")
        db.reset_demo(self.connection)

    def tearDown(self):
        self.connection.close()
        self.tmp.cleanup()

    def tomorrow(self):
        return (date.today() + timedelta(days=1)).isoformat()

    def test_equipment_listing_and_eligibility(self):
        listing = db.list_equipment(self.connection, query="显微镜")
        self.assertTrue(listing["ok"])
        self.assertEqual(listing["count"], 1)

        eligible = db.check_eligibility(self.connection, "u1", "eq-microscope")
        self.assertTrue(eligible["ok"])
        self.assertTrue(eligible["eligible"])
        self.assertEqual(eligible["missing_certifications"], [])

        missing = db.check_eligibility(self.connection, "u1", "eq-centrifuge")
        self.assertFalse(missing["eligible"])
        self.assertEqual(missing["missing_certifications"], ["centrifuge"])

        maintenance = db.check_eligibility(self.connection, "u2", "eq-3dprinter")
        self.assertFalse(maintenance["eligible"])
        self.assertIn("maintenance", maintenance["message"])

    def test_slots_reflect_existing_bookings(self):
        result = db.list_available_slots(
            self.connection, "eq-microscope", self.tomorrow()
        )
        self.assertTrue(result["ok"])
        slots = {slot["start"]: slot for slot in result["slots"]}
        self.assertFalse(slots["10:00"]["available"])
        self.assertFalse(slots["16:00"]["available"])
        self.assertTrue(slots["08:00"]["available"])
        self.assertTrue(slots["12:00"]["available"])

    def test_create_booking_checks_overlap_and_certification(self):
        conflict = db.create_booking(
            self.connection,
            "u1",
            "eq-microscope",
            self.tomorrow(),
            "10:00",
            "测试预约",
        )
        self.assertFalse(conflict["ok"])
        self.assertEqual(conflict["code"], "slot_conflict")

        missing_cert = db.create_booking(
            self.connection,
            "u1",
            "eq-centrifuge",
            self.tomorrow(),
            "08:00",
            "测试预约",
        )
        self.assertFalse(missing_cert["ok"])
        self.assertEqual(missing_cert["code"], "not_eligible")

        created = db.create_booking(
            self.connection,
            "u1",
            "eq-microscope",
            self.tomorrow(),
            "12:00",
            "测试预约",
        )
        self.assertTrue(created["ok"])
        self.assertEqual(created["booking"]["start_time"], "12:00")
        self.assertEqual(created["booking"]["end_time"], "14:00")

        second = db.create_booking(
            self.connection,
            "u1",
            "eq-microscope",
            self.tomorrow(),
            "12:00",
            "重复预约",
        )
        self.assertFalse(second["ok"])
        self.assertEqual(second["code"], "slot_conflict")

    def test_cancel_and_reschedule_enforce_ownership(self):
        booking = db.create_booking(
            self.connection,
            "u1",
            "eq-microscope",
            self.tomorrow(),
            "12:00",
            "测试预约",
        )["booking"]

        forbidden = db.cancel_booking(self.connection, "u2", booking["id"])
        self.assertFalse(forbidden["ok"])
        self.assertEqual(forbidden["code"], "forbidden")

        cancelled = db.cancel_booking(self.connection, "u1", booking["id"])
        self.assertTrue(cancelled["ok"])
        self.assertEqual(cancelled["booking"]["status"], "cancelled")

        again = db.cancel_booking(self.connection, "u1", booking["id"])
        self.assertFalse(again["ok"])
        self.assertEqual(again["code"], "invalid_status")

        rescheduled = db.reschedule_booking(
            self.connection,
            "u1",
            booking["id"],
            self.tomorrow(),
            "14:00",
        )
        self.assertFalse(rescheduled["ok"])

    def test_reschedule_owns_booking(self):
        booking = db.create_booking(
            self.connection,
            "u1",
            "eq-microscope",
            self.tomorrow(),
            "12:00",
            "测试预约",
        )["booking"]

        moved = db.reschedule_booking(
            self.connection,
            "u1",
            booking["id"],
            (date.today() + timedelta(days=2)).isoformat(),
            "08:00",
        )
        self.assertTrue(moved["ok"])
        self.assertEqual(moved["booking"]["start_time"], "08:00")
        self.assertEqual(moved["booking"]["booking_date"], (date.today() + timedelta(days=2)).isoformat())

    def test_write_operations_are_audited(self):
        booking = db.create_booking(
            self.connection,
            "u1",
            "eq-microscope",
            self.tomorrow(),
            "12:00",
            "审计测试",
        )["booking"]
        db.cancel_booking(self.connection, "u1", booking["id"])

        logs = db.list_audit_logs(
            self.connection, actor_user_id="u1", limit=20
        )
        actions = [item["action"] for item in logs]
        self.assertIn("booking.created", actions)
        self.assertIn("booking.cancelled", actions)
        created = next(item for item in logs if item["action"] == "booking.created")
        self.assertEqual(created["actor_user_id"], "u1")
        self.assertEqual(created["actor_username"], "linxiao")
        self.assertEqual(created["details"]["equipment_id"], "eq-microscope")

        second = db.create_booking(
            self.connection,
            "u1",
            "eq-microscope",
            self.tomorrow(),
            "14:00",
            "改期审计",
        )["booking"]
        db.reschedule_booking(
            self.connection,
            "u1",
            second["id"],
            (date.today() + timedelta(days=2)).isoformat(),
            "08:00",
        )
        logs = db.list_audit_logs(
            self.connection, actor_user_id="u1", limit=20
        )
        self.assertIn("booking.rescheduled", [item["action"] for item in logs])


if __name__ == "__main__":
    unittest.main()
