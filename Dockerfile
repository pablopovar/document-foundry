FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        file poppler-utils qpdf tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY legacy ./legacy
COPY bin ./bin

RUN chmod +x /app/bin/*.sh /app/legacy/tdw-pipeline/*.sh \
    && mkdir -p /app/data

EXPOSE 3500

CMD ["uvicorn", "document_foundry.main:app", "--host", "0.0.0.0", "--port", "3500"]
