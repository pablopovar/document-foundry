from __future__ import annotations

import json
import zipfile
from pathlib import Path

import httpx

from document_foundry.website_crawler import CrawlLimits, _zip_tree, crawl_site


SITE = "https://example.test"


def client_factory(routes: dict[str, tuple[int, str, str]]):
    def handler(request: httpx.Request) -> httpx.Response:
        status, content_type, body = routes.get(
            str(request.url),
            (404, "text/plain", "missing"),
        )
        return httpx.Response(
            status,
            headers={"Content-Type": content_type},
            content=body.encode("utf-8"),
            request=request,
        )

    return lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def limits(**changes) -> CrawlLimits:
    values = {
        "max_pages": 20,
        "max_attempts": 50,
        "max_depth": 5,
        "max_links_per_page": 100,
        "max_duration_seconds": 30,
        "timeout_seconds": 5,
        "max_page_bytes": 1_000_000,
        "max_total_bytes": 10_000_000,
        "max_redirects": 3,
        "min_delay_seconds": 0,
        "user_agent": "FoundryTest/1",
        "allow_subdomains": False,
        "validate_public_ips": False,
        "max_sitemaps": 10,
        "max_sitemap_urls": 100,
    }
    values.update(changes)
    return CrawlLimits(**values)


def test_preserves_links_discovers_ecosystem_and_maps_corpus(tmp_path: Path) -> None:
    routes = {
        f"{SITE}/robots.txt": (
            200,
            "text/plain",
            f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n",
        ),
        f"{SITE}/sitemap.xml": (
            200,
            "application/xml",
            f"<?xml version='1.0'?><urlset><url><loc>{SITE}/</loc></url><url><loc>{SITE}/blog/</loc></url><url><loc>{SITE}/blog/post-1</loc></url></urlset>",
        ),
        f"{SITE}/sitemap_index.xml": (404, "text/plain", "missing"),
        f"{SITE}/wp-sitemap.xml": (404, "text/plain", "missing"),
        f"{SITE}/llms.txt": (200, "text/markdown", "# Docs\n\n- [Blog](/blog/)"),
        f"{SITE}/llms-full.txt": (404, "text/plain", "missing"),
        f"{SITE}/ai.txt": (200, "text/plain", "Training: prohibited"),
        f"{SITE}/.well-known/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/security.txt": (200, "text/plain", "Contact: mailto:security@example.test"),
        f"{SITE}/": (
            200,
            "text/html; charset=utf-8",
            "<html lang='en'><head><title>Home</title></head><body><nav><a href='/blog/'>Blog</a></nav><main><h1>Welcome</h1><p>Start here.</p></main></body></html>",
        ),
        f"{SITE}/blog/": (
            200,
            "text/html",
            "<html><head><title>Blog</title></head><body><main><h1>Blog</h1><a href='/blog/post-1'>First post</a></main></body></html>",
        ),
        f"{SITE}/blog/post-1": (
            200,
            "text/html",
            "<html><head><title>First post</title></head><body><article><h1>First post</h1><p>Text.</p><a href='/'>Home</a><a href='https://outside.test/item'>External</a></article></body></html>",
        ),
    }
    result = crawl_site(
        f"{SITE}/",
        tmp_path,
        limits=limits(),
        client_factory=client_factory(routes),
    )

    assert {page.page_type for page in result.pages} >= {"homepage", "blog-index", "article"}
    home = next(page for page in result.pages if page.canonical_url == f"{SITE}/")
    home_markdown = (tmp_path / home.markdown_path).read_text(encoding="utf-8")
    assert f"[Blog]({SITE}/blog/)" in home_markdown

    corpus_map = (tmp_path / result.corpus_sitemap_path).read_text(encoding="utf-8")
    assert f"[{SITE}/blog/post-1]({SITE}/blog/post-1)" in corpus_map
    assert "### Internal links" in corpus_map

    discovery = json.loads((tmp_path / "ecosystem/discovery.json").read_text(encoding="utf-8"))
    kinds = {item["kind"]: item["outcome"] for item in discovery}
    assert kinds["robots"] == "found"
    assert kinds["sitemap"] == "found"
    assert kinds["llms"] == "found"
    assert kinds["ai-txt"] == "found"
    assert kinds["security"] == "found"

    graph = json.loads((tmp_path / result.link_graph_path).read_text(encoding="utf-8"))
    assert any(edge["to"] == f"{SITE}/blog/" for edge in graph["edges"])
    assert any(edge["to"] == "https://outside.test/item" and not edge["internal"] for edge in graph["edges"])

    package_manifest = json.loads(
        (tmp_path / result.package_manifest_path).read_text(encoding="utf-8")
    )
    assert package_manifest["package_type"] == "domain-crawl"
    assert package_manifest["mappings"]["crawl_manifest"] == "crawl-manifest.json"
    assert package_manifest["mappings"]["pages_catalog"] == "ecosystem/pages.json"
    assert home.markdown_path in package_manifest["documents"]
    assert home.source_path in package_manifest["sources"]["pages"]

    pages_catalog = json.loads(
        (tmp_path / result.pages_catalog_path).read_text(encoding="utf-8")
    )
    assert any(page["canonical_url"] == f"{SITE}/blog/post-1" for page in pages_catalog["pages"])


