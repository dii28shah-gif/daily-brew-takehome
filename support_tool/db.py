# support_tool/db.py: SQLite loader, indexed search, flags, and reply templates.
from contextlib import closing
import csv
import os
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ORDERS_CSV = os.path.join(BASE_DIR, "orders.csv")
TICKETS_CSV = os.path.join(BASE_DIR, "tickets.csv")
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "support.db")
STUCK_DAYS = 7


def get_connection(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with dictionary-style row access."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(
    db_path: str = DEFAULT_DB_PATH,
    orders_csv: str = ORDERS_CSV,
    tickets_csv: str = TICKETS_CSV,
) -> None:
    """Create indexed SQLite tables and load orders.csv and tickets.csv."""
    with closing(get_connection(db_path)) as conn, conn:
        conn.executescript(
            """
            DROP TABLE IF EXISTS orders;
            DROP TABLE IF EXISTS tickets;

            CREATE TABLE orders (
                order_id TEXT PRIMARY KEY,
                customer_phone TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                courier TEXT NOT NULL,
                awb TEXT NOT NULL,
                pincode TEXT NOT NULL,
                items TEXT NOT NULL,
                total INTEGER NOT NULL
            );
            CREATE INDEX idx_orders_awb ON orders(awb);
            CREATE INDEX idx_orders_phone_created
                ON orders(customer_phone, created_at DESC);

            CREATE TABLE tickets (
                ticket_id TEXT PRIMARY KEY,
                customer_phone TEXT NOT NULL,
                created_at TEXT NOT NULL,
                channel TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE INDEX idx_tickets_phone_status
                ON tickets(customer_phone, status);
            """
        )

        with open(orders_csv, encoding="utf-8", newline="") as f:
            order_rows = [
                (
                    r["order_id"].strip(),
                    str(r["customer_phone"]).strip(),
                    r["customer_name"].strip(),
                    r["created_at"].strip(),
                    r["status"].strip().lower(),
                    r["courier"].strip(),
                    r["awb"].strip(),
                    str(r["pincode"]).strip(),
                    r["items"].strip(),
                    int(r["total"]),
                )
                for r in csv.DictReader(f)
            ]
        conn.executemany(
            """
            INSERT INTO orders (
                order_id, customer_phone, customer_name, created_at,
                status, courier, awb, pincode, items, total
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            order_rows,
        )

        with open(tickets_csv, encoding="utf-8", newline="") as f:
            ticket_rows = [
                (
                    r["ticket_id"].strip(),
                    str(r["customer_phone"]).strip(),
                    r["created_at"].strip(),
                    r["channel"].strip(),
                    r["message"].strip(),
                    r["status"].strip().lower(),
                )
                for r in csv.DictReader(f)
            ]
        conn.executemany(
            """
            INSERT INTO tickets (
                ticket_id, customer_phone, created_at, channel, message, status
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            ticket_rows,
        )


def is_order_stuck(
    order: dict[str, Any], as_of: Optional[datetime] = None
) -> bool:
    """Return True if an order is still 'shipped' > 7 days after created_at."""
    if order.get("status") != "shipped":
        return False
    now = as_of or datetime.now()
    created = datetime.fromisoformat(order["created_at"])
    return (now - created) > timedelta(days=STUCK_DAYS)


def _format_order(
    row: sqlite3.Row, as_of: Optional[datetime] = None
) -> dict[str, Any]:
    """Convert an order row to a dict and clear courier/awb for packed orders."""
    order = dict(row)
    if order["status"] == "packed":
        order["courier"] = ""
        order["awb"] = ""
    order["is_stuck"] = is_order_stuck(order, as_of=as_of)
    return order


def suggest_reply(order: Optional[dict[str, Any]]) -> str:
    """Build an editable reply from latest order status without promising refunds."""
    if order is None:
        return (
            "Hi, we could not find an order linked to your phone number. "
            "Please share your order ID so our support team can check this right away."
        )

    name = order["customer_name"]
    order_id = order["order_id"]
    items = order["items"]
    status = order["status"]
    courier = order["courier"]
    awb = order["awb"]

    if status == "packed":
        return (
            f"Hi {name}, your order {order_id} ({items}) is currently packed and "
            "awaiting courier pickup. Courier and tracking details will be shared "
            "once it ships."
        )
    if status == "shipped":
        if order.get("is_stuck"):
            return (
                f"Hi {name}, your order {order_id} ({items}) was shipped via "
                f"{courier} (AWB: {awb}) and appears delayed in transit. We are "
                f"checking with {courier} right away and will update you shortly."
            )
        return (
            f"Hi {name}, your order {order_id} ({items}) is on the way via "
            f"{courier} (AWB: {awb}). Delivery typically takes 3–7 business days "
            "depending on your pin code."
        )
    if status == "delivered":
        return (
            f"Hi {name}, your order {order_id} ({items}) is marked delivered via "
            f"{courier} (AWB: {awb}). If you have not received it, please check "
            "around your address or security desk and let us know so we can "
            "investigate with the courier."
        )
    if status == "returned":
        return (
            f"Hi {name}, your order {order_id} ({items}) via {courier} "
            f"(AWB: {awb}) was returned to origin. Please confirm your delivery "
            "details so our team can assist with the next steps."
        )
    return (
        f"Hi {name}, our support team is reviewing your order {order_id} "
        "and will get back to you shortly."
    )


def search_customer_orders(
    query: str,
    db_path: str = DEFAULT_DB_PATH,
    as_of: Optional[datetime] = None,
) -> dict[str, Any]:
    """Search by phone, order ID, or AWB; return all of that customer's orders."""
    q = query.strip()
    if not q:
        return {"found": False, "message": "Please enter a phone number, order ID, or AWB.", "orders": []}

    with closing(get_connection(db_path)) as conn, conn:
        phone: Optional[str] = None
        matched_order_id: Optional[str] = None

        q_upper = q.upper()
        row = conn.execute(
            "SELECT order_id, customer_phone FROM orders WHERE order_id = ?",
            (q_upper,),
        ).fetchone()
        if row:
            phone = row["customer_phone"]
            matched_order_id = row["order_id"]

        if phone is None:
            row = conn.execute(
                "SELECT order_id, customer_phone FROM orders WHERE awb = ?",
                (q_upper,),
            ).fetchone()
            if row:
                phone = row["customer_phone"]
                matched_order_id = row["order_id"]

        if phone is None:
            row = conn.execute(
                "SELECT customer_phone FROM orders WHERE customer_phone = ? LIMIT 1",
                (q,),
            ).fetchone()
            if row:
                phone = row["customer_phone"]

        if phone is None:
            return {
                "found": False,
                "message": f"No customer or order found for '{q}'.",
                "orders": [],
            }

        order_rows = conn.execute(
            """
            SELECT * FROM orders
            WHERE customer_phone = ?
            ORDER BY created_at DESC, order_id DESC
            """,
            (phone,),
        ).fetchall()
        orders = [_format_order(r, as_of=as_of) for r in order_rows]

        open_count_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM tickets WHERE customer_phone = ? AND status = 'open'",
            (phone,),
        ).fetchone()
        open_ticket_count = int(open_count_row["cnt"]) if open_count_row else 0

    return {
        "found": True,
        "customer_phone": phone,
        "customer_name": orders[0]["customer_name"],
        "matched_order_id": matched_order_id,
        "open_ticket_count": open_ticket_count,
        "multiple_open_tickets": open_ticket_count > 1,
        "orders": orders,
    }


