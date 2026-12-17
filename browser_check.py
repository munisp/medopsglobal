import os, subprocess, tempfile, time, json
import requests
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    b = p.chromium.launch(
        executable_path=os.getenv("CHROME_BIN"), args=["--no-sandbox"]
    )
    for d, port, width in [(".", 8111, 1280), (".", 8111, 390)]:
        with tempfile.TemporaryDirectory() as tmp:
            import datetime as dt
            from cms_v28 import digest
            cfg = json.loads(Path("deploy/medplum/route.example.json").read_text())
            end = str(dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=7))
            cfg.update(tenant="sandbox", expires=end)
            route = Path(tmp) / "route.json"
            route.write_text(json.dumps(cfg))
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
                env=dict(os.environ, DB=tmp + "/trial.db",
                         MEDOPS_INTEROP_CONFIG=str(route), MEDOPS_INTEROP_DIGEST=digest(cfg)),
            )
            gate = None
            try:
                gate = subprocess.Popen(["./gateway"], cwd=d)
                deadline = time.time() + 45
                while True:
                    try:
                        if requests.get("http://127.0.0.1:" + str(port) + "/ready", timeout=1).status_code == 200:
                            break
                    except requests.RequestException:
                        pass
                    if api.poll() is not None or gate.poll() is not None or time.time() >= deadline:
                        raise RuntimeError("Workspace did not become ready")
                    time.sleep(0.2)
                page = b.new_page(viewport=dict(width=width, height=900))
                page.set_default_timeout(10000)
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto("http://127.0.0.1:" + str(port), wait_until="domcontentloaded", timeout=30000)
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

                def open_page(name):
                    if width < 961:
                        page.click("#more")
                    page.click('[data-tab="' + name + '"]')

                open_page("Overview")
                page.click("#custom")
                page.select_option("#edit [name=card3]", label="Hidden")
                page.click("#edit .primary")
                page.wait_for_selector("#edit", state="hidden")
                page.reload()
                expect(page.locator("#stats button")).to_have_count(3)
                open_page("Advisor")
                page.locator("[data-guide]").first.click(timeout=6000)
                expect(page.locator("#edit h2")).to_have_text("Evidence checklist")
                page.click("#dismissEdit")
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
                page.locator("[data-case]").first.click()
                expect(page.locator("#panel h2")).to_be_visible()
                open_page("Insights")
                page.fill("#ask input", "How many open claims by payer?")
                page.click("#ask button")
                page.wait_for_selector("#conversation p")
                assert "4" in page.locator("#conversation").inner_text()
                page.click("[data-ux=save]")
                page.fill("#edit [name=name]", "Payer mix")
                page.click("#edit .primary")
                page.wait_for_selector("[data-ux=load]")
                with page.expect_download() as report:
                    page.click("[data-ux=csv]")
                assert "Summit Health" in report.value.path().read_text()
                open_page("Sharing")
                page.click("[data-ux=grant]")
                page.fill("[name=subject]", "demo-patient")
                page.fill("[name=authorization]", "check")
                import datetime

                page.fill(
                    "[name=expires]",
                    str(datetime.date.today() + datetime.timedelta(days=5)),
                )
                page.click("#edit .primary")
                page.wait_for_selector("[data-ux=revoke]")
                peer = b.new_page()
                peer.goto(
                    page.url.split("/#")[0].rstrip("/") + "/portal.html?role=patient"
                )
                peer.on("dialog", lambda dialog: dialog.accept())
                peer.click("#cards button", timeout=5000)
                peer.wait_for_selector(
                    "text=Your request is awaiting review.", timeout=5000
                )
                page.click("#refresh")
                expect(page.locator("#inbox")).to_contain_text("2")
                page.click("[data-ux=revoke]")
                page.click("#edit .primary")
                page.wait_for_selector("#edit", state="hidden")
                peer.click("#reload")
                peer.wait_for_selector("text=No active grants", timeout=5000)
                peer.close()
                open_page("Claims")
                page.click("[data-ux=escalate]")
                page.click("#edit .primary")
                page.wait_for_selector("#edit", state="hidden")
                page.click("[data-ux=journey]")
                page.wait_for_selector(".journey li")
                page.click("#dismissEdit")
                page.click("#inbox")
                page.click("[data-ux=ack]")
                page.click("#edit .primary")
                page.wait_for_selector("[data-ux=resolve]")
                open_page("Overview")
                other = b.new_page()
                other.goto(page.url)
                other.wait_for_selector(".row")
                other.locator(".row").nth(1).click()
                other.click("[data-ux=escalate]")
                other.click("#edit .primary")
                other.wait_for_selector("#edit", state="hidden")
                target = other.evaluate("state.rev")
                other.close()
                expect(page.locator("#inbox")).to_contain_text("4", timeout=20000)
                assert page.evaluate("state.rev") == target
                open_page("Claims")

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
                    if name == "Connections":
                        page.locator("#interop h2").wait_for(timeout=10000)
                        assert "Medplum exchange" in page.locator("#interop").inner_text()
                        page.locator("#interop summary").first.click()
                        for field, value in dict(patient="p-demo", eob="e-demo", consent="ref",
                                                 owner="Demo", amount="12.50", due=end, expires=end).items():
                            page.fill(f'#interopForm [name="{field}"]', value)
                        page.click("#interopForm button")
                        page.locator("#interopJobs summary").wait_for(timeout=5000)
                        assert "Review" in page.locator("#interopJobs").inner_text()
                        assert not page.locator('[data-exchange="approve"]').count()
                        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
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
                tab("Map")
                page.click("[data-ux=mapping]")
                page.select_option("#edit [name=region]", label="MD")
                page.fill("#edit [name=source]", "Sample mapping")
                page.click("#edit .primary")
                page.wait_for_selector("#edit", state="hidden")
                page.click("[data-ux=region][data-arg=MD]")
                assert "members" in page.locator("#place").inner_text()
                tab("Population")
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
                tab("Reviews")
                page.locator('[data-op="review_run"][data-key="Budget"]').click()
                page.locator("dialog[open] .primary").click()
                with page.expect_download() as summary:
                    page.locator('[data-op="review_export"]').first.click()
                assert json.loads(summary.value.path().read_text())["result"]["headroom_cents"] == 15000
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
                open_page("Risk")
                act("pi_demo", "TRAINING")
                page.wait_for_selector(".pi-panel")
                page.locator("[data-piguide]").first.click()
                expect(page.locator("#edit h2")).to_have_text("Evidence assistant")
                page.click("#dismissEdit")
                page.locator(".pi-panel summary").first.click()
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                page.locator(".pi-panel summary").last.click()
                act("pi_simulate", "60", "-5", "What if")
                page.locator(".pi-panel summary").last.click()
                page.wait_for_selector("text=60% V28")
                assert not errors, errors
                open_page("Command")
                page.wait_for_selector("#cmSim")
                page.fill("#cmSim input[name=staff]", "8")
                page.click("#cmSim .primary")
                page.wait_for_selector("#cmForecast svg")
                page.click("#cmCohort button")
                page.wait_for_selector("#cmTimeline dl")
                page.fill("#cmAsk input", "How is workload?")
                page.click("#cmAsk button")
                page.wait_for_selector('[data-name="Workforce"][open]')
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert not errors, errors
                open_page("RevenueOps")
                page.click("#revSample")
                page.wait_for_selector("#revOutput table")
                assert "$65.00" in page.locator("#revOutput").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                open_page("Lab")
                page.click("#labForm button.primary")
                page.wait_for_selector("#labHistory",timeout=15000)
                page.select_option("#labPreset","Sales slowdown")
                page.click("#labForm button.primary")
                page.wait_for_selector("#labCompare",timeout=15000)
                assert page.locator("#labReport svg").count()==1
                page.select_option("#labPreset","Eligibility screening")
                page.click("#labForm button.primary")
                page.locator("#labReport h2",has_text="Eligibility screening").first.wait_for(timeout=15000)
                page.locator("#labReport summary",has_text="Longitudinal chart examples").click()
                assert "Year summary" in page.locator("#labReport").inner_text()
                assert "shadow evaluation" in page.locator("#cycleTrial").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert not errors, errors
                page.context.set_offline(True)
                page.reload(wait_until="domcontentloaded")
                page.wait_for_selector("text=You are offline")
                assert "PT-100" not in page.content()
                page.context.set_offline(False)
                print(width, "PASS", flush=True)
                page.close()
            finally:
                if gate is not None:
                    gate.terminate()
                api.terminate()
                api.wait()
                if gate is not None:
                    gate.wait()
    b.close()