def test_sitemap_seeds_unlinked_pages_and_generated_map_exists(tmp_path: Path) -> None:
    routes = {
        f"{SITE}/robots.txt": (404, "text/plain", "missing"),
        f"{SITE}/sitemap.xml": (
            200,
            "application/xml",
            f"<urlset><url><loc>{SITE}/</loc></url><url><loc>{SITE}/hidden</loc></url></urlset>",
        ),
        f"{SITE}/sitemap_index.xml": (404, "text/plain", "missing"),
        f"{SITE}/wp-sitemap.xml": (404, "text/plain", "missing"),
        f"{SITE}/llms.txt": (404, "text/plain", "missing"),
        f"{SITE}/llms-full.txt": (404, "text/plain", "missing"),
        f"{SITE}/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/security.txt": (404, "text/plain", "missing"),
        f"{SITE}/": (200, "text/html", "<html><head><title>Home</title></head><body><h1>Home</h1></body></html>"),
        f"{SITE}/hidden": (200, "text/html", "<html><head><title>Hidden</title></head><body><h1>Hidden</h1></body></html>"),
    }
    result = crawl_site(
        f"{SITE}/",
        tmp_path,
        limits=limits(),
        client_factory=client_factory(routes),
    )
    assert {page.canonical_url for page in result.pages} == {f"{SITE}/", f"{SITE}/hidden"}
    assert (tmp_path / "markdown/corpus-sitemap.md").is_file()


def test_robots_disallow_is_respected(tmp_path: Path) -> None:
    routes = {
        f"{SITE}/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /private"),
        f"{SITE}/sitemap.xml": (
            200,
            "application/xml",
            f"<urlset><url><loc>{SITE}/</loc></url><url><loc>{SITE}/private</loc></url></urlset>",
        ),
        f"{SITE}/sitemap_index.xml": (404, "text/plain", "missing"),
        f"{SITE}/wp-sitemap.xml": (404, "text/plain", "missing"),
        f"{SITE}/llms.txt": (404, "text/plain", "missing"),
        f"{SITE}/llms-full.txt": (404, "text/plain", "missing"),
        f"{SITE}/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/security.txt": (404, "text/plain", "missing"),
        f"{SITE}/": (200, "text/html", "<html><head><title>Home</title></head><body><a href='/private'>Private</a></body></html>"),
        f"{SITE}/private": (200, "text/html", "<html><head><title>Private</title></head><body>secret</body></html>"),
    }
    result = crawl_site(
        f"{SITE}/",
        tmp_path,
        limits=limits(),
        client_factory=client_factory(routes),
    )
    assert {page.canonical_url for page in result.pages} == {f"{SITE}/"}
    assert any(item["url"] == f"{SITE}/private" and item["reason"] == "robots-disallowed" for item in result.skipped)


