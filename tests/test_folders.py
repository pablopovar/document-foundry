from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient

import document_foundry.main as service


def test_folder_upload_and_processing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(service, "DATA_ROOT", tmp_path)

    with TestClient(service.app) as client:
        created = client.post("/v1/folders", json={"name": "Course materials"})
        assert created.status_code == 201
        folder = created.json()

        uploaded = client.post(
            f"/v1/folders/{folder['id']}/jobs?process=false",
            files={"file": ("lesson.txt", b"Lesson one\n\nDaily questions.", "text/plain")},
        )
        assert uploaded.status_code == 200
        job = uploaded.json()
        assert job["status"] == "received"
        assert job["folder_id"] == folder["id"]

        unprocessed = client.get(f"/v1/folders/{folder['id']}/jobs?state=unprocessed")
        assert len(unprocessed.json()) == 1

        processed = client.post(f"/v1/jobs/{job['id']}/run")
        assert processed.status_code == 200
        assert processed.json()["status"] == "complete"

        summary = client.get(f"/v1/folders/{folder['id']}").json()
        assert summary["unprocessed_count"] == 0
        assert summary["processed_count"] == 1

        markdown = client.get(f"/v1/jobs/{job['id']}/markdown")
        assert markdown.status_code == 200
        assert "# lesson" in markdown.text.lower()



def test_markdown_view_and_folder_download(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(service, "DATA_ROOT", tmp_path)

    with TestClient(service.app) as client:
        folder = client.post("/v1/folders", json={"name": "Manalotto"}).json()

        job_ids: list[str] = []
        for filename, content in (
            ("Exhibit A.txt", b"First exhibit\n\nAlpha."),
            ("Exhibit B.txt", b"Second exhibit\n\nBeta."),
        ):
            response = client.post(
                f"/v1/folders/{folder['id']}/jobs?process=true",
                files={"file": (filename, content, "text/plain")},
            )
            assert response.status_code == 200
            assert response.json()["status"] == "complete"
            job_ids.append(response.json()["id"])

        view = client.get(f"/v1/jobs/{job_ids[0]}/markdown/view")
        assert view.status_code == 200
        assert "Download Markdown" in view.text
        assert "First exhibit" in view.text

        download = client.get(f"/v1/folders/{folder['id']}/markdown.zip")
        assert download.status_code == 200
        assert download.headers["content-type"] == "application/zip"

        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            names = set(archive.namelist())
            assert "Exhibit_A.md" in names
            assert "Exhibit_B.md" in names
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["folder_name"] == "Manalotto"
            assert manifest["document_count"] == 2
