# tests/test_demo.py: Offline tests for unified demo.py, mounts, startup DB build, and PUBLIC_DEMO=1.
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as brew_buddy_web
import baseline
import demo
from support_tool import app as support_web, db as support_db


class TestUnifiedDemo(unittest.TestCase):
    def test_demo_home_redirects_and_all_mounted_routes_work(self):
        # Remove support.db before startup (if present) to verify demo lifespan builds it.
        if os.path.exists(support_db.DEFAULT_DB_PATH):
            os.remove(support_db.DEFAULT_DB_PATH)

        with patch.object(
            baseline, "call_llm", side_effect=AssertionError("No API call allowed")
        ):
            with TestClient(demo.app) as client:
                self.assertTrue(os.path.exists(support_db.DEFAULT_DB_PATH))

                home = client.get("/")
                self.assertEqual(home.status_code, 200)
                self.assertIn('href="/brew-buddy"', home.text)
                self.assertIn('href="/support"', home.text)
                self.assertIn('href="/product"', home.text)
                self.assertNotIn("/product", demo._render_home_html(has_product=False))

                for prefix in ("/brew-buddy", "/support", "/product"):
                    redir = client.get(prefix, follow_redirects=False)
                    self.assertIn(redir.status_code, (302, 307))
                    self.assertEqual(redir.headers["location"], f"{prefix}/")
                    self.assertEqual(client.get(prefix, follow_redirects=True).status_code, 200)

                # Part B: /brew-buddy/
                bb_page = client.get("/brew-buddy/")
                self.assertEqual(bb_page.status_code, 200)
                self.assertIn('href="/support/"', bb_page.text)
                self.assertIn('href="/product/?product=classic"', bb_page.text)
                self.assertEqual(client.get("/brew-buddy/static/style.css").status_code, 200)
                self.assertEqual(client.get("/brew-buddy/static/app.js").status_code, 200)
                res = client.get("/brew-buddy/api/results")
                self.assertEqual(res.status_code, 200)
                data = res.json()
                self.assertEqual(len(data["items"]), 15)

                # Part C: /support/
                sup_page = client.get("/support/")
                self.assertEqual(sup_page.status_code, 200)
                self.assertIn('href="/brew-buddy/"', sup_page.text)
                self.assertIn('href="/product/?product=classic"', sup_page.text)
                tickets = client.get("/support/api/tickets")
                self.assertEqual(tickets.status_code, 200)
                self.assertEqual(len(tickets.json()["tickets"]), 22)
                search = client.get("/support/api/search", params={"q": "DB10231"})
                self.assertEqual(search.status_code, 200)
                self.assertTrue(search.json()["found"])

                # Part A: /product/
                prod_page = client.get("/product/")
                self.assertEqual(prod_page.status_code, 200)
                self.assertIn('href="/brew-buddy/"', prod_page.text)
                self.assertIn('href="/support/"', prod_page.text)
                self.assertEqual(client.get("/product/style.css").status_code, 200)
                self.assertEqual(client.get("/product/app.js").status_code, 200)
                self.assertEqual(client.get("/product/banner.json").status_code, 200)
                self.assertEqual(client.get("/product/products/classic.json").status_code, 200)
                self.assertEqual(client.get("/product/products/hazelnut.json").status_code, 200)

    def test_ask_live_enabled_even_with_public_demo_env_and_relative_paths(self):
        def fake_call_llm(system, user, model=None):
            baseline.rate_limit_excluded_s = 0.0
            return "Cold brew stays fresh 7 days.", 120, 25

        with patch.dict(
            os.environ,
            {
                "PUBLIC_DEMO": "1",
                "GEMINI_API_KEY": "fake-key",
                "BIG_MODEL": "gemini-3.8-flash",
                "SMALL_MODEL": "gemini-3.1-flash-lite",
            },
        ):
            with patch.object(baseline, "call_llm", side_effect=fake_call_llm):
                with TestClient(demo.app) as client:
                    results = client.get("/brew-buddy/api/results")
                    self.assertEqual(results.status_code, 200)
                    self.assertNotIn("public_demo", results.json())

                    ask = client.post(
                        "/brew-buddy/api/ask",
                        json={"question": "How long does cold brew last?"},
                    )
                    self.assertEqual(ask.status_code, 200)
                    self.assertEqual(
                        ask.json()["receipt"]["answer"],
                        "Cold brew stays fresh 7 days.",
                    )

        with open("static/app.js", encoding="utf-8") as f:
            js_code = f.read()
        self.assertIn('fetch("api/results")', js_code)
        self.assertIn('fetch("api/ask"', js_code)
        self.assertIn("answers not scored yet", js_code)
        self.assertIn("improved run incomplete", js_code)

        with open("static/index.html", encoding="utf-8") as f:
            html_code = f.read()
        self.assertIn('href="static/style.css"', html_code)
        self.assertIn('src="static/app.js"', html_code)

        with open(os.path.join("support_tool", "index.html"), encoding="utf-8") as f:
            support_html = f.read()
        self.assertIn('fetch("api/tickets")', support_html)
        self.assertIn('fetch("api/search?q="', support_html)

    def test_standalone_apps_still_work_at_root(self):
        with TestClient(brew_buddy_web.app) as b_client:
            self.assertEqual(b_client.get("/").status_code, 200)
            self.assertEqual(b_client.get("/api/results").status_code, 200)
        with TestClient(support_web.app) as s_client:
            self.assertEqual(s_client.get("/").status_code, 200)
            self.assertEqual(s_client.get("/api/tickets").status_code, 200)


if __name__ == "__main__":
    unittest.main()