def test_html_declared_sitemap_is_followed_and_noindex_markdown_is_excluded(tmp_path: Path) -> None:
    routes = {
        f"{SITE}/robots.txt": (200, "text/plain", "User-agent: *\nAllow: /"),
        f"{SITE}/sitemap.xml": (404, "text/plain", "missing"),
        f"{SITE}/sitemap_index.xml": (404, "text/plain", "missing"),
        f"{SITE}/wp-sitemap.xml": (404, "text/plain", "missing"),
        f"{SITE}/llms.txt": (404, "text/plain", "missing"),
        f"{SITE}/llms-full.txt": (404, "text/plain", "missing"),
        f"{SITE}/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/security.txt": (404, "text/plain", "missing"),
        f"{SITE}/": (
            200,
            "text/html",
            "<html><head><title>Home</title><link rel='sitemap' href='/content-map.xml'></head><body><h1>Home</h1></body></html>",
        ),
        f"{SITE}/content-map.xml": (
            200,
            "application/xml",
            f"<urlset><url><loc>{SITE}/declared</loc></url><url><loc>{SITE}/hidden</loc></url></urlset>",
        ),
        f"{SITE}/declared": (200, "text/html", "<html><head><title>Declared</title></head><body><h1>Declared</h1></body></html>"),
        f"{SITE}/hidden": (200, "text/html", "<html><head><title>Hidden</title><meta name='robots' content='noindex'></head><body><h1>Hidden</h1></body></html>"),
    }
    result = crawl_site(
        f"{SITE}/",
        tmp_path,
        limits=limits(),
        client_factory=client_factory(routes),
    )
    assert f"{SITE}/declared" in {page.canonical_url for page in result.pages}
    assert f"{SITE}/hidden" not in {page.canonical_url for page in result.pages}
    assert any(item.kind == "html-declared-sitemap" and item.outcome == "found" for item in result.discovery)
    hidden_markdown = list((tmp_path / "markdown/pages").glob("hidden-*.md"))
    assert hidden_markdown == []
    assert any(item["reason"] == "page-noindex" and item["url"] == f"{SITE}/hidden" for item in result.skipped)


def test_zip_package_contains_manifests_documents_sources_and_mappings(tmp_path: Path) -> None:
    routes = {
        f"{SITE}/robots.txt": (200, "text/plain", "User-agent: *\nAllow: /"),
        f"{SITE}/sitemap.xml": (404, "text/plain", "missing"),
        f"{SITE}/sitemap_index.xml": (404, "text/plain", "missing"),
        f"{SITE}/wp-sitemap.xml": (404, "text/plain", "missing"),
        f"{SITE}/llms.txt": (200, "text/markdown", "# Example\n\n[Home](/)"),
        f"{SITE}/llms-full.txt": (404, "text/plain", "missing"),
        f"{SITE}/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/ai.txt": (404, "text/plain", "missing"),
        f"{SITE}/.well-known/security.txt": (404, "text/plain", "missing"),
        f"{SITE}/": (
            200,
            "text/html",
            "<html><head><title>Home</title></head><body><h1>Home</h1><a href='/about'>About</a></body></html>",
        ),
        f"{SITE}/about": (
            200,
            "text/html",
            "<html><head><title>About</title></head><body><main><h1>About</h1></main></body></html>",
        ),
    }
    bundle_root = tmp_path / "bundle"
    result = crawl_site(
        f"{SITE}/",
        bundle_root,
        limits=limits(),
        client_factory=client_factory(routes),
    )
    archive_path = tmp_path / "corpus.zip"
    _zip_tree(bundle_root, archive_path)

    with zipfile.ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        assert "manifest.json" in names
        assert "crawl-manifest.json" in names
        assert "markdown/corpus-sitemap.md" in names
        assert "markdown/ecosystem-map.md" in names
        assert "ecosystem/discovery.json" in names
        assert "ecosystem/link-graph.json" in names
        assert "ecosystem/pages.json" in names
        assert set(page.markdown_path for page in result.pages) <= names
        assert set(page.source_path for page in result.pages) <= names
