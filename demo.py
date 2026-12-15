# demo.py: Unified FastAPI demo app serving Part B (/brew-buddy), Part C (/support), and Part A (/product).
from contextlib import asynccontextmanager
import os

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import app as brew_buddy_app, is_public_demo
from support_tool import db as support_db
from support_tool.app import app as support_app

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PRODUCT_DIR = os.path.join(BASE_DIR, "product_page")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Ensure repo root cwd for relative eval paths and rebuild support.db on startup."""
    if not os.path.exists("config/prices.json") and os.path.exists(
        os.path.join(BASE_DIR, "config", "prices.json")
    ):
        os.chdir(BASE_DIR)
    support_db.init_db(db_path=support_db.DEFAULT_DB_PATH)
    yield


app = FastAPI(title="Daily Brew — Unified Demo", lifespan=lifespan)


def _render_home_html() -> str:
    """Return a clean home page linking to all three Daily Brew modules."""
    demo_note = (
        '<p class="demo-note">Public demo mode (<code>PUBLIC_DEMO=1</code>): '
        "saved results only; Ask live is disabled.</p>"
        if is_public_demo()
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Daily Brew — Demo Hub</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, sans-serif;
      background: #f6f1e7;
      color: #2b1d14;
      line-height: 1.5;
    }}
    main {{
      max-width: 720px;
      margin: 0 auto;
      padding: 32px 16px;
    }}
    h1 {{ margin: 0 0 8px; font-size: 1.75rem; }}
    .sub {{ margin: 0 0 20px; color: #6a5244; }}
    .demo-note {{
      padding: 10px 14px;
      border-radius: 8px;
      background: #efe3cf;
      border: 1px solid #d4bfa0;
      margin: 0 0 20px;
      font-size: 0.95rem;
    }}
    .cards {{ display: grid; gap: 14px; }}
    .card {{
      display: block;
      padding: 16px 18px;
      background: #fffdf9;
      border: 1px solid #dfd3c3;
      border-radius: 10px;
      text-decoration: none;
      color: inherit;
    }}
    .card:hover {{ border-color: #7c4a27; }}
    .card h2 {{ margin: 0 0 4px; font-size: 1.1rem; color: #7c4a27; }}
    .card p {{ margin: 0; color: #5c4738; font-size: 0.95rem; }}
  </style>
</head>
<body>
  <main>
    <h1>Daily Brew — Demo Hub</h1>
    <p class="sub">Choose one of the three Daily Brew modules below.</p>
    {demo_note}
    <div class="cards">
      <a class="card" href="/brew-buddy/">
        <h2>/brew-buddy — Brew Buddy Support Receipts (Part B)</h2>
        <p>Baseline vs. optimized Gemini customer support receipts, token/cost summary, and Ask live counter.</p>
      </a>
      <a class="card" href="/support/">
        <h2>/support — Where Is My Order? Tool (Part C)</h2>
        <p>Internal SQLite order lookup, open support tickets, stuck-shipment highlights, and reply drafts.</p>
      </a>
      <a class="card" href="/product/?product=classic">
        <h2>/product — Product Page &amp; Offer Banner (Part A)</h2>
        <p>JSON-driven Classic &amp; Hazelnut cold brew pages with date-gated offer banner.</p>
      </a>
    </div>
  </main>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def home() -> HTMLResponse:
    """Serve the simple demo landing page linking to all three apps."""
    return HTMLResponse(content=_render_home_html())


# Trailing-slash redirects so relative asset/API paths work cleanly under mounts.
@app.get("/brew-buddy", include_in_schema=False)
def redirect_brew_buddy() -> RedirectResponse:
    return RedirectResponse(url="/brew-buddy/")


@app.get("/support", include_in_schema=False)
def redirect_support() -> RedirectResponse:
    return RedirectResponse(url="/support/")


@app.get("/product", include_in_schema=False)
def redirect_product() -> RedirectResponse:
    return RedirectResponse(url="/product/")


app.mount("/brew-buddy", brew_buddy_app)
app.mount("/support", support_app)
app.mount("/product", StaticFiles(directory=PRODUCT_DIR, html=True), name="product")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
