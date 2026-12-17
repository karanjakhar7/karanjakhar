from __future__ import annotations

import argparse
import email.utils
import html
import http.server
import json
import math
import os
import re
import shutil
import socketserver
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import markdown
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pygments.formatters import HtmlFormatter


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.yaml"
CONTENT_ROOT = ROOT / "content"
BLOG_ROOT = CONTENT_ROOT / "blog"
PAGES_ROOT = CONTENT_ROOT / "pages"
CNAME_PATH = ROOT / "CNAME"
REDIRECT_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Redirecting...</title>
  <meta http-equiv="refresh" content="0; url={target}">
  <link rel="canonical" href="{canonical}">
  <meta name="robots" content="noindex">
  <script>location.replace({target_json});</script>
</head>
<body>
  <p>Redirecting to <a href="{target}">{target}</a>.</p>
</body>
</html>
"""
SECTION_PAGE_TARGETS = {
    "about": "/#about",
    "contact": "/#contact",
}
# Resolve legacy frontmatter and bookmarked archive filters the same way.
CATEGORY_ALIASES = {
    "notions": "Note to Self",
    "philosophy": "Note to Self",
    "work": "Projects",
}


@dataclass
class ContentItem:
    title: str
    slug: str
    content_type: str
    source_path: Path
    output_rel_path: str
    url: str
    legacy_paths: list[str]
    summary: str
    tags: list[str]
    category: str
    draft: bool
    html_body: str
    raw_body: str
    pinned: bool = False
    word_count: int = 0
    date_value: date | None = None
    date_display: str | None = None
    reading_time: int | None = None
    show_in_nav: bool = False
    nav_order: int = 9999

    @property
    def canonical_url(self) -> str:
        return self.url


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the karanjakhar.net static site.")
    parser.add_argument("--serve", action="store_true", help="Serve the output directory after building.")
    parser.add_argument("--port", type=int, default=8000, help="Port for --serve (default: 8000).")
    parser.add_argument("--drafts", action="store_true", help="Include draft content.")
    parser.add_argument("--clean", action="store_true", help="Delete the output directory before building.")
    return parser.parse_args()


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}

    required_sections = ("site", "hero", "about", "social", "build", "theme")
    for key in required_sections:
        if key not in config:
            raise ValueError(f"Missing required config section: {key}")

    site_required = ("title", "author", "description", "base_url", "language", "timezone")
    for key in site_required:
        if key not in config["site"]:
            raise ValueError(f"Missing required site config value: site.{key}")

    if "output_dir" not in config["build"]:
        raise ValueError("Missing required build config value: build.output_dir")

    return config


def normalize_link_items(items: Any) -> list[dict[str, str]]:
    if not items:
        return []
    if not isinstance(items, list):
        raise ValueError("Navigation links must be a list of mappings.")

    normalized: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"Invalid navigation link: {item!r}")
        title = str(item.get("title", "")).strip()
        url = str(item.get("url", "")).strip()
        if not title and not url:
            continue
        if not title or not url:
            raise ValueError(f"Navigation links require title and url: {item!r}")
        normalized.append(
            {
                "title": title,
                "url": url,
                "external": bool(item.get("external", url.startswith(("http://", "https://", "mailto:")))),
            }
        )
    return normalized


def parse_frontmatter(text: str, source_path: Path) -> tuple[dict[str, Any], str]:
    normalized = text.lstrip("\ufeff")
    if not normalized.startswith("---\n"):
        raise ValueError(f"{source_path} is missing YAML frontmatter.")

    parts = normalized.split("\n---\n", 1)
    if len(parts) != 2:
        raise ValueError(f"{source_path} has malformed YAML frontmatter.")

    metadata = yaml.safe_load(parts[0][4:]) or {}
    body = parts[1].lstrip("\n")
    return metadata, body


def parse_date(value: Any, source_path: Path) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for candidate in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(value, candidate).date()
            except ValueError:
                continue
    raise ValueError(f"Unsupported date value in {source_path}: {value!r}")


def markdown_to_html(body: str) -> str:
    renderer = markdown.Markdown(
        extensions=["fenced_code", "codehilite", "tables", "smarty", "toc"],
        extension_configs={
            "codehilite": {"guess_lang": False, "css_class": "codehilite"},
            "toc": {"permalink": False},
        },
        output_format="html5",
    )
    return renderer.convert(body)


def build_summary(body: str, fallback: str = "") -> str:
    paragraphs = [segment.strip() for segment in re.split(r"\n\s*\n", body) if segment.strip()]
    candidate = ""
    for paragraph in paragraphs:
        cleaned = re.sub(r"^#+\s*", "", paragraph)
        cleaned = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", cleaned)
        cleaned = re.sub(r"\[[^\]]+\]\([^)]+\)", lambda match: match.group(0).split("](")[0][1:], cleaned)
        cleaned = re.sub(r"[*_>`#-]", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned:
            candidate = cleaned
            break
    if not candidate:
        candidate = fallback.strip()
    if len(candidate) <= 220:
        return candidate
    trimmed = candidate[:220].rsplit(" ", 1)[0].strip()
    return f"{trimmed}..."


def reading_time_for_body(body: str) -> int:
    words = re.findall(r"\b\w+\b", body)
    return max(1, math.ceil(len(words) / 200))


def word_count_for_body(body: str) -> int:
    return len(re.findall(r"\b\w+\b", body))


def coerce_tags(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(tag).strip() for tag in value if str(tag).strip()]
    if isinstance(value, str):
        return [tag.strip() for tag in value.split(",") if tag.strip()]
    raise ValueError(f"Unsupported tags value: {value!r}")


def load_content(directory: Path, content_type: str, include_drafts: bool) -> list[ContentItem]:
    items: list[ContentItem] = []
    for path in sorted(directory.glob("*.md")):
        metadata, body = parse_frontmatter(path.read_text(encoding="utf-8"), path)
        title = str(metadata.get("title", "")).strip()
        if not title:
            raise ValueError(f"Missing title in {path}")

        slug = str(metadata.get("slug") or path.stem).strip()
        if not slug:
            raise ValueError(f"Missing slug for {path}")

        draft = bool(metadata.get("draft", False))
        if draft and not include_drafts:
            continue

        html_body = markdown_to_html(body)
        summary = str(metadata.get("summary") or build_summary(body, fallback=title))
        tags = coerce_tags(metadata.get("tags"))
        category = str(metadata.get("category") or "").strip()
        pinned = bool(metadata.get("pinned", False))

        if content_type == "post":
            category = CATEGORY_ALIASES.get(category.lower(), category)
            item_date = parse_date(metadata.get("date"), path)
            url = f"/blog/{slug}/"
            output_rel_path = f"blog/{slug}/index.html"
            legacy_paths = [f"{path.stem}.html"]
            item = ContentItem(
                title=title,
                slug=slug,
                content_type=content_type,
                source_path=path,
                output_rel_path=output_rel_path,
                url=url,
                legacy_paths=legacy_paths,
                summary=summary,
                tags=tags,
                category=category,
                draft=draft,
                html_body=html_body,
                raw_body=body,
                pinned=pinned,
                word_count=word_count_for_body(body),
                date_value=item_date,
                date_display=item_date.strftime("%B %-d, %Y") if os.name != "nt" else item_date.strftime("%B %#d, %Y"),
                reading_time=reading_time_for_body(body),
            )
        else:
            url = f"/{slug}/"
            output_rel_path = f"{slug}/index.html"
            legacy_paths = [f"pages/{slug}.html"]
            item = ContentItem(
                title=title,
                slug=slug,
                content_type=content_type,
                source_path=path,
                output_rel_path=output_rel_path,
                url=url,
                legacy_paths=legacy_paths,
                summary=summary,
                tags=tags,
                category=category,
                draft=draft,
                html_body=html_body,
                raw_body=body,
                word_count=word_count_for_body(body),
                show_in_nav=bool(metadata.get("show_in_nav", False)),
                nav_order=int(metadata.get("nav_order", 9999)),
            )

        items.append(item)

    if content_type == "post":
        items.sort(key=lambda item: item.date_value or date.min, reverse=True)

    return items


def sort_posts_for_display(posts: list[ContentItem]) -> list[ContentItem]:
    return sorted(posts, key=lambda item: (item.pinned, item.date_value or date.min), reverse=True)


def homepage_writing(posts: list[ContentItem], pins: list[str]) -> list[ContentItem]:
    """Show configured pins in order, then fill the four slots from the remaining essays."""
    essays = {post.slug: post for post in posts if post.category.lower() != "projects"}
    pinned = [essays.pop(slug) for slug in pins if slug in essays]
    return (pinned + sort_posts_for_display(list(essays.values())))[:4]


def article_layout(post: ContentItem) -> tuple[str, list[tuple[str, str]]]:
    """Adjust only the article view. Preserve Markdown, feed HTML and anchor IDs."""
    sections = []
    # The template owns h1. Older posts start with h1, h2 or h3.
    levels = re.findall(r'<h([1-6])\b', post.html_body)
    offset = 2 - int(min(levels)) if levels else 0

    def heading(match: re.Match) -> str:
        level, anchor, label = match.groups()
        depth = min(6, int(level) + offset)
        if depth <= 3:
            sections.append((anchor, html.unescape(re.sub(r"<[^>]+>", "", label))))
        return f'<h{depth} id="{anchor}">{label}</h{depth}>'

    body = re.sub(r'<h([1-6]) id="([^"]+)">(.*?)</h\1>', heading, post.html_body, flags=re.S)
    show_toc = (post.reading_time or 0) >= 4 and len(sections) >= 3
    return body, sections if show_toc else []


def related_posts(post: ContentItem, posts: list[ContentItem]) -> list[ContentItem]:
    """Prefer shared topics, then the same category. Newer posts win ties."""
    topics = set(post.tags)

    def rank(other: ContentItem) -> tuple[int, bool]:
        return len(topics.intersection(other.tags)), other.category == post.category

    others = [other for other in posts if other.slug != post.slug and any(rank(other))]
    return sorted(others, key=rank, reverse=True)[:2]


def build_navigation(pages: list[ContentItem], config: dict[str, Any]) -> list[dict[str, Any]]:
    nav_pages = [
        page for page in pages if getattr(page, "show_in_nav", False) and page.slug not in SECTION_PAGE_TARGETS
    ]
    nav_pages.sort(key=lambda page: (getattr(page, "nav_order", 9999), page.title.lower()))
    navigation = [
        {"title": "Home", "url": "/", "external": False},
        {"title": "About", "url": SECTION_PAGE_TARGETS["about"], "external": False},
        {"title": "Contact", "url": SECTION_PAGE_TARGETS["contact"], "external": False},
        {"title": "Blog", "url": "/blog/", "external": False},
    ]
    navigation.extend({"title": page.title, "url": page.url, "external": False} for page in nav_pages)
    resume_url = str(config.get("resume", {}).get("url", "")).strip()
    if resume_url:
        navigation.append({"title": "Resume", "url": resume_url, "external": True})
    navigation.extend(normalize_link_items(config.get("nav_links")))
    return navigation


def build_tag_map(posts: list[ContentItem]) -> dict[str, list[ContentItem]]:
    tag_map: dict[str, list[ContentItem]] = {}
    for post in posts:
        for tag in post.tags:
            tag_map.setdefault(tag, []).append(post)
    return dict(sorted(tag_map.items(), key=lambda item: item[0].lower()))


def ensure_dir(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def write_text(path: Path, value: str) -> None:
    ensure_dir(path)
    path.write_text(value, encoding="utf-8")


def copy_tree(source: Path, destination: Path) -> None:
    if not source.exists():
        return
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination)


def build_meta(site: dict[str, Any], title: str, description: str, url: str, image: str = "") -> dict[str, str]:
    canonical = f"{site['base_url'].rstrip('/')}{url}"
    return {
        "title": title,
        "description": description,
        "canonical_url": canonical,
        "og_title": title,
        "og_description": description,
        "og_url": canonical,
        "og_image": image,
    }


def build_organization(config: dict[str, Any]) -> dict[str, Any] | None:
    """Schema.org Organization for the author's company, or None if not configured."""
    person = config.get("person", {})
    name = str(person.get("company", "")).strip()
    if not name:
        return None
    org: dict[str, Any] = {"@type": "Organization", "name": name}
    url = str(person.get("company_url", "")).strip()
    if url:
        org["url"] = url
    same_as = [u for u in (person.get("company_linkedin"), person.get("company_crunchbase")) if str(u or "").strip()]
    if same_as:
        org["sameAs"] = same_as
    return org


