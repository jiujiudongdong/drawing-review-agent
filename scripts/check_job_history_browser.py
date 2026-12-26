"""Real browser check: history recovery, export, pagination summaries and stale responses."""

import argparse
import json
import time
import uuid
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Verify local job history with two synthetic jobs")
    parser.add_argument("--base-url", default="http://127.0.0.1:8011")
    parser.add_argument("--channel", default="chromium")
    parser.add_argument(
        "--output", type=Path, default=Path("data/reports/job-history-browser.json")
    )
    args = parser.parse_args()
    from urllib.parse import urlsplit

    if urlsplit(args.base_url).hostname not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("Use a loopback demo server")
    api = args.base_url.rstrip("/")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(base_url=api, trust_env=False, timeout=30)
    created = []
    try:
        sample = (root / "examples/drawing.pdf").read_bytes()
        for name in ["history-first.pdf", "history-second.pdf"]:
            r = client.post(
                "/review/jobs",
                files={"file": (name, sample)},
                data={"pages": "1,2"},
                headers={"Idempotency-Key": uuid.uuid4().hex},
            )
            r.raise_for_status()
            created.append(r.json()["id"])
        for ident in created:
            for _ in range(100):
                row = client.get("/review/jobs/" + ident).json()
                if row["state"] == "completed":
                    break
                time.sleep(0.1)
            assert row["state"] == "completed" and row["completed"] == 2, row
        with sync_playwright() as p:
            browser = p.chromium.launch(
                **({"channel": args.channel} if args.channel != "chromium" else {}),
                args=["--no-proxy-server"],
            )
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("""
              window.blockId=null;
              const original=window.fetch;
              window.fetch=async(...args)=>{
                const response=await original(...args);
                if(window.blockId&&String(args[0]).endsWith("/"+window.blockId)){
                  window.blockId=null;
                  document.body.dataset.held="yes";
                  await new Promise(resolve=>window.releaseHeld=resolve);
                }
                return response;
              };
            """)
            page.goto(api + "/jobs")
            page.locator("#history article").filter(has_text=created[0]).locator("button").click()
            page.locator("#status").filter(has_text="history-first.pdf").wait_for()
            assert page.locator("#id").input_value() == created[0]
            with page.expect_download() as downloaded:
                page.click("#export")
            record = json.loads(Path(downloaded.value.path()).read_text(encoding="utf8"))
            assert (
                record["completed"] == 2
                and record["results"]["2"]["data"]["title_block"]["drawing_no"] == "SAMPLE-002"
            )
            page.evaluate("(id)=>window.blockId=id", created[0])
            page.click("#open")
            page.locator("body[data-held=yes]").wait_for()
            page.fill("#id", created[1])
            page.click("#open")
            page.locator("#status").filter(has_text="history-second.pdf").wait_for()
            page.evaluate("() => window.releaseHeld()")
            page.wait_for_timeout(300)
            assert page.locator("#id").input_value() == created[1]
            assert "history-second.pdf" in page.locator("#status").inner_text()
            page.click("#refreshHistory")
            page.locator("#history article").filter(has_text=created[1]).wait_for()
            page.screenshot(path=str(args.output.with_suffix(".png")), full_page=True)
            page.click("#delete")
            page.locator("#status").filter(has_text="任务与文件已删除").wait_for()
            assert page.locator("#progress").get_attribute("value") == "0"
            page.locator("#history article").filter(has_text=created[1]).wait_for(state="detached")
            assert not errors, errors
            browser.close()
        client.post("/review/jobs/" + created[0] + "/delete").raise_for_status()
        body = client.get("/review/jobs?limit=10").json()
        assert all(
            not ({"content", "results", "token", "focus"} & set(row)) for row in body["jobs"]
        )
        report = {
            "scope": "Two real two-page PDF jobs, one browser with deliberately delayed real GET response",
            "checks": [
                "discover_without_saved_id",
                "restore_and_export",
                "late_response_cannot_replace_current_job",
                "history_refresh",
                "delete_refresh_and_progress_reset",
                "summaries_exclude_uploads_and_leases",
                "no_browser_errors",
            ],
            "completed_pages": [2, 2],
            "removed_test_jobs": True,
        }
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
        print(json.dumps(report, ensure_ascii=False), flush=True)

    finally:
        for ident in created:
            try:
                row = client.get("/review/jobs/" + ident)
                if row.status_code == 404:
                    continue
                row.raise_for_status()
                if row.json()["state"] in {"queued", "running"}:
                    client.post("/review/jobs/" + ident + "/cancel").raise_for_status()
                    for _ in range(100):
                        row = client.get("/review/jobs/" + ident)
                        if row.json()["state"] not in {"queued", "running"}:
                            break
                        time.sleep(0.1)
                client.post("/review/jobs/" + ident + "/delete").raise_for_status()
            except httpx.HTTPError:
                print("Cleanup incomplete for synthetic test job " + ident, flush=True)
        client.close()


if __name__ == "__main__":
    main()
