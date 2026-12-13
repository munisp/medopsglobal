import unittest
from unittest.mock import patch
from test_app import main


class Mobile(unittest.TestCase):
    def test_aggregate_scope(self):
        c = main.app.test_client()
        for role in ("reader", "admin"):
            with patch.object(
                main, "identity", return_value=("mobile-" + role, "test", [role])
            ):
                response = c.get("/mobile/overview")
                self.assertEqual(response.status_code, 200)
                self.assertIn("no-store", response.headers["Cache-Control"])
                summary = response.json
                self.assertEqual(summary["metrics"], c.get("/api").json["metrics"])
                self.assertEqual("reviews" in summary, role == "admin")
                self.assertEqual(sum(x[1] for x in summary["reasons"]), 974500)
                self.assertEqual(sum(x[1] for x in summary["statuses"]), 4)
                for name in ["PT-100", "Ari", "Summit Health", "appeal", "history"]:
                    self.assertNotIn(name, response.get_data(as_text=True))
        with patch.object(
            main, "identity", return_value=("unpaid", "reader", ["reader"])
        ), patch.object(main, "issuer", "configured"), patch.object(
            main.billing, "products", return_value=[]
        ):
            self.assertEqual(c.get("/mobile/overview").status_code, 403)

    def test_install_assets(self):
        c = main.app.test_client()
        import json

        with c.get("/manifest.webmanifest") as manifest:
            for icon in json.loads(manifest.data)["icons"]:
                with c.get(icon["src"]) as response:
                    self.assertEqual(response.content_type, "image/png")
                    self.assertEqual(
                        int.from_bytes(response.data[16:20], "big"),
                        int(icon["sizes"].split("x")[0]),
                    )