def build_person(config: dict[str, Any]) -> dict[str, Any]:
    """Schema.org Person for the site author, enriched from the optional `person` config block."""
    site = config["site"]
    base = site["base_url"].rstrip("/")
    social = config.get("social", {})
    person_cfg = config.get("person", {})
    same_as = [
        url
        for url in (social.get("github"), social.get("linkedin"), person_cfg.get("twitter"))
        if str(url or "").strip()
    ]
    person: dict[str, Any] = {"@type": "Person", "name": site["author"], "url": f"{base}/"}
    if same_as:
        person["sameAs"] = same_as
    if person_cfg.get("job_title"):
        person["jobTitle"] = person_cfg["job_title"]
    if person_cfg.get("bio"):
        person["description"] = person_cfg["bio"]
    if person_cfg.get("knows_about"):
        person["knowsAbout"] = person_cfg["knows_about"]
    org = build_organization(config)
    if org:
        person["worksFor"] = org
    return person


def build_json_ld(config: dict[str, Any], kind: str, item: ContentItem | None = None, image: str = "") -> str:
    """Return a schema.org JSON-LD string. kind is 'post' or 'home'."""
    site = config["site"]
    base = site["base_url"].rstrip("/")
    person = build_person(config)

    if kind == "post" and item is not None:
        data: dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "BlogPosting",
            "headline": item.title,
            "description": item.summary,
            "mainEntityOfPage": f"{base}{item.url}",
            "author": person,
        }
        if item.date_value:
            data["datePublished"] = item.date_value.isoformat()
        if image:
            data["image"] = image
    else:  # home
        graph: list[dict[str, Any]] = [
            {"@type": "WebSite", "name": site["title"], "url": f"{base}/"},
            person,
        ]
        org = build_organization(config)
        if org:
            graph.append(org)
        faq = config.get("faq") or []
        if faq:
            graph.append(
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {
                            "@type": "Question",
                            "name": entry["q"],
                            "acceptedAnswer": {"@type": "Answer", "text": entry["a"]},
                        }
                        for entry in faq
                    ],
                }
            )
        data = {"@context": "https://schema.org", "@graph": graph}
    return json.dumps(data)


