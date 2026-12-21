"""独立克隆验证。只使用随仓库发布的合成图纸和临时数据库。"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory


def main():
    with TemporaryDirectory() as temp:
        os.environ["SQLITE_PATH"] = str(Path(temp) / "check.db")
        from fastapi.testclient import TestClient

        from api.main import app

        root = Path(__file__).resolve().parents[1]
        with TestClient(app) as client:
            assert client.get("/").status_code == 200
            pdf = (root / "examples/drawing.pdf").read_bytes()
            result = client.post(
                "/review", files={"file": ("drawing.pdf", pdf)}, data={"page": 2}
            ).json()
            assert result["ok"], result.get("code")
            data = result["data"]
            assert data["title_block"]["drawing_no"] == "SAMPLE-002"
            assert len(data["parts_list"]) == 4
            assert any(d["hole_diameter"] == "12" for d in data["dimensions"])
            assert data["human_decision"] == "pending_review"
        print("PASS: native PDF, four table rows, diameter and manual-review state.")


if __name__ == "__main__":
    main()
