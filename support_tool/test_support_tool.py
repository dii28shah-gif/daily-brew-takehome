# support_tool/test_support_tool.py: unit tests for Part C SQLite, search, tickets, and UI.
from contextlib import closing
from datetime import datetime
import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from support_tool import app as support_app
from support_tool import db

AS_OF = datetime(2026, 12, 14, 9, 50, 0)


class TestSupportToolDb(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_support.db")
        db.init_db(db_path=self.db_path)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_schema_types_row_counts_and_index_query_plans(self):
        with closing(db.get_connection(self.db_path)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 1000
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 22
            )

            cols = {r["name"]: r["type"] for r in conn.execute("PRAGMA table_info(orders)")}
            self.assertEqual(cols["customer_phone"], "TEXT")

            idx_names = {r["name"] for r in conn.execute("PRAGMA index_list(orders)")}
            self.assertIn("idx_orders_awb", idx_names)
            self.assertIn("idx_orders_phone_created", idx_names)

            for sql, param in [
                ("SELECT * FROM orders WHERE order_id = ?", ("DB10231",)),
                ("SELECT * FROM orders WHERE awb = ?", ("DL883201",)),
                (
                    "SELECT * FROM orders WHERE customer_phone = ? ORDER BY created_at DESC",
                    ("9876500011",),
                ),
            ]:
                plan = " ".join(
                    r["detail"] for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", param)
                )
                self.assertIn("SEARCH orders USING", plan)
                self.assertNotIn("SCAN orders", plan)

    def test_search_by_phone_order_id_and_awb_newest_first(self):
        for q in ("9876500011", "DB10231", "db10231", "DL883201"):
            res = db.search_customer_orders(q, db_path=self.db_path, as_of=AS_OF)
            self.assertTrue(res["found"])
            self.assertEqual([o["order_id"] for o in res["orders"]], ["DB10233", "DB10231"])
            # Packed DB10233 has no courier or AWB; older DB10231 is stuck > 7 days.
            self.assertEqual(res["orders"][0]["courier"], "")
            self.assertEqual(res["orders"][0]["awb"], "")
            self.assertFalse(res["orders"][0]["is_stuck"])
            self.assertTrue(res["orders"][1]["is_stuck"])

        missing = db.search_customer_orders("NOPE999", db_path=self.db_path, as_of=AS_OF)
        self.assertFalse(missing["found"])
        self.assertIn("No customer or order found", missing["message"])

    def test_open_tickets_flags_older_stuck_and_never_promises_refund(self):
        tickets = db.list_open_tickets(db_path=self.db_path, as_of=AS_OF)
        by_id = {t["ticket_id"]: t for t in tickets}

        # T501 (Asha R): latest is packed DB10233, older DB10231 is stuck -> warning!
        t501 = by_id["T501"]
        self.assertEqual(t501["latest_order"]["order_id"], "DB10233")
        self.assertEqual([o["order_id"] for o in t501["older_stuck_orders"]], ["DB10231"])
        self.assertNotIn("Delhivery", t501["suggested_reply"])
        self.assertNotIn("AWB", t501["suggested_reply"])

        # T502 (Meera S asks for refund on returned DB10234): never promise refund.
        t502 = by_id["T502"]
        self.assertEqual(t502["latest_order"]["status"], "returned")
        self.assertNotIn("refund", t502["suggested_reply"].lower())

        # T503 & T504 share phone 9100112567 -> flagged multiple open tickets.
        self.assertTrue(by_id["T503"]["multiple_open_tickets"])
        self.assertEqual(by_id["T503"]["open_ticket_count"], 2)

        # Delivered and shipped replies also never promise refunds.
        delivered_reply = db.suggest_reply(
            {
                "customer_name": "Rohit",
                "order_id": "DB10232",
                "items": "Beans 250g x2",
                "status": "delivered",
                "courier": "BlueDart",
                "awb": "BD772110",
                "is_stuck": False,
            }
        )
        self.assertIn("BD772110", delivered_reply)
        self.assertNotIn("refund", delivered_reply.lower())


class TestSupportToolApiAndHtml(unittest.TestCase):
    def test_fastapi_endpoints_and_safe_html(self):
        with TestClient(support_app.app) as client:
            home = client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn("textContent", home.text)
            self.assertNotIn("innerHTML", home.text)

            search = client.get("/api/search", params={"q": "DL883201"})
            self.assertEqual(search.status_code, 200)
            self.assertTrue(search.json()["found"])

            tickets = client.get("/api/tickets")
            self.assertEqual(tickets.status_code, 200)
            self.assertEqual(len(tickets.json()["tickets"]), 22)


if __name__ == "__main__":
    unittest.main()