def render_template(environment: Environment, template_name: str, destination: Path, **context: Any) -> None:
    template = environment.get_template(template_name)
    write_text(destination, template.render(**context))


def generate_redirect(output_dir: Path, old_path: str, new_url: str, canonical_url: str) -> None:
    target = html.escape(new_url, quote=True)
    canonical = html.escape(canonical_url, quote=True)
    target_json = '"' + new_url.replace("\\", "\\\\").replace('"', '\\"') + '"'
    write_text(
        output_dir / old_path,
        REDIRECT_TEMPLATE.format(target=target, canonical=canonical, target_json=target_json),
    )


def generate_feed(site: dict[str, Any], posts: list[ContentItem], output_dir: Path) -> None:
    updated = datetime.combine(posts[0].date_value, datetime.min.time()) if posts else datetime.utcnow()
    items: list[str] = []
    for post in posts[:20]:
        absolute_url = f"{site['base_url'].rstrip('/')}{post.url}"
        published = email.utils.format_datetime(datetime.combine(post.date_value, datetime.min.time()))
        description = html.escape(post.summary)
        content_encoded = post.html_body.replace("]]>", "]]]]><![CDATA[>")
        items.append(
            "\n".join(
                [
                    "  <item>",
                    f"    <title>{html.escape(post.title)}</title>",
                    f"    <link>{html.escape(absolute_url)}</link>",
                    f"    <guid>{html.escape(absolute_url)}</guid>",
                    f"    <pubDate>{published}</pubDate>",
                    f"    <description>{description}</description>",
                    f"    <content:encoded><![CDATA[{content_encoded}]]></content:encoded>",
                    "  </item>",
                ]
            )
        )

    feed = "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">',
            "  <channel>",
            f"    <title>{html.escape(site['title'])}</title>",
            f"    <link>{html.escape(site['base_url'])}</link>",
            f"    <description>{html.escape(site['description'])}</description>",
            f"    <lastBuildDate>{email.utils.format_datetime(updated)}</lastBuildDate>",
            *items,
            "  </channel>",
            "</rss>",
        ]
    )
    write_text(output_dir / "feed.xml", feed)


