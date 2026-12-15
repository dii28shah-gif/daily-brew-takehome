# support_tool/app.py: FastAPI internal support tool for "Where is my order?" (Part C).
from contextlib import asynccontextmanager
import os
from typing import Any

import uvicorn
from fastapi import FastAPI, Query
from fastapi.responses import FileResponse

try:
    from support_tool import db
except ImportError:
    import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = db.DEFAULT_DB_PATH


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Load orders.csv and tickets.csv into SQLite on startup."""
    db.init_db(db_path=DB_PATH)
    yield


app = FastAPI(title="Daily Brew Support Tool (Part C)", lifespan=lifespan)


@app.get("/")
def index() -> FileResponse:
    """Serve the single-page HTML interface."""
    return FileResponse(os.path.join(BASE_DIR, "index.html"))


@app.get("/api/search")
def search(q: str = Query(default="")) -> dict[str, Any]:
    """Look up customer orders by phone, order ID, or AWB, newest first."""
    return db.search_customer_orders(q, db_path=DB_PATH)


@app.get("/api/tickets")
def tickets() -> dict[str, Any]:
    """Return open tickets with latest order, flags, and editable reply."""
    return {"tickets": db.list_open_tickets(db_path=DB_PATH)}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8001)
