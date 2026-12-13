import os, subprocess, tempfile, time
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
                page.goto("http://127.0.0.1:" + str(port))
                page.wait_for_selector(".row")

                def act(k, *values):
                    page.locator(
                        "[data-act=" + k + "], [data-op=" + k + "]"
                    ).first.click()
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
                page.click("#jobs")
                page.wait_for_selector("text=Agent queue")
                page.click("#servicesBtn")
                page.wait_for_selector("text=No outbound integration enabled")
                page.click("#plans")
                page.wait_for_selector("text=payment processor disconnected")

                def tab(name):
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
                tab("Reliability")
                page.wait_for_selector("text=Configured mode · shadow")
                page.wait_for_selector("text=99.95%")
                page.wait_for_selector("text=Operating responsibilities")
                act("dispatch_control", "Pause", "TEST-1")
                page.wait_for_selector("text=Dispatch paused")
                act("dispatch_control", "Resume", "TEST-2")
                page.wait_for_selector("text=Dispatch permitted")
                print(width, "PASS", flush=True)
                page.close()
            finally:
                gate.terminate()
                api.terminate()
                api.wait()
                gate.wait()
    b.close()
