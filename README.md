# Nerdo's Document Foundry

Standalone document intake, validation, extraction, cleaning, and Markdown production service.

The first working path is PDF to Markdown. It also accepts DOCX, HTML, Markdown, and plain text.

## Dashboard

The dashboard provides persistent folders. Each folder separates documents into:

- **Unprocessed:** received, failed, or quarantined documents.
- **Processed:** documents that successfully produced Markdown.

Folders, source documents, processing artifacts, metadata, and Markdown outputs persist under the mounted `data/` directory.

## Run

```bash
cp .env.example .env
mkdir -p data
docker compose up -d --build
```

Open:

```text
http://127.0.0.1:3500/
```

The first startup creates a persistent **Inbox** folder. Existing jobs from the earlier `data/jobs/` layout are migrated into that folder without deleting their source or processing artifacts.

## API

```text
GET    /v1/folders
POST   /v1/folders
GET    /v1/folders/{folder_id}
PATCH  /v1/folders/{folder_id}
GET    /v1/folders/{folder_id}/jobs?state=unprocessed|processed|all
POST   /v1/folders/{folder_id}/jobs?process=false
POST   /v1/folders/{folder_id}/process-unprocessed
GET    /v1/folders/{folder_id}/markdown.zip
GET    /v1/jobs
POST   /v1/jobs
GET    /v1/jobs/{job_id}
POST   /v1/jobs/{job_id}/run
GET    /v1/jobs/{job_id}/source
GET    /v1/jobs/{job_id}/markdown
GET    /v1/jobs/{job_id}/markdown/view
```

The legacy upload endpoint remains compatible and stores documents in the Inbox unless `folder_id` is supplied:

```bash
curl -sS -F 'file=@document.pdf' \
  'http://127.0.0.1:3500/v1/jobs?process=true' | jq
```

## Persistent layout

```text
data/
└── folders/
    └── <folder-id>/
        ├── folder.json
        └── jobs/
            └── <job-id>/
                ├── job.json
                ├── source/
                ├── work/
                ├── output/
                ├── logs/
                └── quarantine/
```

The service preserves the source, records provenance, validates PDFs with `qpdf`, extracts embedded text with `pdftotext`, falls back to Tesseract OCR when needed, and writes Markdown plus job metadata.

The original TDW scripts remain unchanged under `legacy/tdw-pipeline/`.
