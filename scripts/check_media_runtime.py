"""Run real CPU OCR and optional local vision through the application API."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--vision", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    os.environ.setdefault("OCR_ENGINE", "rapidocr")
    with TemporaryDirectory() as temp:
        os.environ["SQLITE_PATH"] = str(Path(temp) / "media.db")
        from api.main import app

        with TestClient(app) as client:
            started = time.perf_counter()
            result = check(client, args.vision)
        result["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
        result["ocr_engine"] = os.environ["OCR_ENGINE"]
        result["vision_enabled"] = args.vision
        result["scope"] = "Fixed synthetic fixtures, not an accuracy estimate"
        text = json.dumps(result, ensure_ascii=False, indent=2)
        print(text)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text + "\n", encoding="utf8")


def check(client, vision):
    sample = Path(__file__).resolve().parents[1] / "examples/scanned.pdf"
    response = client.post(
        "/review",
        files={"file": (sample.name, sample.read_bytes(), "application/pdf")},
        data={"use_vision": str(vision).lower()},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"], body
    data = body["data"]
    assert data["quality"]["source"] == "rapidocr", data["quality"]
    assert data["title_block"]["drawing_no"] == "SAMPLE-123", data["title_block"]
    assert data["title_block"]["date"] == "2026-12-21", data["title_block"]
    assert any(d["value"] == "45" and d["unit"] == "mm" for d in data["dimensions"]), data[
        "dimensions"
    ]
    assert data["human_decision"] == "pending_review", data["human_decision"]
    if vision:
        assert data["document"]["vision_model"] and data["document"]["layout"], data["document"]
    return {
        "sample": sample.name,
        "engine": data["quality"]["source"],
        "title_block": data["title_block"],
        "dimensions": data["dimensions"],
        "layout": data["document"].get("layout"),
        "vision_model": data["document"].get("vision_model"),
        "manual_status": data["human_decision"],
    }


if __name__ == "__main__":
    main()