def generate_sitemap(site: dict[str, Any], output_dir: Path, urls: list[tuple[str, str | None]]) -> None:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url, lastmod in urls:
        absolute = f"{site['base_url'].rstrip('/')}{url}"
        lines.append("  <url>")
        lines.append(f"    <loc>{html.escape(absolute)}</loc>")
        if lastmod:
            lines.append(f"    <lastmod>{lastmod}</lastmod>")
        lines.append("  </url>")
    lines.append("</urlset>")
    write_text(output_dir / "sitemap.xml", "\n".join(lines))


def generate_robots(site: dict[str, Any], output_dir: Path) -> None:
    sitemap_url = f"{site['base_url'].rstrip('/')}/sitemap.xml"
    write_text(output_dir / "robots.txt", f"User-agent: *\nAllow: /\n\nSitemap: {sitemap_url}\n")


def render_site(config: dict[str, Any], posts: list[ContentItem], pages: list[ContentItem], output_dir: Path) -> int:
    theme_root = ROOT / "themes" / config["theme"]
    templates_dir = theme_root / "templates"
    static_dir = theme_root / "static"

    if not templates_dir.exists():
        raise ValueError(f"Theme templates directory does not exist: {templates_dir}")

    environment = Environment(
        loader=FileSystemLoader(templates_dir),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )

    contact = config.get("contact", {})
    resume = config.get("resume", {})
    navigation = build_navigation(pages, config)
    pages_by_slug = {page.slug: page for page in pages}
    about_page = pages_by_slug.get("about")
    contact_page = pages_by_slug.get("contact")
    if about_page is None or contact_page is None:
        raise ValueError("Both content/pages/about.md and content/pages/contact.md are required.")
    section_pages = [page for page in pages if page.slug in SECTION_PAGE_TARGETS]
    rendered_pages = [page for page in pages if page.slug not in SECTION_PAGE_TARGETS]
    tags = build_tag_map(posts)
    categories = {}
    for post in posts:
        if post.category:
            categories[post.category] = categories.get(post.category, 0) + 1
    global_context = {
        "site": config["site"],
        "social": config["social"],
        "hero": config["hero"],
        "about": config["about"],
        "contact": contact,
        "resume": resume,
        "person": config.get("person", {}),
        "about_page": about_page,
        "contact_page": contact_page,
        "navigation": navigation,
        "posts": posts,
        "tags": tags,
        "current_year": datetime.now().year,
    }
    rendered_files = 0
    base_url = config["site"]["base_url"].rstrip("/")
    hero_image = str(config.get("hero", {}).get("image", "")).strip()
    default_image = f"{base_url}{hero_image}" if hero_image.startswith("/") else hero_image
    newest_date = posts[0].date_value.isoformat() if posts and posts[0].date_value else None
    urls_for_sitemap: list[tuple[str, str | None]] = [("/", newest_date), ("/blog/", newest_date)]

    for post in posts:
        meta = build_meta(config["site"], f"{post.title} | {config['site']['title']}", post.summary, post.url, default_image)
        article_body, sections = article_layout(post)
        render_template(
            environment,
            "blog_post.html",
            output_dir / post.output_rel_path,
            **global_context,
            post=post,
            article_body=article_body,
            sections=sections,
            related=related_posts(post, posts),
            page_title=meta["title"],
            page_description=meta["description"],
            canonical_url=meta["canonical_url"],
            og_title=meta["og_title"],
            og_description=meta["og_description"],
            og_url=meta["og_url"],
            og_image=meta["og_image"],
            og_type="article",
            published_time=post.date_value.isoformat() if post.date_value else None,
            json_ld=build_json_ld(config, "post", post, default_image),
            active_url=post.url,
            body_class="blog-post-page",
        )
        rendered_files += 1
        urls_for_sitemap.append((post.url, post.date_value.isoformat() if post.date_value else None))
        for legacy_path in post.legacy_paths:
            generate_redirect(output_dir, legacy_path, post.url, meta["canonical_url"])
            rendered_files += 1

    for page in rendered_pages:
        meta = build_meta(config["site"], f"{page.title} | {config['site']['title']}", page.summary, page.url, default_image)
        render_template(
            environment,
            "whoami.html" if page.slug == "whoami" else "page.html",  # egg #6: secret terminal page
            output_dir / page.output_rel_path,
            **global_context,
            page=page,
            page_title=meta["title"],
            page_description=meta["description"],
            canonical_url=meta["canonical_url"],
            og_title=meta["og_title"],
            og_description=meta["og_description"],
            og_url=meta["og_url"],
            og_image=meta["og_image"],
            active_url=page.url,
            body_class="page",
        )
        rendered_files += 1
        urls_for_sitemap.append((page.url, None))
        for legacy_path in page.legacy_paths:
            generate_redirect(output_dir, legacy_path, page.url, meta["canonical_url"])
            rendered_files += 1

    for page in section_pages:
        target_url = SECTION_PAGE_TARGETS[page.slug]
        canonical_url = f"{config['site']['base_url'].rstrip('/')}/"
        generate_redirect(output_dir, page.output_rel_path, target_url, canonical_url)
        rendered_files += 1
        for legacy_path in page.legacy_paths:
            generate_redirect(output_dir, legacy_path, target_url, canonical_url)
            rendered_files += 1

    blog_meta = build_meta(
        config["site"],
        f"Blog | {config['site']['title']}",
        "Essays on technology, systems, and ideas.",
        "/blog/",
        default_image,
    )
    blog_context = {**global_context, "categories": categories, "category_aliases": CATEGORY_ALIASES}
    render_template(
        environment,
        "blog_index.html",
        output_dir / "blog/index.html",
        **blog_context,
        page_title=blog_meta["title"],
        page_description=blog_meta["description"],
        canonical_url=blog_meta["canonical_url"],
        og_title=blog_meta["og_title"],
        og_description=blog_meta["og_description"],
        og_url=blog_meta["og_url"],
        og_image=blog_meta["og_image"],
        active_url="/blog/",
        body_class="blog-index-page",
    )
    rendered_files += 1

    person_cfg = config.get("person", {})
    home_title = str(person_cfg.get("headline") or config["site"]["title"])
    home_description = str(person_cfg.get("bio") or config["site"]["description"])
    home_meta = build_meta(config["site"], home_title, home_description, "/", default_image)
    projects = sort_posts_for_display([p for p in posts if p.category.lower() == "projects"])
    pinned_writing = config.get("pinned_writing") or []
    render_template(
        environment,
        "index.html",
        output_dir / "index.html",
        **global_context,
        writing=homepage_writing(posts, pinned_writing),
        pinned_writing=pinned_writing,
        projects=projects,
        page_title=home_meta["title"],
        page_description=home_meta["description"],
        canonical_url=home_meta["canonical_url"],
        og_title=home_meta["og_title"],
        og_description=home_meta["og_description"],
        og_url=home_meta["og_url"],
        og_image=home_meta["og_image"],
        json_ld=build_json_ld(config, "home", image=default_image),
        active_url="/",
        body_class="home-page",
    )
    rendered_files += 1

    not_found_meta = build_meta(config["site"], f"Page Not Found | {config['site']['title']}", "The page you requested could not be found.", "/404.html", default_image)
    render_template(
        environment,
        "404.html",
        output_dir / "404.html",
        **global_context,
        page_title=not_found_meta["title"],
        page_description=not_found_meta["description"],
        canonical_url=not_found_meta["canonical_url"],
        og_title=not_found_meta["og_title"],
        og_description=not_found_meta["og_description"],
        og_url=not_found_meta["og_url"],
        og_image=not_found_meta["og_image"],
        active_url="",
        body_class="not-found-page",
    )
    rendered_files += 1

    for old_path, target in {
        "category/blog.html": "/blog/",
        "archives.html": "/blog/",
        "tags.html": "/blog/",
        "authors.html": "/blog/",
        "contact.html": SECTION_PAGE_TARGETS["contact"],
    }.items():
        generate_redirect(output_dir, old_path, target, f"{config['site']['base_url'].rstrip('/')}{target}")
        rendered_files += 1

    generate_feed(config["site"], posts, output_dir)
    rendered_files += 1
    generate_sitemap(config["site"], output_dir, urls_for_sitemap)
    rendered_files += 1
    generate_robots(config["site"], output_dir)
    rendered_files += 1

    if CNAME_PATH.exists():
        shutil.copy2(CNAME_PATH, output_dir / "CNAME")
        rendered_files += 1

    copy_tree(static_dir, output_dir / "static")
    for favicon_name in (
        "favicon.svg",
        "favicon.ico",
        "favicon-32.png",
        "apple-touch-icon.png",
    ):
        favicon_path = static_dir / favicon_name
        if favicon_path.exists():
            shutil.copy2(favicon_path, output_dir / favicon_name)
            rendered_files += 1
    if (CONTENT_ROOT / "assets").exists():
        copy_tree(CONTENT_ROOT / "assets", output_dir / "assets")
    write_pygments_css(output_dir / "static/pygments.css")
    rendered_files += 1

    return rendered_files


