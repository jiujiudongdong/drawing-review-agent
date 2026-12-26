"""Exercise review/export with an isolated temporary server, never the user's database."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright


def exercise(base, channel, directory):
    with sync_playwright() as p:
        browser = p.chromium.launch(
            **({"channel": channel} if channel != "chromium" else {}),
            args=["--no-proxy-server"],
        )
        errors = []

        def open_sample():
            tab = browser.new_page(viewport={"width": 1440, "height": 1024})
            tab.on("pageerror", lambda e: errors.append(str(e)))
            tab.goto(base)
            tab.click("#sample")
            tab.locator("#banner").filter(has_text="第 1 页处理完成").wait_for()
            return tab

        page = open_sample()
        with page.expect_download() as partial:
            page.click("#report")
        assert "已处理 1 / 2 页" in Path(partial.value.path()).read_text(encoding="utf8")
        page.click("#next")
        page.locator("#meta").filter(has_text="SAMPLE-002").wait_for()
        page.locator("#results article button").first.click()
        page.locator(".box").first.wait_for()
        other = open_sample()
        other.locator("#results select").first.select_option("confirmed")
        other.locator("#banner").filter(has_text="复核结果已保存").wait_for()
        page.click("#report")
        page.locator("#banner").filter(has_text="第 1 页的复核记录已变化").wait_for()
        page.click("#prev")
        page.locator("#banner").filter(has_text="已恢复").wait_for()
        with page.expect_download() as exported:
            page.click("#download")
        data = json.loads(Path(exported.value.path()).read_text(encoding="utf8"))
        assert [r["document"]["page"] for r in data["reviewed_pages"]] == [1, 2]
        assert data["reviewed_pages"][1]["title_block"]["drawing_no"] == "SAMPLE-002"
        with page.expect_download() as report:
            page.click("#report")
        output = directory / "report.html"
        report.value.save_as(output)
        page.goto(output.as_uri())
        text = page.locator("body").inner_text()
        assert "SAMPLE-002" in text and "确认问题 1 项" in text and "已处理 2 / 2 页" in text
        assert page.locator("table").count() == 2 and not page.locator("script").count()
        assert page.pdf(format="A4").startswith(b"%PDF")
        page.goto(base)
        page.click("#tolerances")
        page.locator("#banner").filter(has_text="第 1 页处理完成").wait_for()
        conflict = page.locator('article[data-rule="CONFLICT-001"]')
        conflict.locator("button").click()
        assert page.locator(".box").count() == 2
        assert page.evaluate("""() => {
          const stage=document.querySelector("#stage").getBoundingClientRect();
          return [...document.querySelectorAll(".box")].every(box=>{
            const r=box.getBoundingClientRect();
            return r.left>=stage.left && r.right<=stage.right && r.top>=stage.top && r.bottom<=stage.bottom;
          })
        }""")
        assert "上偏差小于下偏差" in page.locator("#results").inner_text()
        conflict.locator("select").select_option("confirmed")
        page.locator("#banner").filter(has_text="复核结果已保存").wait_for()
        with page.expect_download() as exported:
            page.click("#report")
        content = Path(exported.value.path()).read_text(encoding="utf8")
        assert "特征 A 标注不一致" in content and "确认问题 1 项" in content
        assert not errors, errors
        page.goto(base)
        page.click("#crossSample")
        page.locator("#banner").filter(has_text="第 1 页处理完成").wait_for()
        page.click("#next")
        row = page.locator('article[data-rule="CONFLICT-PAGE-001"]')
        row.wait_for()
        for n in (1, 2):
            row.get_by_text(f"定位第 {n} 页").click()
            page.locator("#page").filter(has_text=f"第 {n} / 2 页").wait_for()
            page.locator(".box").first.wait_for()
        row.locator("select").select_option("confirmed")
        page.locator("#banner").filter(has_text="复核结果已保存").wait_for()
        with page.expect_download() as exported:
            page.click("#report")
        report = Path(exported.value.path()).read_text(encoding="utf8")
        assert all(t in report for t in ["跨页特征 A", "79.80", "79.65", "确认问题 1 项"])
        assert not errors, errors
        page.goto(base + "/jobs")
        page.set_input_files("#file", str(Path("examples/cross-page.pdf").resolve()))
        page.click("#submit")
        page.locator("#compare").wait_for(timeout=60000)
        page.click("#compare")
        page.locator("#results").filter(has_text="跨页特征 A").wait_for()
        with page.expect_download() as job:
            page.click("#export")
        data = json.loads(Path(job.value.path()).read_text(encoding="utf8"))
        assert data["comparison"]["checks"][0]["decision"] == "confirmed"
        assert data["comparison"]["pages"] == [1, 2]
        assert not errors, errors
        browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", default="chromium")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen(
            [sys.executable, "-m", "scripts.start", "--port", str(port)],
            env=dict(
                os.environ, SQLITE_PATH=str(Path(tmp) / "test.db"), PYTHON_DOTENV_DISABLED="1"
            ),
        )
        try:
            with httpx.Client(trust_env=False, timeout=1) as client:
                for _ in range(120):
                    if proc.poll() is not None:
                        raise RuntimeError("Test server stopped")
                    try:
                        if client.get(base).is_success:
                            break
                    except httpx.RequestError:
                        pass
                    time.sleep(0.25)
                else:
                    raise RuntimeError("Test server unavailable")
            exercise(base, args.channel, Path(tmp))
            print(
                "PASS: sample, partial report, evidence, conflict, restore, JSON, HTML and PDF print."
            )
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()
