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
                    page.click("[data-act=" + k + "]")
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
                print(width, "PASS", flush=True)
                page.close()
            finally:
                gate.terminate()
                api.terminate()
                api.wait()
                gate.wait()
    b.close()