def list_open_tickets(
    db_path: str = DEFAULT_DB_PATH,
    as_of: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    """Return all open tickets with latest order, suggested reply, and flags."""
    with closing(get_connection(db_path)) as conn, conn:
        ticket_rows = conn.execute(
            "SELECT * FROM tickets WHERE status = 'open' ORDER BY created_at DESC, ticket_id DESC"
        ).fetchall()
        counts_rows = conn.execute(
            "SELECT customer_phone, COUNT(*) AS cnt FROM tickets WHERE status = 'open' GROUP BY customer_phone"
        ).fetchall()
        open_counts = {r["customer_phone"]: int(r["cnt"]) for r in counts_rows}

        result: list[dict[str, Any]] = []
        for t_row in ticket_rows:
            ticket = dict(t_row)
            phone = ticket["customer_phone"]
            order_rows = conn.execute(
                """
                SELECT * FROM orders
                WHERE customer_phone = ?
                ORDER BY created_at DESC, order_id DESC
                """,
                (phone,),
            ).fetchall()
            orders = [_format_order(r, as_of=as_of) for r in order_rows]
            latest_order = orders[0] if orders else None
            older_stuck = [o for o in orders[1:] if o["is_stuck"]]

            open_count = open_counts.get(phone, 1)
            result.append(
                {
                    "ticket_id": ticket["ticket_id"],
                    "customer_phone": phone,
                    "created_at": ticket["created_at"],
                    "channel": ticket["channel"],
                    "message": ticket["message"],
                    "status": ticket["status"],
                    "open_ticket_count": open_count,
                    "multiple_open_tickets": open_count > 1,
                    "latest_order": latest_order,
                    "older_stuck_orders": older_stuck,
                    "suggested_reply": suggest_reply(latest_order),
                }
            )
    return result
