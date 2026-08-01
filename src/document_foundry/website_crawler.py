from __future__ import annotations

import gzip
import hashlib
import html as html_module
import ipaddress
import json
import os
import posixpath
import re
import shutil
import socket
import tempfile
import time
import zipfile
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import parse_qsl, urlencode, urldefrag, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from uuid import uuid4
from xml.etree import ElementTree

import httpx
from bs4 import BeautifulSoup, Tag
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from markdownify import markdownify
from pydantic import BaseModel, Field, HttpUrl
from starlette.background import BackgroundTask


router = APIRouter(tags=["website crawling"])

HTML_TYPES = {"text/html", "application/xhtml+xml"}
XML_TYPES = {
    "application/xml",
    "text/xml",
    "application/rss+xml",
    "application/atom+xml",
    "application/x-gzip",
    "application/gzip",
}
REDIRECT_CODES = {301, 302, 303, 307, 308}
TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "utm_campaign",
    "utm_content",
    "utm_medium",
    "utm_source",
    "utm_term",
}
DISCOVERY_CANDIDATES = (
    ("robots", "/robots.txt"),
    ("sitemap", "/sitemap.xml"),
    ("sitemap-index", "/sitemap_index.xml"),
    ("wordpress-sitemap", "/wp-sitemap.xml"),
    ("llms", "/llms.txt"),
    ("llms-full", "/llms-full.txt"),
    ("ai-txt", "/ai.txt"),
    ("well-known-ai-txt", "/.well-known/ai.txt"),
    ("security", "/.well-known/security.txt"),
)
MARKDOWN_LINK_RE = re.compile(r"\[[^\]]*\]\((?:<([^>]+)>|([^)\s]+))", re.I)
BARE_URL_RE = re.compile(r"(?<![\w\"'=])(https?://[^\s<>\]\)]+)", re.I)
SITEMAP_DIRECTIVE_RE = re.compile(r"^\s*sitemap\s*:\s*(\S+)\s*$", re.I | re.M)
LINK_HEADER_SITEMAP_RE = re.compile(r"<([^>]+)>\s*;[^,]*?\brel\s*=\s*[\"\']?sitemap[\"\']?", re.I)


