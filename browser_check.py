import os, subprocess, tempfile, time, json
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(
        executable_path=os.getenv("CHROME_BIN"), args=["--no-sandbox"]
    )
    for d, port, width in [(".", 8111, 1280), (".", 8111, 390)]:
        with tempfile.TemporaryDirectory() as tmp:
            api = subprocess.Popen(
                [
                    __import__("sys").executable,
                    "-m",
                    "gunicorn",
                    "--no-control-socket",
                    "-b",
                    "127.0.0.1:8099",
                    "main:app",
                ],
                cwd=d,
                env=dict(os.environ, DB=tmp + "/trial.db"),
            )
            gate = subprocess.Popen(["./gateway"], cwd=d)
            try:
                time.sleep(1)
                page = b.new_page(viewport=dict(width=width, height=900))
                page.set_default_timeout(3000)
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto("http://127.0.0.1:" + str(port))
                page.wait_for_selector(".row")

                assert page.evaluate("document.body.scrollWidth<=innerWidth")
                page.click('.barItem[data-value="Summit Health"]')
                assert page.locator("#rows .row").count() == 1
                page.click("#clear")
                page.select_option("#dimension", "owner")
                page.click('[data-field="owner"][data-value="Ari"]')
                assert page.locator("#rows .row").count() == 2
                page.click("#clear")
                for perspective in [
                    "Finance",
                    "Clinical",
                    "Quality",
                    "Operations",
                    "Revenue",
                ]:
                    page.select_option("#perspective", perspective)
                    assert page.locator("#stats button").count() == 4
                    assert page.evaluate("document.body.scrollWidth<=innerWidth")
                page.keyboard.press("Control+k")
                page.fill("#query", "PT-100")
                page.keyboard.press("Enter")
                assert page.locator("#panel h2").inner_text() == "PT-100"
                assert page.evaluate("navigator.serviceWorker.ready.then(()=>true)")
                assert page.evaluate("caches.keys()") == []

                def act(k, *values):
                    page.locator(
                        "[data-act=" + k + "], [data-op=" + k + "]"
                    ).first.click()
                    page.wait_for_selector("dialog[open]")
                    if k == "iq_code":
                        original = json.loads(
                            Path("web/review-examples.json").read_text()
                        )["iq_chart"]
                        original["claim"] = page.evaluate(
                            "state.suite.intelligence.charts[0].claim"
                        )
                        page.locator("dialog input[type=file]").set_input_files(
                            dict(
                                name="original.json",
                                mimeType="application/json",
                                buffer=json.dumps(original).encode(),
                            )
                        )
                        page.wait_for_selector("text=Source digest verified")
                    for el, x in zip(
                        page.locator("dialog label :is(input,textarea,select)").all(),
                        values,
                    ):
                        if el.evaluate("e=>e.tagName") == "SELECT":
                            el.select_option(label=x)
                        else:
                            el.fill(x)
                    page.click("dialog .primary")
                    page.wait_for_selector("dialog", state="hidden")

                act(
                    "remit",
                    "ST*835*101~BPR*I*100*C*ACH~TRN*1*ABC123*ORIGIN~CLP*PT-100*1*200*100~SE*5*101~",
                )
                act("allocate", "ABC123", "Verified")
                page.wait_for_selector("text=Post recovery")
                receipt = (
                    page.locator("#panel pre").first.inner_text().split("835-")[1][:64]
                )
                act("reverse", "835-" + receipt, "Verified bank return")
                act("triage", "authorization expired")
                act("prepare", "Proof A")
                act("approve", "Verified")
                act("file", "received")
                act("payment", "4200", "P1")
                assert "Closed" in page.locator("#rows").inner_text()
                if width < 961:
                    page.click("#more")
                page.click("#jobs")
                page.wait_for_selector("text=Agent queue")
                if width < 961:
                    page.click("#more")
                page.click("#servicesBtn")
                page.wait_for_selector("text=No outbound integration enabled")
                if width < 961:
                    page.click("#more")
                page.click("#plans")
                page.wait_for_selector("text=payment processor disconnected")

                def tab(name):
                    if width < 961:
                        page.click("#more")
                    page.click('[data-tab="' + name + '"]')

                tab("Audit")
                act(
                    "publish_rule",
                    "Sample Plan",
                    "TEST1",
                    "2020-01-01",
                    "2099-01-01",
                    "95",
                    "5",
                    "Required",
                    "v1",
                    "Schedule A",
                )
                act(
                    "audit_batch",
                    '[{"name":"LINE-001","payer":"Sample Plan","procedure":"TEST1","service":"2025-01-01","units":"2","paid":"110","responsibility":"20","other":"0","balance":"0"}]',
                )
                page.wait_for_selector("text=$60.00 gap")
                act("audit_open", "2099-01-01", "Ari", "Verified")
                page.click('[data-op="open"]')
                assert "LINE-001" in page.locator("#panel h2").inner_text()
                tab("Prevent")
                act(
                    "screen",
                    "TEST-VISIT",
                    "Sample Plan",
                    "TEST1",
                    "Rehabilitation",
                    "2025-01-01",
                    "2",
                    "Verified",
                    "Complete",
                )
                page.wait_for_selector("text=Authorization missing")
                act("auth_record", "Approved", "REF-1", "2024-01-01", "2026-01-01", "2")
                act("auth_review", "Verified")
                page.wait_for_selector("text=Authorization Approved")
                for name in ("Recover", "Benchmarks", "Connections", "Fees"):
                    tab(name)
                    page.wait_for_selector("#workspace h1")
                assert page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth+1"
                )
                tab("Practice")
                act("practice_setup", "Demo Group", "#006961", "Demo", "REF1")
                page.wait_for_selector("text=10 outstanding checks")
                act("practice_evidence", "Coding", "REF2", "2099-01-01")
                act("practice_sign", "REF3", "Verified")
                page.wait_for_selector("text=9 outstanding checks")
                tab("Specialties")
                act("publish_rule")
                act("profile_add")
                act("profile_accept", "SYN-1", "Verified")
                act("episode_add")
                act("visit_add")
                act("visit_accept", "SYN-2", "Verified")
                page.wait_for_selector("text=1 of 20 visits")
                tab("Audit")
                page.wait_for_selector("text=$130.00 gap")
                tab("Charts")
                act("iq_library")
                act("iq_publish", "REV-001", "Verified")
                act("iq_chart", "Retrospective", "2025-01-01", "Matched")
                page.wait_for_selector("text=3 spans")
                act("iq_code", "No change", "C1", '["Supported","Context","Context"]')
                act("iq_validate", "Verify", "V1")
                act("iq_sample", "Mock RADV", "1", "A1")
                act("iq_audit", "Supported", "A2")
                page.wait_for_selector("text=Mock RADV · Supported")
                tab("Population")
                act("plan_load")
                act("plan_review", "P1", "Verified")
                page.wait_for_selector("text=6 of 12 met")
                c = page.evaluate("state.suite.intelligence.charts[0]")
                label = " · ".join(c[k] for k in ("claim", "service", "source", "id"))
                act("iq_link", "M1", "Risk", "A", label, "1", "REF1", "Matched")
                tab("IQ")
                act("iq_decide", "Accept evidence", "REF2")
                page.wait_for_selector("text=Accept evidence")
                page.click("[data-op=navigate][data-key=Population]")
                act("plan_follow", "M1", "Do not contact", "F1")
                page.wait_for_selector("text=Suppressed")
                act("rq_import", "SRC")
                act("plan_review", "COHORT", "Verified")
                run = page.evaluate("state.suite.populations.at(-1).runs[0]")
                act("iq_reconcile", "Reconciled", run["digest"], "RAF")
                import datetime as dt

                for product in ("Risk", "Quality"):
                    tab(product)
                    page.wait_for_selector("text=Demo-Advantage")
                    act(
                        "rq_assign",
                        "analyst",
                        str(dt.date.today() + dt.timedelta(days=5)),
                        "review",
                    )
                    result, ref = (
                        ("Variance explained", "score-reference")
                        if product == "Risk"
                        else (
                            "New observation",
                            '{"id":"new1","day":"2025-04-01","event":"CHECK"}',
                        )
                    )
                    act("rq_propose", result, ref, "finding")
                    act("rq_review", "Accept", "QA")
                    if product == "Quality":
                        page.wait_for_selector("text=1 → 2 met")
                    act("rq_sign", "APPROVED")
                    with page.expect_download() as download:
                        act("rq_export", "EXPORT")
                    artifact = json.loads(download.value.path().read_bytes())
                    assert artifact["report"]["product"] == product
                    act("rq_receipt", artifact["approval"]["digest"], "RECEIPT")
                    page.wait_for_selector("text=Receipt recorded")
                tab("Outreach")
                act("lead_add", "Demo Clinic", "Practice", "Test")
                act("lead_step", "Contacted", "2099-01-01", "Intro")
                page.wait_for_selector("text=Demo Clinic · Contacted")
                tab("Reliability")
                page.wait_for_selector("text=Configured mode · shadow")
                page.wait_for_selector("text=99.95%")
                page.wait_for_selector("text=Operating responsibilities")
                act("dispatch_control", "Pause", "TEST-1")
                page.wait_for_selector("text=Dispatch paused")
                act("dispatch_control", "Resume", "TEST-2")
                page.wait_for_selector("text=Dispatch permitted")
                assert not errors, errors
                page.context.set_offline(True)
                page.reload(wait_until="domcontentloaded")
                page.wait_for_selector("text=You are offline")
                assert "PT-100" not in page.content()
                page.context.set_offline(False)
                print(width, "PASS", flush=True)
                page.close()
            finally:
                gate.terminate()
                api.terminate()
                api.wait()
                gate.wait()
    b.close()
