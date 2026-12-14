"""Exercise only the disposable training server."""

import os, tempfile, threading
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from payer_iq import create_app

with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    server = make_server("127.0.0.1", 0, create_app(demo_db=tmp + "/db"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    browser = pw.chromium.launch(
        executable_path=os.getenv("CHROME_BIN"), args=["--no-sandbox"]
    )
    page = browser.new_page(viewport={"width": 1280, "height": 920})
    page.set_default_timeout(4500)
    page.on("dialog", lambda d: d.accept())
    page.goto("http://127.0.0.1:" + str(server.server_port))
    page.get_by_text("Try a risk evaluation").click()
    with page.expect_download() as brief:
        page.locator("#brief").click()
    assert "New errors" in brief.value.path().read_text()
    page.locator("#riskPlan input[name=minutes]").fill("10")
    assert not page.locator("#brief").count()
    page.click("#portfolio")
    page.get_by_text("Use sample month").click()
    page.locator('[data-category="finance"]').first.wait_for()
    page.locator("#metricView").select_option("finance")
    assert page.locator('[data-category="quality"]:visible').count() == 0
    assert page.locator('[data-category="finance"]:visible').count() == 2
    page.locator("#monthFilter input[name=measure]").fill("absent")
    page.get_by_text("Apply filters").click()
    page.get_by_text("No months match this view.").wait_for()
    page.get_by_text("Clear filters").click()
    page.get_by_text("Model a gap closure program").click()
    page.get_by_text("Run scenario").click()
    page.get_by_text("80 estimated closures", exact=False).wait_for()
    page.get_by_text("Simulation Lab", exact=True).click()
    page.locator("#labForm button").first.click()
    page.locator("#labExport").wait_for(timeout=45000)
    with page.expect_download() as sim:
        page.locator("#labExport").click()
    import json

    lab = json.loads(sim.value.path().read_text())
    assert (
        lab["synthetic"]
        and not lab["production_approved"]
        and len(lab["engines"]) == 10
    )
    print("PASS ten simulation engines")
    page.get_by_text("Load training cohort").click()
    page.locator("mark").wait_for()
    page.select_option("#profile select", "director")
    page.fill("[name=ticket] >> nth=0", "protocol")
    page.get_by_text("Approve protocol").click()
    page.get_by_text("Reading", exact=True).wait_for()
    page.set_viewport_size({"width": 390, "height": 844})
    page.select_option("#profile select", "reader1")
    page.wait_for_selector("select[name=member]")
    assert not page.locator("dl").count()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    for role in ("reader1", "reader2"):
        if role == "reader2":
            page.select_option("#profile select", role)
        for i in range(12):
            page.wait_for_selector("select[name=member]")
            member = page.input_value("select[name=member]")
            page.select_option(
                "select[name=label]", "Gap" if int(member[1:]) <= 6 else "Met"
            )
            page.fill("input[name=ticket]", "fixture")
            with page.expect_response(
                lambda r: "/studies" in r.url and r.request.method == "GET"
            ) as resp:
                page.get_by_text("Save final reading").click()
            assert resp.value.ok
            (
                page.wait_for_selector("select[name=label]", state="hidden")
                if i == 11
                else page.wait_for_function(
                    "document.querySelector('select[name=label]').value===''"
                )
            )
    page.get_by_text("Held", exact=True).wait_for()
    page.select_option("#profile select", "director")
    page.wait_for_selector("table:visible")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    with page.expect_download() as file:
        page.get_by_text("Download aggregate evidence").click()
    assert '"M1"' not in file.value.path().read_text()
    page.locator("[data-verify]").set_input_files(
        dict(
            name="evidence.json",
            mimeType="application/json",
            buffer=file.value.path().read_bytes(),
        )
    )
    page.get_by_text("Verified against the current study.", exact=False).wait_for()
    page.locator('form[data-action="stop"] input').fill("withdrawn")
    page.get_by_text("Stop study", exact=True).click()
    page.get_by_text("Stopped", exact=True).wait_for()
    assert page.locator("[data-export],[data-verify]").count() == 0
    print("PASS verification and withdrawal")
    print("PASS desktop + mobile, 24 blinded reads, synthetic hold, aggregate export")
    # Exercise the sponsor UI separately with a synthetic HTTP fixture.
    with page.expect_response(lambda r: "/studies" in r.url) as response:
        page.reload()
    listing = response.value.json()
    card = listing["studies"][0]
    card["phase"] = "Accepted"
    card["scope"]["baseline"] = "a" * 64
    listing.update(demo=False, role="sponsor")
    page.route("**/studies?*", lambda route: route.fulfill(json=listing))
    page.route(
        "**/pilot",
        lambda route: route.fulfill(
            json=dict(
                cases=300,
                baseline_errors=15,
                iq_errors=6,
                corrected=10,
                introduced=1,
                both_wrong=5,
                review_seconds_saved=3600,
                estimated_net_cents=-1000,
            )
        ),
    )
    page.reload()
    page.get_by_text("Pilot performance").click()
    page.locator('[data-action="pilot"] input').set_input_files(
        dict(name="fixture.json", mimeType="application/json", buffer=b"{}")
    )
    page.get_by_text("Compare with payer baseline").click()
    page.get_by_text("15 baseline errors", exact=False).wait_for()
    assert "-$10.00" in page.locator("[data-pilot]").inner_text()
    print("PASS pilot comparison UI fixture")
    browser.close()
    server.shutdown()