@dataclass(frozen=True)
class CrawlLimits:
    max_pages: int = 50
    max_attempts: int = 150
    max_depth: int = 5
    max_links_per_page: int = 300
    max_duration_seconds: float = 900.0
    timeout_seconds: float = 25.0
    max_page_bytes: int = 5_000_000
    max_total_bytes: int = 100_000_000
    max_redirects: int = 6
    min_delay_seconds: float = 0.0
    user_agent: str = "NerdosDocumentFoundry/0.3 (+https://github.com/pablopovar/document-foundry)"
    allow_subdomains: bool = False
    validate_public_ips: bool = True
    max_sitemaps: int = 20
    max_sitemap_urls: int = 5_000

    @classmethod
    def from_environment(cls) -> "CrawlLimits":
        return cls(
            max_pages=int(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MAX_PAGES", "50")),
            max_attempts=int(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MAX_ATTEMPTS", "150")),
            max_depth=int(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MAX_DEPTH", "5")),
            max_links_per_page=int(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MAX_LINKS_PER_PAGE", "300")),
            max_duration_seconds=float(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MAX_DURATION_SECONDS", "900")),
            timeout_seconds=float(os.getenv("DOCUMENT_FOUNDRY_CRAWL_TIMEOUT_SECONDS", "25")),
            max_page_bytes=int(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MAX_PAGE_BYTES", "5000000")),
            max_total_bytes=int(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MAX_TOTAL_BYTES", "100000000")),
            max_redirects=int(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MAX_REDIRECTS", "6")),
            min_delay_seconds=float(os.getenv("DOCUMENT_FOUNDRY_CRAWL_MIN_DELAY_SECONDS", "0")),
            user_agent=os.getenv(
                "DOCUMENT_FOUNDRY_CRAWL_USER_AGENT",
                "NerdosDocumentFoundry/0.3 (+https://github.com/pablopovar/document-foundry)",
            ),
            allow_subdomains=os.getenv("DOCUMENT_FOUNDRY_CRAWL_ALLOW_SUBDOMAINS", "false").casefold()
            in {"1", "true", "yes", "on"},
        )


@dataclass
class DiscoveryArtifact:
    kind: str
    requested_url: str
    final_url: str | None
    status_code: int
    content_type: str
    bytes_read: int
    sha256: str | None
    saved_path: str | None
    outcome: str
    error: str | None = None
    declared_urls: list[str] = field(default_factory=list)


@dataclass
class Link:
    url: str
    text: str
    internal: bool
    rel: list[str]


@dataclass
class PageRecord:
    id: str
    requested_url: str
    final_url: str
    canonical_url: str
    parent_url: str | None
    depth: int
    title: str
    language: str | None
    description: str | None
    page_type: str
    status_code: int
    content_type: str
    bytes_read: int
    content_sha256: str
    source_path: str
    markdown_path: str
    noindex: bool
    nofollow: bool
    outbound_links: list[Link]
    inbound_urls: list[str] = field(default_factory=list)


@dataclass
class CrawlResult:
    crawl_id: str
    start_url: str
    output_root: str
    stop_reason: str
    attempts: int
    total_bytes: int
    pages: list[PageRecord]
    discovery: list[DiscoveryArtifact]
    skipped: list[dict]
    package_manifest_path: str
    manifest_path: str
    corpus_sitemap_path: str
    link_graph_path: str
    pages_catalog_path: str
    ecosystem_map_path: str


@dataclass(frozen=True)
class _QueuedURL:
    url: str
    depth: int
    parent_url: str | None
    source: str


@dataclass
class _Fetched:
    requested_url: str
    final_url: str
    status_code: int
    headers: dict[str, str]
    body: bytes
    request_count: int
    error: str | None = None
    too_large: bool = False


class CrawlRequest(BaseModel):
    url: HttpUrl
    max_pages: int | None = Field(default=None, ge=1, le=500)
    max_depth: int | None = Field(default=None, ge=0, le=20)


def normalize_url(value: str) -> str:
    clean, _ = urldefrag(value.strip())
    parts = urlsplit(clean)
    scheme = parts.scheme.casefold()
    host = (parts.hostname or "").casefold().rstrip(".")
    if not scheme or not host:
        return clean
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    else:
        netloc = host
    path = parts.path or "/"
    normalized_path = posixpath.normpath(path)
    if not normalized_path.startswith("/"):
        normalized_path = "/" + normalized_path
    if path.endswith("/") and not normalized_path.endswith("/"):
        normalized_path += "/"
    query = urlencode(
        sorted(
            (key, item)
            for key, item in parse_qsl(parts.query, keep_blank_values=True)
            if key.casefold() not in TRACKING_QUERY_KEYS
        ),
        doseq=True,
    )
    return urlunsplit((scheme, netloc, normalized_path, query, ""))


def _site_host(host: str) -> str:
    normalized = host.casefold().rstrip(".")
    return normalized[4:] if normalized.startswith("www.") else normalized


def _same_site(candidate_host: str, start_host: str, allow_subdomains: bool) -> bool:
    candidate = candidate_host.casefold().rstrip(".")
    start = start_host.casefold().rstrip(".")
    if _site_host(candidate) == _site_host(start):
        return True
    return allow_subdomains and candidate.endswith("." + start)


def _validate_public_url(value: str, limits: CrawlLimits, start_host: str | None = None) -> str:
    normalized = normalize_url(value)
    parts = urlsplit(normalized)
    if parts.scheme not in {"http", "https"}:
        raise RuntimeError("Only http and https URLs are crawlable.")
    if not parts.hostname:
        raise RuntimeError("URL has no hostname.")
    if parts.username or parts.password:
        raise RuntimeError("URLs containing credentials are not crawlable.")
    if parts.port not in {None, 80, 443}:
        raise RuntimeError("Only standard HTTP and HTTPS ports are crawlable.")
    if start_host and not _same_site(parts.hostname, start_host, limits.allow_subdomains):
        raise RuntimeError("URL is outside the submitted website.")
    if not limits.validate_public_ips:
        return normalized
    try:
        addresses = socket.getaddrinfo(
            parts.hostname,
            parts.port or (443 if parts.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise RuntimeError(f"Hostname could not be resolved: {parts.hostname}") from exc
    if not addresses:
        raise RuntimeError(f"Hostname could not be resolved: {parts.hostname}")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise RuntimeError(f"Refusing non-public address for {parts.hostname}: {ip}")
    return normalized


def _bounded_fetch(
    client: httpx.Client,
    url: str,
    *,
    start_host: str,
    limits: CrawlLimits,
    max_bytes: int,
) -> _Fetched:
    requested_url = url
    current_url = url
    request_count = 0
    for _ in range(limits.max_redirects + 1):
        current_url = _validate_public_url(current_url, limits, start_host)
        request_count += 1
        try:
            with client.stream("GET", current_url) as response:
                headers = {key.casefold(): value for key, value in response.headers.items()}
                if response.status_code in REDIRECT_CODES:
                    location = response.headers.get("location")
                    if not location:
                        return _Fetched(
                            requested_url,
                            current_url,
                            response.status_code,
                            headers,
                            b"",
                            request_count,
                            error="redirect-without-location",
                        )
                    current_url = normalize_url(urljoin(current_url, location))
                    continue
                declared_length = response.headers.get("content-length")
                if declared_length:
                    try:
                        if int(declared_length) > max_bytes:
                            return _Fetched(
                                requested_url,
                                current_url,
                                response.status_code,
                                headers,
                                b"",
                                request_count,
                                too_large=True,
                            )
                    except ValueError:
                        pass
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > max_bytes:
                        return _Fetched(
                            requested_url,
                            current_url,
                            response.status_code,
                            headers,
                            b"",
                            request_count,
                            too_large=True,
                        )
                return _Fetched(
                    requested_url,
                    normalize_url(str(response.url)),
                    response.status_code,
                    headers,
                    bytes(content),
                    request_count,
                )
        except httpx.HTTPError as exc:
            return _Fetched(
                requested_url,
                current_url,
                0,
                {},
                b"",
                request_count,
                error=f"{type(exc).__name__}: {exc}",
            )
    return _Fetched(
        requested_url,
        current_url,
        0,
        {},
        b"",
        request_count,
        error="redirect-limit-exceeded",
    )


def _decode(body: bytes, content_type: str) -> str:
    charset_match = re.search(r"charset=([^;\s]+)", content_type, re.I)
    encodings: list[str] = []
    if charset_match:
        encodings.append(charset_match.group(1).strip('"\''))
    encodings.extend(["utf-8", "windows-1252"])
    for encoding in encodings:
        try:
            return body.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", errors="replace")


def _safe_filename(url: str, suffix: str) -> str:
    parts = urlsplit(url)
    stem = re.sub(r"[^a-z0-9]+", "-", (parts.path.strip("/") or "home").casefold()).strip("-")
    stem = stem[-90:] or "page"
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    return f"{stem}-{digest}{suffix}"


def _write_bytes(root: Path, relative: Path, body: bytes) -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return str(relative)


def _probe_artifact(
    client: httpx.Client,
    url: str,
    kind: str,
    root: Path,
    start_host: str,
    limits: CrawlLimits,
) -> tuple[DiscoveryArtifact, bytes]:
    fetched = _bounded_fetch(
        client,
        url,
        start_host=start_host,
        limits=limits,
        max_bytes=min(limits.max_page_bytes, 10_000_000),
    )
    content_type = fetched.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().casefold()
    body = fetched.body
    outcome = "found"
    error = fetched.error
    saved_path: str | None = None
    if fetched.error:
        outcome = "failed"
    elif fetched.too_large:
        outcome = "too-large"
        error = "artifact-byte-limit"
    elif fetched.status_code in {404, 410}:
        outcome = "missing"
    elif not 200 <= fetched.status_code < 300:
        outcome = "http-error"
        error = f"http-{fetched.status_code}"
    elif body:
        extension = Path(urlsplit(fetched.final_url).path).suffix or ".txt"
        relative = Path("sources") / "discovery" / f"{kind}-{hashlib.sha256(fetched.final_url.encode()).hexdigest()[:10]}{extension}"
        saved_path = _write_bytes(root, relative, body)
    artifact = DiscoveryArtifact(
        kind=kind,
        requested_url=url,
        final_url=fetched.final_url,
        status_code=fetched.status_code,
        content_type=media_type or content_type,
        bytes_read=len(body),
        sha256=hashlib.sha256(body).hexdigest() if body else None,
        saved_path=saved_path,
        outcome=outcome,
        error=error,
    )
    return artifact, body


def _extract_text_urls(text: str, base_url: str) -> list[str]:
    markdown_targets = [left or right for left, right in MARKDOWN_LINK_RE.findall(text)]
    candidates = [*markdown_targets, *BARE_URL_RE.findall(text)]
    normalized: list[str] = []
    for candidate in candidates:
        candidate = html_module.unescape(candidate).strip("<>").rstrip(".,;:")
        if candidate.startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
            continue
        try:
            normalized.append(normalize_url(urljoin(base_url, candidate)))
        except ValueError:
            continue
    return list(dict.fromkeys(normalized))


def _parse_sitemap(body: bytes, source_url: str) -> tuple[list[str], list[str]]:
    if body[:2] == b"\x1f\x8b" or source_url.casefold().endswith(".gz"):
        try:
            body = gzip.decompress(body)
        except OSError:
            return [], []
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        return [], []
    local = root.tag.rsplit("}", 1)[-1].casefold()
    locations = [
        (element.text or "").strip()
        for element in root.iter()
        if element.tag.rsplit("}", 1)[-1].casefold() == "loc" and (element.text or "").strip()
    ]
    locations = [normalize_url(urljoin(source_url, value)) for value in locations]
    if local == "sitemapindex":
        return [], locations
    return locations, []


def _robots_parser(body: bytes, url: str, status_code: int) -> RobotFileParser:
    parser = RobotFileParser()
    parser.set_url(url)
    if status_code in {404, 410, 0}:
        parser.parse([])
    elif status_code in {401, 403}:
        parser.parse(["User-agent: *", "Disallow: /"])
    elif 200 <= status_code < 300:
        parser.parse(_decode(body, "text/plain").splitlines())
    else:
        parser.parse([])
    return parser


def _discover(
    client: httpx.Client,
    start_url: str,
    root: Path,
    limits: CrawlLimits,
) -> tuple[list[DiscoveryArtifact], RobotFileParser, list[str]]:
    parts = urlsplit(start_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    start_host = parts.hostname or ""
    artifacts: list[DiscoveryArtifact] = []
    artifact_bodies: dict[str, bytes] = {}
    probed: set[str] = set()

    for kind, path in DISCOVERY_CANDIDATES:
        url = normalize_url(urljoin(origin + "/", path.lstrip("/")))
        if url in probed:
            continue
        probed.add(url)
        artifact, body = _probe_artifact(client, url, kind, root, start_host, limits)
        artifacts.append(artifact)
        artifact_bodies[url] = body

    robots_artifact = next((item for item in artifacts if item.kind == "robots"), None)
    robots_body = artifact_bodies.get(robots_artifact.requested_url, b"") if robots_artifact else b""
    robots_url = robots_artifact.final_url or robots_artifact.requested_url if robots_artifact else urljoin(origin, "/robots.txt")
    robots_status = robots_artifact.status_code if robots_artifact else 0
    robots = _robots_parser(robots_body, robots_url, robots_status)

    declared_sitemaps = SITEMAP_DIRECTIVE_RE.findall(_decode(robots_body, "text/plain"))
    sitemap_queue: deque[str] = deque()
    for artifact in artifacts:
        if "sitemap" in artifact.kind and artifact.outcome == "found":
            sitemap_queue.append(artifact.final_url or artifact.requested_url)
    for value in declared_sitemaps:
        candidate = normalize_url(urljoin(robots_url, value))
        if urlsplit(candidate).hostname and _same_site(urlsplit(candidate).hostname or "", start_host, limits.allow_subdomains):
            sitemap_queue.append(candidate)

    sitemap_urls: list[str] = []
    seen_sitemaps: set[str] = set()
    while sitemap_queue and len(seen_sitemaps) < limits.max_sitemaps and len(sitemap_urls) < limits.max_sitemap_urls:
        sitemap_url = normalize_url(sitemap_queue.popleft())
        if sitemap_url in seen_sitemaps:
            continue
        seen_sitemaps.add(sitemap_url)
        body = artifact_bodies.get(sitemap_url)
        artifact = next(
            (
                item
                for item in artifacts
                if normalize_url(item.final_url or item.requested_url) == sitemap_url
            ),
            None,
        )
        if body is None:
            artifact, body = _probe_artifact(client, sitemap_url, "declared-sitemap", root, start_host, limits)
            artifacts.append(artifact)
            artifact_bodies[sitemap_url] = body
        if not artifact or artifact.outcome != "found":
            continue
        page_urls, nested_sitemaps = _parse_sitemap(body, sitemap_url)
        artifact.declared_urls = page_urls[: limits.max_sitemap_urls]
        for page_url in page_urls:
            page_parts = urlsplit(page_url)
            if page_parts.hostname and _same_site(page_parts.hostname, start_host, limits.allow_subdomains):
                sitemap_urls.append(page_url)
                if len(sitemap_urls) >= limits.max_sitemap_urls:
                    break
        for nested in nested_sitemaps:
            nested_parts = urlsplit(nested)
            if nested_parts.hostname and _same_site(nested_parts.hostname, start_host, limits.allow_subdomains):
                sitemap_queue.append(nested)

    discovery_urls: list[str] = []
    for artifact in artifacts:
        if artifact.kind not in {"llms", "llms-full", "ai-txt", "well-known-ai-txt"}:
            continue
        if artifact.outcome != "found":
            continue
        body = artifact_bodies.get(artifact.requested_url, b"")
        text = _decode(body, artifact.content_type)
        artifact.declared_urls = _extract_text_urls(text, artifact.final_url or artifact.requested_url)
        for candidate in artifact.declared_urls:
            candidate_parts = urlsplit(candidate)
            if candidate_parts.hostname and _same_site(candidate_parts.hostname, start_host, limits.allow_subdomains):
                discovery_urls.append(candidate)

    seeds = list(dict.fromkeys([start_url, *sitemap_urls, *discovery_urls]))
    return artifacts, robots, seeds


def _robot_directives(soup: BeautifulSoup, headers: dict[str, str]) -> set[str]:
    values: list[str] = []
    for tag in soup.find_all("meta"):
        name = str(tag.get("name", "")).casefold()
        if name in {"robots", "googlebot", "bingbot"}:
            values.append(str(tag.get("content", "")))
    values.append(headers.get("x-robots-tag", ""))
    return {
        item.strip().casefold()
        for value in values
        for item in re.split(r"[,\s]+", value)
        if item.strip()
    }


def _metadata(soup: BeautifulSoup, final_url: str) -> tuple[str, str | None, str | None, str]:
    title = soup.title.get_text(" ", strip=True) if soup.title else final_url
    title = re.sub(r"\s+", " ", title).strip()[:500]
    language = str(soup.html.get("lang", "")).strip()[:32] or None if soup.html else None
    description = None
    description_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if description_tag and description_tag.get("content"):
        description = re.sub(r"\s+", " ", str(description_tag.get("content"))).strip()[:2000] or None
    canonical = final_url
    canonical_tag = soup.find(
        "link",
        attrs={"rel": lambda value: value and "canonical" in [str(item).casefold() for item in (value if isinstance(value, list) else [value])]},
    )
    if canonical_tag and canonical_tag.get("href"):
        candidate = normalize_url(urljoin(final_url, str(canonical_tag.get("href"))))
        if urlsplit(candidate).hostname == urlsplit(final_url).hostname:
            canonical = candidate
    return title, language, description, canonical


def _declared_sitemaps(
    soup: BeautifulSoup,
    headers: dict[str, str],
    final_url: str,
    start_host: str,
    limits: CrawlLimits,
) -> list[str]:
    candidates: list[str] = []
    for tag in soup.find_all("link", href=True):
        rel = {str(value).casefold() for value in (tag.get("rel") or [])}
        if "sitemap" in rel:
            candidates.append(normalize_url(urljoin(final_url, str(tag.get("href")))))
    for candidate in LINK_HEADER_SITEMAP_RE.findall(headers.get("link", "")):
        candidates.append(normalize_url(urljoin(final_url, candidate)))
    result: list[str] = []
    for candidate in candidates:
        parts = urlsplit(candidate)
        if not parts.hostname or not _same_site(parts.hostname, start_host, limits.allow_subdomains):
            continue
        result.append(candidate)
    return list(dict.fromkeys(result))


def _load_declared_sitemaps(
    client: httpx.Client,
    sitemap_urls: Iterable[str],
    root: Path,
    start_host: str,
    limits: CrawlLimits,
    seen: set[str],
) -> tuple[list[DiscoveryArtifact], list[str]]:
    artifacts: list[DiscoveryArtifact] = []
    page_urls: list[str] = []
    queue: deque[str] = deque(sitemap_urls)
    while queue and len(seen) < limits.max_sitemaps and len(page_urls) < limits.max_sitemap_urls:
        sitemap_url = normalize_url(queue.popleft())
        if sitemap_url in seen:
            continue
        seen.add(sitemap_url)
        artifact, body = _probe_artifact(
            client,
            sitemap_url,
            "html-declared-sitemap",
            root,
            start_host,
            limits,
        )
        artifacts.append(artifact)
        if artifact.outcome != "found":
            continue
        pages, nested = _parse_sitemap(body, sitemap_url)
        artifact.declared_urls = pages[: limits.max_sitemap_urls]
        for page_url in pages:
            parts = urlsplit(page_url)
            if parts.hostname and _same_site(parts.hostname, start_host, limits.allow_subdomains):
                page_urls.append(page_url)
                if len(page_urls) >= limits.max_sitemap_urls:
                    break
        for nested_url in nested:
            parts = urlsplit(nested_url)
            if parts.hostname and _same_site(parts.hostname, start_host, limits.allow_subdomains):
                queue.append(nested_url)
    return artifacts, list(dict.fromkeys(page_urls))


def _page_type(soup: BeautifulSoup, final_url: str) -> str:
    path = urlsplit(final_url).path.rstrip("/")
    if path in {"", "/"}:
        return "homepage"
    lower = path.casefold()
    if re.search(r"/(blog|news|articles|posts)$", lower):
        return "blog-index"
    if re.search(r"/(category|categories|tag|tags|archive|archives)(/|$)", lower):
        return "archive-index"
    if soup.find("article"):
        return "article"
    links = soup.find_all("a", href=True)
    paragraphs = soup.find_all("p")
    if len(links) >= 15 and len(links) > max(1, len(paragraphs) * 2):
        return "listing"
    return "page"


def _links(soup: BeautifulSoup, final_url: str, start_host: str, limits: CrawlLimits) -> list[Link]:
    records: list[Link] = []
    seen: set[tuple[str, str]] = set()
    for anchor in soup.find_all("a", href=True):
        raw = str(anchor.get("href", "")).strip()
        if not raw or raw.startswith(("mailto:", "tel:", "javascript:", "data:")):
            continue
        candidate = normalize_url(urljoin(final_url, raw))
        parts = urlsplit(candidate)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            continue
        text = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip()
        rel = sorted({str(value).casefold() for value in (anchor.get("rel") or [])})
        key = (candidate, text)
        if key in seen:
            continue
        seen.add(key)
        records.append(
            Link(
                url=candidate,
                text=text,
                internal=_same_site(parts.hostname, start_host, limits.allow_subdomains),
                rel=rel,
            )
        )
    return records


def _absolutize_links(soup: BeautifulSoup, final_url: str) -> None:
    for tag in soup.find_all(True):
        for attribute in ("href", "src"):
            value = tag.get(attribute)
            if not value:
                continue
            raw = str(value).strip()
            if raw.startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
                continue
            try:
                tag[attribute] = normalize_url(urljoin(final_url, raw))
            except ValueError:
                continue


def _content_root(soup: BeautifulSoup, page_type: str) -> Tag:
    if page_type in {"homepage", "blog-index", "archive-index", "listing"}:
        return soup.body or soup
    for selector in ("article", "main", '[role="main"]'):
        root = soup.select_one(selector)
        if isinstance(root, Tag):
            return root
    return soup.body or soup


def _clean_html_to_markdown(
    html: str,
    *,
    final_url: str,
    canonical_url: str,
    title: str,
    language: str | None,
    description: str | None,
    page_type: str,
    parent_url: str | None,
    content_sha256: str,
) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed"]):
        tag.decompose()
    _absolutize_links(soup, final_url)
    root = _content_root(soup, page_type)
    body = markdownify(
        str(root),
        heading_style="ATX",
        bullets="-",
        strip=["form", "input", "textarea", "select", "button"],
    )
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    body = re.sub(r"[ \t]+\n", "\n", body)
    body = re.sub(r"\n{4,}", "\n\n\n", body).strip()
    if not re.search(r"^#\s+", body, re.M):
        body = f"# {title}\n\n{body}".rstrip()
    frontmatter = [
        "---",
        f"source_url: {json.dumps(final_url)}",
        f"canonical_url: {json.dumps(canonical_url)}",
        f"title: {json.dumps(title, ensure_ascii=False)}",
        f"language: {json.dumps(language)}",
        f"description: {json.dumps(description, ensure_ascii=False)}",
        f"page_type: {json.dumps(page_type)}",
        f"parent_url: {json.dumps(parent_url)}",
        f"source_sha256: {json.dumps(content_sha256)}",
        "processor: \"document-foundry-website-crawler\"",
        "---",
        "",
    ]
    return "\n".join(frontmatter) + body + "\n"


def _markdown_filename(url: str) -> str:
    return _safe_filename(url, ".md")


def _source_filename(url: str) -> str:
    return _safe_filename(url, ".html")


def _corpus_sitemap(result: CrawlResult) -> str:
    lines = [
        "# Corpus Sitemap",
        "",
        f"- Start URL: [{result.start_url}]({result.start_url})",
        f"- Pages: {len(result.pages)}",
        f"- Crawl ID: `{result.crawl_id}`",
        f"- Stop reason: `{result.stop_reason}`",
        "",
        "## Pages",
        "",
        "| Title | Type | URL | Markdown | Inbound | Outbound |",
        "| --- | --- | --- | --- | ---: | ---: |",
    ]
    for page in result.pages:
        title = page.title.replace("|", "\\|")
        lines.append(
            f"| {title} | {page.page_type} | [{page.canonical_url}]({page.canonical_url}) | "
            f"`{page.markdown_path}` | {len(page.inbound_urls)} | {len(page.outbound_links)} |"
        )
    for page in result.pages:
        lines.extend(["", f"## {page.title}", "", f"- URL: [{page.canonical_url}]({page.canonical_url})", f"- Type: `{page.page_type}`"])
        if page.parent_url:
            lines.append(f"- Discovered from: [{page.parent_url}]({page.parent_url})")
        if page.inbound_urls:
            lines.extend(["", "### Inbound links", ""])
            lines.extend(f"- [{url}]({url})" for url in page.inbound_urls)
        internal = [link for link in page.outbound_links if link.internal]
        external = [link for link in page.outbound_links if not link.internal]
        if internal:
            lines.extend(["", "### Internal links", ""])
            lines.extend(f"- [{link.text or link.url}]({link.url})" for link in internal)
        if external:
            lines.extend(["", "### External links", ""])
            lines.extend(f"- [{link.text or link.url}]({link.url})" for link in external)
    return "\n".join(lines).rstrip() + "\n"


def _ecosystem_map(result: CrawlResult) -> str:
    external: dict[str, dict[str, object]] = {}
    for page in result.pages:
        for link in page.outbound_links:
            if link.internal:
                continue
            host = (urlsplit(link.url).hostname or "unknown").casefold()
            record = external.setdefault(host, {"count": 0, "from": set(), "examples": []})
            record["count"] = int(record["count"]) + 1
            record["from"].add(page.canonical_url)
            examples = record["examples"]
            if isinstance(examples, list) and len(examples) < 5:
                examples.append({"url": link.url, "text": link.text})

    lines = [
        "# Domain Ecosystem Map",
        "",
        f"- Domain: `{urlsplit(result.start_url).hostname or ''}`",
        f"- Crawled pages: {len(result.pages)}",
        f"- Discovery artifacts found: {sum(item.outcome == 'found' for item in result.discovery)}",
        f"- Linked external domains: {len(external)}",
        "",
        "## Discovery artifacts",
        "",
        "| Kind | URL | Outcome | Declared URLs |",
        "| --- | --- | --- | ---: |",
    ]
    for artifact in result.discovery:
        artifact_url = artifact.final_url or artifact.requested_url
        lines.append(
            f"| {artifact.kind} | [{artifact_url}]({artifact_url}) | {artifact.outcome} | {len(artifact.declared_urls)} |"
        )
    lines.extend(["", "## External domains", ""])
    if not external:
        lines.append("*No external HTTP links were found in the accepted pages.*")
    else:
        for host, record in sorted(external.items(), key=lambda item: (-int(item[1]["count"]), item[0])):
            lines.extend([
                f"### {host}",
                "",
                f"- Links: {record['count']}",
                f"- Linked from pages: {len(record['from'])}",
                "",
            ])
            for example in record["examples"]:
                label = example["text"] or example["url"]
                lines.append(f"- [{label}]({example['url']})")
    return "\n".join(lines).rstrip() + "\n"


def crawl_site(
    start_url: str,
    output_root: Path,
    *,
    limits: CrawlLimits | None = None,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> CrawlResult:
    limits = limits or CrawlLimits.from_environment()
    if limits.max_pages < 1 or limits.max_attempts < 1:
        raise ValueError("Crawl page and attempt limits must be positive.")
    output_root.mkdir(parents=True, exist_ok=True)
    start_url = _validate_public_url(start_url, limits)
    start_host = urlsplit(start_url).hostname or ""
    crawl_id = str(uuid4())
    started = time.monotonic()
    headers = {
        "User-Agent": limits.user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml,text/xml,text/plain;q=0.9,*/*;q=0.1",
        "Accept-Language": "en,es;q=0.8,*;q=0.5",
    }
    factory = client_factory or (
        lambda: httpx.Client(headers=headers, follow_redirects=False, timeout=limits.timeout_seconds)
    )
    pages: list[PageRecord] = []
    skipped: list[dict] = []
    attempts = 0
    total_bytes = 0
    stop_reason = "frontier-exhausted"
    last_request_at: float | None = None

    with factory() as client:
        discovery, robots, seeds = _discover(client, start_url, output_root, limits)
        seen_declared_sitemaps = {
            normalize_url(item.final_url or item.requested_url)
            for item in discovery
            if "sitemap" in item.kind
        }
        queue: deque[_QueuedURL] = deque()
        queued: set[str] = set()
        for index, seed in enumerate(seeds):
            try:
                seed = _validate_public_url(seed, limits, start_host)
            except RuntimeError:
                continue
            if seed not in queued:
                queue.append(_QueuedURL(seed, 0 if index == 0 else 1, None, "start" if index == 0 else "discovery"))
                queued.add(seed)
        visited: set[str] = set()

        while queue:
            if len(pages) >= limits.max_pages:
                stop_reason = "page-limit"
                break
            if attempts >= limits.max_attempts:
                stop_reason = "attempt-limit"
                break
            if time.monotonic() - started >= limits.max_duration_seconds:
                stop_reason = "duration-limit"
                break
            if total_bytes >= limits.max_total_bytes:
                stop_reason = "byte-limit"
                break
            item = queue.popleft()
            if item.url in visited:
                continue
            visited.add(item.url)
            attempts += 1
            if not robots.can_fetch(limits.user_agent, item.url):
                skipped.append({"url": item.url, "reason": "robots-disallowed", "depth": item.depth})
                continue
            if last_request_at is not None and limits.min_delay_seconds > 0:
                remaining = limits.min_delay_seconds - (time.monotonic() - last_request_at)
                if remaining > 0:
                    time.sleep(remaining)
            remaining_bytes = limits.max_total_bytes - total_bytes
            if remaining_bytes <= 0:
                stop_reason = "byte-limit"
                break
            last_request_at = time.monotonic()
            fetched = _bounded_fetch(
                client,
                item.url,
                start_host=start_host,
                limits=limits,
                max_bytes=min(limits.max_page_bytes, remaining_bytes),
            )
            total_bytes += len(fetched.body)
            media_type = fetched.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
            if fetched.error:
                skipped.append({"url": item.url, "reason": fetched.error, "depth": item.depth})
                continue
            if fetched.too_large:
                skipped.append({"url": item.url, "reason": "page-byte-limit", "depth": item.depth})
                continue
            if fetched.status_code != 200:
                skipped.append({"url": item.url, "reason": f"http-{fetched.status_code}", "depth": item.depth})
                continue
            if media_type not in HTML_TYPES:
                skipped.append({"url": item.url, "reason": f"unsupported-content-type:{media_type or 'unknown'}", "depth": item.depth})
                continue

            decoded = _decode(fetched.body, fetched.headers.get("content-type", ""))
            soup = BeautifulSoup(decoded, "html.parser")
            declared_sitemaps = _declared_sitemaps(
                soup,
                fetched.headers,
                fetched.final_url,
                start_host,
                limits,
            )
            if declared_sitemaps:
                new_artifacts, declared_pages = _load_declared_sitemaps(
                    client,
                    declared_sitemaps,
                    output_root,
                    start_host,
                    limits,
                    seen_declared_sitemaps,
                )
                discovery.extend(new_artifacts)
                for candidate in declared_pages:
                    if candidate in queued or candidate in visited:
                        continue
                    queued.add(candidate)
                    queue.append(_QueuedURL(candidate, 1, None, "html-sitemap"))
            directives = _robot_directives(soup, fetched.headers)
            noindex = "noindex" in directives or "none" in directives
            nofollow = "nofollow" in directives or "none" in directives
            title, language, description, canonical_url = _metadata(soup, fetched.final_url)
            page_type = _page_type(soup, fetched.final_url)
            links = _links(soup, fetched.final_url, start_host, limits)
            source_sha256 = hashlib.sha256(fetched.body).hexdigest()
            source_relative = Path("sources") / "pages" / _source_filename(fetched.final_url)
            markdown_relative = Path("markdown") / "pages" / _markdown_filename(canonical_url)
            _write_bytes(output_root, source_relative, fetched.body)

            if not noindex:
                markdown = _clean_html_to_markdown(
                    decoded,
                    final_url=fetched.final_url,
                    canonical_url=canonical_url,
                    title=title,
                    language=language,
                    description=description,
                    page_type=page_type,
                    parent_url=item.parent_url,
                    content_sha256=source_sha256,
                )
                markdown_path = output_root / markdown_relative
                markdown_path.parent.mkdir(parents=True, exist_ok=True)
                markdown_path.write_text(markdown, encoding="utf-8")
                pages.append(
                    PageRecord(
                        id=str(uuid4()),
                        requested_url=item.url,
                        final_url=fetched.final_url,
                        canonical_url=canonical_url,
                        parent_url=item.parent_url,
                        depth=item.depth,
                        title=title,
                        language=language,
                        description=description,
                        page_type=page_type,
                        status_code=fetched.status_code,
                        content_type=fetched.headers.get("content-type", ""),
                        bytes_read=len(fetched.body),
                        content_sha256=source_sha256,
                        source_path=str(source_relative),
                        markdown_path=str(markdown_relative),
                        noindex=noindex,
                        nofollow=nofollow,
                        outbound_links=links,
                    )
                )
            else:
                skipped.append({"url": item.url, "reason": "page-noindex", "depth": item.depth, "source_path": str(source_relative)})

            if nofollow or item.depth >= limits.max_depth:
                continue
            internal_links = [
                link.url
                for link in links
                if link.internal and "nofollow" not in link.rel
            ]
            for candidate in list(dict.fromkeys(internal_links))[: limits.max_links_per_page]:
                if candidate in queued or candidate in visited:
                    continue
                queued.add(candidate)
                queue.append(_QueuedURL(candidate, item.depth + 1, fetched.final_url, "page-link"))

    by_url = {page.canonical_url: page for page in pages}
    inbound: dict[str, set[str]] = defaultdict(set)
    for page in pages:
        for link in page.outbound_links:
            if link.internal and link.url in by_url:
                inbound[link.url].add(page.canonical_url)
    for page in pages:
        page.inbound_urls = sorted(inbound.get(page.canonical_url, set()))

    result = CrawlResult(
        crawl_id=crawl_id,
        start_url=start_url,
        output_root=str(output_root),
        stop_reason=stop_reason,
        attempts=attempts,
        total_bytes=total_bytes,
        pages=pages,
        discovery=discovery,
        skipped=skipped,
        package_manifest_path="manifest.json",
        manifest_path="crawl-manifest.json",
        corpus_sitemap_path="markdown/corpus-sitemap.md",
        link_graph_path="ecosystem/link-graph.json",
        pages_catalog_path="ecosystem/pages.json",
        ecosystem_map_path="markdown/ecosystem-map.md",
    )

    ecosystem_dir = output_root / "ecosystem"
    ecosystem_dir.mkdir(parents=True, exist_ok=True)
    (output_root / result.corpus_sitemap_path).write_text(_corpus_sitemap(result), encoding="utf-8")
    (output_root / result.ecosystem_map_path).write_text(_ecosystem_map(result), encoding="utf-8")
    graph = {
        "format": "document-foundry-link-graph-v1",
        "crawl_id": crawl_id,
        "start_url": start_url,
        "nodes": [
            {
                "url": page.canonical_url,
                "title": page.title,
                "page_type": page.page_type,
                "markdown_path": page.markdown_path,
                "source_path": page.source_path,
                "inbound_urls": page.inbound_urls,
            }
            for page in pages
        ],
        "edges": [
            {
                "from": page.canonical_url,
                "to": link.url,
                "text": link.text,
                "internal": link.internal,
                "rel": link.rel,
            }
            for page in pages
            for link in page.outbound_links
        ],
    }
    (output_root / result.link_graph_path).write_text(json.dumps(graph, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pages_catalog = {
        "format": "document-foundry-pages-v1",
        "crawl_id": crawl_id,
        "start_url": start_url,
        "pages": [
            {
                **{key: value for key, value in asdict(page).items() if key != "outbound_links"},
                "outbound_links": [asdict(link) for link in page.outbound_links],
            }
            for page in pages
        ],
    }
    (output_root / result.pages_catalog_path).write_text(
        json.dumps(pages_catalog, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (ecosystem_dir / "discovery.json").write_text(
        json.dumps([asdict(item) for item in discovery], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    manifest = {
        "format": "document-foundry-website-crawl-v1",
        "crawl_id": crawl_id,
        "start_url": start_url,
        "stop_reason": stop_reason,
        "attempts": attempts,
        "accepted_pages": len(pages),
        "skipped_pages": len(skipped),
        "total_bytes": total_bytes,
        "limits": asdict(limits),
        "artifacts": {
            "corpus_sitemap": result.corpus_sitemap_path,
            "link_graph": result.link_graph_path,
            "pages_catalog": result.pages_catalog_path,
            "ecosystem_map": result.ecosystem_map_path,
            "discovery": "ecosystem/discovery.json",
        },
        "pages": [
            {
                **{key: value for key, value in asdict(page).items() if key != "outbound_links"},
                "outbound_links": [asdict(link) for link in page.outbound_links],
            }
            for page in pages
        ],
        "skipped": skipped,
    }
    (output_root / result.manifest_path).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    discovery_sources = sorted(
        item.saved_path for item in discovery if item.saved_path
    )
    page_sources = sorted(page.source_path for page in pages)
    page_documents = sorted(page.markdown_path for page in pages)
    package_manifest = {
        "format": "document-foundry-package-v1",
        "package_type": "domain-crawl",
        "crawl_id": crawl_id,
        "requested_url": start_url,
        "delivery_mode": "non-persistent-system-to-system",
        "summary": {
            "stop_reason": stop_reason,
            "accepted_pages": len(pages),
            "skipped_pages": len(skipped),
            "discovery_artifacts": len(discovery_sources),
            "total_bytes_retrieved": total_bytes,
        },
        "mappings": {
            "crawl_manifest": result.manifest_path,
            "corpus_sitemap": result.corpus_sitemap_path,
            "ecosystem_map": result.ecosystem_map_path,
            "link_graph": result.link_graph_path,
            "pages_catalog": result.pages_catalog_path,
            "discovery_catalog": "ecosystem/discovery.json",
        },
        "documents": page_documents,
        "sources": {
            "pages": page_sources,
            "discovery": discovery_sources,
        },
    }
    (output_root / result.package_manifest_path).write_text(
        json.dumps(package_manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return result


def _zip_tree(root: Path, destination: Path) -> None:
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file() and path != destination:
                archive.write(path, str(path.relative_to(root)))


def _cleanup(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


@router.post("/v1/crawl", response_class=FileResponse)
def crawl_non_persistent(payload: CrawlRequest) -> FileResponse:
    limits = CrawlLimits.from_environment()
    if payload.max_pages is not None:
        limits = CrawlLimits(**{**asdict(limits), "max_pages": payload.max_pages})
    if payload.max_depth is not None:
        limits = CrawlLimits(**{**asdict(limits), "max_depth": payload.max_depth})
    temp_root = Path(tempfile.mkdtemp(prefix="document-foundry-crawl-"))
    bundle_root = temp_root / "bundle"
    try:
        result = crawl_site(str(payload.url), bundle_root, limits=limits)
        archive_path = temp_root / "website-corpus.zip"
        _zip_tree(bundle_root, archive_path)
    except Exception as exc:
        _cleanup(temp_root)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    host = urlsplit(result.start_url).hostname or "website"
    filename = re.sub(r"[^a-z0-9.-]+", "-", host.casefold()).strip("-") or "website"
    return FileResponse(
        archive_path,
        media_type="application/zip",
        filename=f"{filename}-document-foundry-corpus.zip",
        headers={
            "X-Document-Foundry-Crawl-Id": result.crawl_id,
            "X-Document-Foundry-Pages": str(len(result.pages)),
            "X-Document-Foundry-Stop-Reason": result.stop_reason,
        },
        background=BackgroundTask(_cleanup, temp_root),
    )