def write_pygments_css(path: Path) -> None:
    dark = HtmlFormatter(style="monokai").get_style_defs(".codehilite")
    write_text(path, dark)


def serve_output(output_dir: Path, port: int) -> None:
    class ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    handler = http.server.SimpleHTTPRequestHandler
    os.chdir(output_dir)
    try:
        with ReusableTCPServer(("", port), handler) as httpd:
            print(f"Serving output at http://localhost:{port}")
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                print("\nStopping server.")
    except OSError as exc:
        if exc.errno in {48, 98, 10048}:  # EADDRINUSE on macOS/Linux/Windows
            raise SystemExit(
                f"Port {port} is already in use. Stop the other server with "
                f"`lsof -ti :{port} | xargs kill` or run with `--port`."
            ) from exc
        raise


def main() -> None:
    args = parse_args()
    config = load_config()
    output_dir = ROOT / config["build"]["output_dir"]

    if args.clean and output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    posts = load_content(BLOG_ROOT, "post", args.drafts)
    pages = load_content(PAGES_ROOT, "page", args.drafts)
    rendered_files = render_site(config, posts, pages, output_dir)

    page_label = "page" if len(pages) == 1 else "pages"
    post_label = "post" if len(posts) == 1 else "posts"
    print(
        f"Built {len(posts)} {post_label}, {len(pages)} {page_label}, "
        f"{rendered_files} files total -> {output_dir.relative_to(ROOT)}"
    )

    if args.serve:
        serve_output(output_dir, args.port)


if __name__ == "__main__":
    main()
