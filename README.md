# Nerdo's Document Foundry

Standalone document intake, validation, extraction, cleaning, and Markdown production service.

The first working path is PDF to Markdown. It also accepts DOCX, HTML, Markdown, and plain text.

## Website crawling

The non-persistent system-to-system crawl endpoint accepts a domain URL and returns one complete ZIP handoff package. Document Foundry performs the bounded crawl, packages everything it retrieved and derived, serves the ZIP, and removes its temporary crawl directory after the response completes.

```bash
curl -sS \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com/","max_pages":50,"max_depth":5}' \
  -o example-com-document-foundry-corpus.zip \
  http://127.0.0.1:3500/v1/crawl
```

The returned package contains:

```text
manifest.json
crawl-manifest.json

markdown/
├── corpus-sitemap.md
├── ecosystem-map.md
└── pages/*.md

sources/
├── discovery/*
└── pages/*.html

ecosystem/
├── discovery.json
├── link-graph.json
└── pages.json
```

`manifest.json` is the package inventory and handoff contract. `crawl-manifest.json` records the crawl operation, limits, outcomes, skipped URLs, page metadata, provenance, and artifact paths.

The crawler preserves headings, lists, tables, internal and external Markdown links, raw HTML sources, and inbound/outbound document relationships. It generates a corpus sitemap even when the domain publishes no sitemap.

Discovery probes include `robots.txt`, common sitemap locations and sitemap declarations, `llms.txt`, `llms-full.txt`, `ai.txt`, `/.well-known/ai.txt`, and `/.well-known/security.txt`. Emerging files are retained and reported without assigning unsupported semantics.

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
POST   /v1/crawl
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
