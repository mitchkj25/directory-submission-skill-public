"""Draft an intake YAML from a product site. Facts come from the pages only.

Unknown fields stay blank with a TODO comment. The file is marked draft: true
until a person reviews it. A live directory run refuses a draft intake.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "runners" / "openrouter"
if str(RUNNER) not in sys.path:
    sys.path.insert(0, str(RUNNER))

ONE_LINE_LIMIT = 100
SHORT_LIMIT = 160
LONG_LIMIT = 500
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_SKIP_EMAIL = re.compile(r"noreply|no-reply|example@|wixpress|sentry", re.I)
_IMAGE_URL = re.compile(r"\.(?:png|jpe?g|webp|svg|gif)(?:\?|$)", re.I)
_LOGO_HINT = re.compile(r"logo|wordmark|brandmark", re.I)
_SOCIAL_IMAGE = re.compile(r"generated[_-]?image|og[-_]?image|social|screenshot|hero|banner|card", re.I)


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.in_title = False
        self.skip = 0
        self.in_footer = False
        self.in_jsonld = False
        self.metas: list[tuple[str, str, str]] = []
        self.links: list[tuple[str, str]] = []
        self.hrefs: list[str] = []
        self.images: list[tuple[str, str]] = []
        self.paragraphs: list[str] = []
        self.text_parts: list[str] = []
        self.footer_parts: list[str] = []
        self.script_srcs: list[str] = []
        self.jsonld_chunks: list[str] = []
        self._buf: list[str] = []
        self._jsonld: list[str] = []
        self._capture = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {key: value or "" for key, value in attrs}
        if tag == "footer":
            self.in_footer = True
        if tag == "script":
            if attr.get("src"):
                self.script_srcs.append(attr["src"])
            if "ld+json" in attr.get("type", "").lower():
                self.in_jsonld = True
                self._jsonld = []
        if tag in {"script", "style", "noscript"}:
            self.skip += 1
        if tag == "title":
            self.in_title = True
        if tag == "meta":
            self.metas.append((attr.get("name", ""), attr.get("property", ""), attr.get("content", "")))
        if tag == "link":
            self.links.append((attr.get("rel", ""), attr.get("href", "")))
            if attr.get("href"):
                self.script_srcs.append(attr["href"])
        if tag == "a" and attr.get("href"):
            self.hrefs.append(attr["href"])
            if attr["href"].startswith("mailto:"):
                self.paragraphs.append(attr["href"])
        if tag == "img":
            src = attr.get("src") or attr.get("data-src") or ""
            self.images.append((src, attr.get("alt", "")))
        for key, value in attr.items():
            if not value or not _IMAGE_URL.search(value):
                continue
            label = " ".join(part for part in (key, attr.get("alt", ""), attr.get("class", ""), tag) if part)
            if key.endswith("src") or "logo" in key.lower() or "logo" in value.lower():
                self.images.append((value, label))
        if tag in {"p", "h1", "h2", "li"} and self.skip == 0:
            self._capture = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag == "footer":
            self.in_footer = False
        if tag == "script" and self.in_jsonld:
            chunk = "".join(self._jsonld).strip()
            if chunk:
                self.jsonld_chunks.append(chunk)
            self.in_jsonld = False
            self._jsonld = []
        if tag in {"script", "style", "noscript"} and self.skip:
            self.skip -= 1
        if tag in {"p", "h1", "h2", "li"} and self._capture:
            text = " ".join("".join(self._buf).split())
            if text:
                self.paragraphs.append(text)
            self._capture = False
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self.in_jsonld:
            self._jsonld.append(data)
        if self.in_title and self.skip == 0:
            self.title_parts.append(data)
        if self.skip:
            return
        cleaned = " ".join(data.split())
        if cleaned:
            self.text_parts.append(cleaned)
            if self.in_footer:
                self.footer_parts.append(cleaned)
        if self._capture:
            self._buf.append(data)


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    window = cleaned[:limit]
    sentence_end = max(window.rfind(". "), window.rfind("? "), window.rfind("! "))
    if sentence_end >= 8:
        return window[: sentence_end + 1]
    cut = window.rsplit(" ", 1)[0]
    return cut or cleaned[:limit]


def _product_name(home_page: _PageParser, title: str, og_title: str, corpus: str) -> str:
    """Prefer a brand name the page itself publishes over a marketing headline."""
    for candidate in (
        _meta(home_page, prop="og:site_name"),
        _meta(home_page, name="application-name"),
        _meta(home_page, name="apple-mobile-web-app-title"),
    ):
        cleaned = " ".join((candidate or "").split())
        if cleaned and (_grounded(cleaned, corpus) or cleaned == candidate.strip()):
            return cleaned
    headline = " ".join((og_title or "").split())
    short_title = title.split("|")[0].split("–")[0].split("—")[0].strip()
    if headline and ("?" in headline or len(headline) > 40):
        if short_title and short_title != headline and len(short_title) < len(headline):
            return short_title
    return headline or short_title


def _same_host(url: str, home: str) -> bool:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    origin = urlparse(home).netloc.lower().removeprefix("www.")
    return bool(host) and host == origin


def _meta(page: _PageParser, name: str = "", prop: str = "") -> str:
    for meta_name, meta_prop, content in page.metas:
        if name and meta_name.lower() == name:
            return content.strip()
        if prop and meta_prop.lower() == prop:
            return content.strip()
    return ""


def _abs(base: str, href: str) -> str:
    if not href or href.startswith(("data:", "javascript:", "mailto:")):
        return ""
    return urljoin(base, href)


def parse_html(html: str) -> _PageParser:
    parser = _PageParser()
    parser.feed(html or "")
    parser.close()
    return parser


def _visible_text(pages: dict[str, str]) -> str:
    chunks: list[str] = []
    for html in pages.values():
        parsed = parse_html(html)
        chunks.append(" ".join(parsed.title_parts))
        chunks.extend(content for _name, _prop, content in parsed.metas)
        chunks.extend(parsed.paragraphs)
    return " ".join(chunks)


def _grounded(value: str, corpus: str) -> bool:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        return False
    return cleaned.lower() in " ".join(corpus.split()).lower()


def discover_urls(home: str, html: str) -> list[str]:
    """Homepage plus about, pricing, and one legal or company page, same host only."""
    parsed = parse_html(html)
    about = ""
    pricing = ""
    legal = ""
    for href in parsed.hrefs:
        absolute = _abs(home, href)
        if not absolute or not _same_host(absolute, home):
            continue
        path = urlparse(absolute).path.lower()
        if not about and any(token in path for token in ("/about", "/company")):
            about = absolute
        if not pricing and any(token in path for token in ("/pricing", "/plans", "/price")):
            pricing = absolute
        if not legal and any(token in path for token in ("/legal", "/imprint", "/impressum", "/terms")):
            legal = absolute
    origin = f"{urlparse(home).scheme}://{urlparse(home).netloc}"
    if not about:
        about = origin + "/about"
    if not pricing:
        pricing = origin + "/pricing"
    urls = [home]
    for extra in (about, pricing, legal):
        if extra and extra not in urls:
            urls.append(extra)
    return urls[:4]


def _emails(parsed: _PageParser) -> str:
    found: list[str] = []
    for href in parsed.hrefs:
        if href.startswith("mailto:"):
            found.append(href.split(":", 1)[1].split("?")[0])
    blob = " ".join(parsed.paragraphs)
    found.extend(_EMAIL.findall(blob))
    for email in found:
        if email and not _SKIP_EMAIL.search(email):
            return email.strip()
    return ""


_SOCIAL_HOSTS = {
    "x": ("x.com", "twitter.com"),
    "linkedin": ("linkedin.com",),
    "github": ("github.com",),
    "youtube": ("youtube.com", "youtu.be"),
    "producthunt": ("producthunt.com",),
}


def _host_is(url: str, hosts: tuple[str, ...]) -> bool:
    host = urlparse(url).netloc.lower().split(":")[0].removeprefix("www.")
    return any(host == item or host.endswith("." + item) for item in hosts)


def _social(pages: list[_PageParser], home: str) -> dict[str, str]:
    """Profile links the site itself links to. Match the host, not a substring."""
    social = {key: "" for key in _SOCIAL_HOSTS}
    for parsed in pages:
        for href in parsed.hrefs:
            absolute = _abs(home, href)
            if not absolute or not urlparse(absolute).path.strip("/"):
                continue
            for key, hosts in _SOCIAL_HOSTS.items():
                if not social[key] and _host_is(absolute, hosts):
                    social[key] = absolute
    return social


def _image_candidates(parsed: _PageParser, home: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for src, alt in parsed.images:
        absolute = _abs(home, src)
        if absolute and absolute not in seen:
            seen.add(absolute)
            found.append((absolute, alt))
    return found


def _looks_like_logo(url: str, label: str = "") -> bool:
    return bool(_LOGO_HINT.search(f"{url} {label}"))


def _looks_like_social_image(url: str, label: str = "") -> bool:
    return bool(_SOCIAL_IMAGE.search(f"{url} {label}"))


def _logo(parsed: _PageParser, home: str) -> str:
    """Prefer a logo the page names as a logo. A social card is not a logo."""
    for url, label in _image_candidates(parsed, home):
        if _looks_like_logo(url, label):
            return url
    for rel, href in parsed.links:
        absolute = _abs(home, href)
        rel_name = rel.lower()
        if absolute and ("apple-touch-icon" in rel_name or rel_name == "icon") and _looks_like_logo(absolute):
            return absolute
    image = _abs(home, _meta(parsed, prop="og:image"))
    if image and _looks_like_logo(image):
        return image
    if image and not _looks_like_social_image(image):
        return image
    for rel, href in parsed.links:
        absolute = _abs(home, href)
        rel_name = rel.lower()
        if absolute and ("apple-touch-icon" in rel_name or rel_name == "icon") and not _looks_like_social_image(absolute):
            return absolute
    return ""


def _screenshots(parsed: _PageParser, home: str, logo: str) -> list[str]:
    shots: list[str] = []
    social = _abs(home, _meta(parsed, prop="og:image"))
    if social and social != logo and social not in shots:
        shots.append(social)
    for url, label in _image_candidates(parsed, home):
        if not url or url == logo or url in shots:
            continue
        blob = f"{url} {label}".lower()
        if any(token in blob for token in ("screenshot", "screen-shot", "product-shot", "hero", "laptop", "phone")):
            shots.append(url)
    return shots[:3]


def _pricing_sentence(parsed: _PageParser | None) -> str:
    if parsed is None:
        return ""
    for paragraph in parsed.paragraphs:
        if "$" in paragraph or re.search(r"\bfree\b", paragraph, re.I):
            return _clip(paragraph, 240)
    return ""


ROUTINE_FIELDS = ("vendor_name", "company_name", "year_founded", "launch_date", "tech_stack")
_FOUNDED = re.compile(
    r"\b(?:founded|established|started)\s+(?:in\s+)?((?:19|20)\d{2})\b",
    re.I,
)
_LAUNCHED = re.compile(
    r"\b(?:launched|released|release date|launch date)\s*(?:on|:)?\s+"
    r"((?:19|20)\d{2}-\d{2}-\d{2}|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2},?\s+(?:19|20)\d{2}|"
    r"(?:19|20)\d{2})\b",
    re.I,
)
_COPYRIGHT_TAIL = re.compile(
    r"\s*[.,|·-]?\s*(?:all\s+rights\s+reserved|alle\s+rechte\s+vorbehalten|tous\s+droits\s+réservés"
    r"|made\s+with|built\s+with|powered\s+by|privacy|terms|cookies?)\b.*$",
    re.I,
)


def _clean_copyright_name(raw: str) -> str:
    """Keep the holder name. Drop "All rights reserved" and footer links after it."""
    name = " ".join((raw or "").split())
    name = _COPYRIGHT_TAIL.sub("", name)
    return name.strip(" .,|-·")


_COPYRIGHT_NAME = re.compile(
    r"(?:©|&copy;|copyright)\s*(?:(?:19|20)\d{2}\s*[-–]\s*)?(?:19|20)\d{2}\s+([A-Z][A-Za-z0-9&.,'’ -]{1,60})",
    re.I,
)
_TECH_ASSETS = (
    ("/_next/", "Next.js"),
    ("next/dist", "Next.js"),
    ("react", "React"),
    ("vue", "Vue"),
    ("nuxt", "Nuxt"),
    ("svelte", "Svelte"),
    ("angular", "Angular"),
    ("tailwind", "Tailwind CSS"),
    ("vite", "Vite"),
    ("wp-content", "WordPress"),
    ("shopify", "Shopify"),
    ("webflow", "Webflow"),
    ("framer", "Framer"),
)


def _page_label(url: str, home: str) -> str:
    if url.rstrip("/") == home.rstrip("/"):
        return "homepage"
    path = urlparse(url).path.lower()
    if any(token in path for token in ("/about", "/company")):
        return "about page"
    if any(token in path for token in ("/pricing", "/plans", "/price")):
        return "pricing page"
    if any(token in path for token in ("/legal", "/imprint", "/impressum", "/terms")):
        return "legal page"
    return path or "page"


def _jsonld_org_name(chunks: list[str]) -> str:
    for chunk in chunks:
        try:
            loaded = json.loads(chunk)
        except json.JSONDecodeError:
            continue
        nodes = loaded if isinstance(loaded, list) else [loaded]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            graph = node.get("@graph")
            candidates = graph if isinstance(graph, list) else [node]
            for item in candidates:
                if not isinstance(item, dict):
                    continue
                kind = item.get("@type")
                kinds = kind if isinstance(kind, list) else [kind]
                if not any(str(value).lower() == "organization" for value in kinds):
                    continue
                name = " ".join(str(item.get("name") or "").split())
                if name:
                    return name
    return ""


def _tech_from_source(parsed: _PageParser, html: str) -> list[str]:
    """Name a technology only when the page source itself shows it."""
    found: list[str] = []
    generator = _meta(parsed, name="generator")
    if generator:
        found.append(" ".join(generator.split()))
    assets = " ".join(parsed.script_srcs).lower()
    source = html.lower()
    path_only = {"/_next/", "next/dist", "wp-content"}
    for needle, label in _TECH_ASSETS:
        if label in found:
            continue
        haystack = source if needle in path_only else assets
        if needle not in haystack:
            continue
        if needle == "react" and not re.search(r"(?:/|\\)react(?:[./-]|$)|react(?:\.production|\.development|dom)", assets):
            continue
        if needle == "vue" and not re.search(r"(?:/|\\)vue(?:[./-]|$)|vue(?:\.runtime|\.global)", assets):
            continue
        if needle == "vite" and not re.search(r"(?:/|\\)vite(?:[./-]|$)|@vite", assets):
            continue
        found.append(label)
    return found[:8]


def _routine_fields(home: str, pages: dict[str, str]) -> dict:
    """Copy routine directory answers that the public pages actually state."""
    vendor = ""
    company = ""
    year = ""
    launch = ""
    tech: list[str] = []
    sources: dict[str, str] = {}
    for url, html in pages.items():
        parsed = parse_html(html)
        label = _page_label(url, home)
        visible = " ".join(parsed.text_parts)
        footer = " ".join(parsed.footer_parts)
        org = _jsonld_org_name(parsed.jsonld_chunks)
        site_name = _meta(parsed, prop="og:site_name") or _meta(parsed, name="application-name")
        copyright_match = _COPYRIGHT_NAME.search(footer or visible)
        copyright_name = _clean_copyright_name(copyright_match.group(1)) if copyright_match else ""
        if not vendor:
            if org:
                vendor = org
                sources["vendor_name"] = f"{label} page source, schema.org Organization name"
            elif site_name:
                vendor = site_name
                sources["vendor_name"] = f"{label} og:site_name"
            elif copyright_name:
                vendor = copyright_name
                sources["vendor_name"] = f"{label} footer copyright"
        if not company:
            if org:
                company = org
                sources["company_name"] = f"{label} page source, schema.org Organization name"
            elif copyright_name:
                company = copyright_name
                sources["company_name"] = f"{label} footer copyright"
            elif site_name:
                company = site_name
                sources["company_name"] = f"{label} og:site_name"
        if not year:
            founded = _FOUNDED.search(visible) or _FOUNDED.search(footer)
            if founded:
                year = founded.group(1)
                where = "footer" if footer and _FOUNDED.search(footer) else "page text"
                sources["year_founded"] = f"{label} {where}: {founded.group(0)}"
        if not launch:
            released = _LAUNCHED.search(visible) or _LAUNCHED.search(footer)
            if released:
                launch = " ".join(released.group(1).split())
                where = "footer" if footer and _LAUNCHED.search(footer) else "page text"
                sources["launch_date"] = f"{label} {where}: {released.group(0)}"
        for item in _tech_from_source(parsed, html):
            if item not in tech:
                tech.append(item)
                sources.setdefault("tech_stack", f"{label} page source")
    if tech and "tech_stack" not in sources:
        sources["tech_stack"] = "page source"
    return {
        "vendor_name": vendor,
        "company_name": company or vendor,
        "year_founded": year,
        "launch_date": launch,
        "tech_stack": tech,
        "field_sources": sources,
    }


def extract_intake(home: str, pages: dict[str, str]) -> dict:
    """Pull only strings that appear on the fetched pages."""
    home_html = pages.get(home, "")
    home_page = parse_html(home_html)
    ordered = [parse_html(html) for html in pages.values()]
    title = " ".join(home_page.title_parts).strip()
    og_title = _meta(home_page, prop="og:title")
    description = _meta(home_page, name="description") or _meta(home_page, prop="og:description")
    corpus = _visible_text(pages)
    name = _product_name(home_page, title, og_title, corpus)
    paragraphs = [part for part in home_page.paragraphs if not part.startswith("mailto:") and len(part) > 40]
    for parsed in ordered:
        paragraphs.extend(part for part in parsed.paragraphs if not part.startswith("mailto:") and len(part) > 40)
    long_text = max(paragraphs, key=len) if paragraphs else ""
    keywords = _meta(home_page, name="keywords")
    tag_corpus = " ".join([description, title, og_title, *paragraphs])
    tags = []
    for tag in re.split(r"[,|]", keywords):
        cleaned = tag.strip()
        if cleaned and _grounded(cleaned, tag_corpus):
            tags.append(cleaned)
    pricing_html = ""
    for url, html in pages.items():
        if url != home and any(token in urlparse(url).path.lower() for token in ("pricing", "plans", "price")):
            pricing_html = html
            break
    logo = _logo(home_page, home)
    routine = _routine_fields(home, pages)
    if routine["company_name"] and not routine["vendor_name"]:
        routine["vendor_name"] = routine["company_name"]
        routine["field_sources"]["vendor_name"] = routine["field_sources"].get("company_name", "")
    if routine["vendor_name"] and not routine["company_name"]:
        routine["company_name"] = routine["vendor_name"]
        routine["field_sources"]["company_name"] = routine["field_sources"].get("vendor_name", "")
    return {
        "draft": True,
        "product_name": name if name and (_grounded(name, corpus) or name in {og_title, title}) else "",
        "website": home,
        "one_line": _clip(description, ONE_LINE_LIMIT) if _grounded(description, corpus) else "",
        "description_short": _clip(description or long_text, SHORT_LIMIT) if _grounded(description or long_text, corpus) else "",
        "description_long": _clip(long_text, LONG_LIMIT) if _grounded(long_text, corpus) else "",
        "category": "",
        "tags": tags[:8],
        "pricing_summary": _pricing_sentence(parse_html(pricing_html) if pricing_html else None),
        "logo_url": logo,
        "screenshot_urls": _screenshots(home_page, home, logo),
        "maker_name": "",
        "maker_role": "",
        "vendor_name": routine["vendor_name"],
        "company_name": routine["company_name"],
        "year_founded": routine["year_founded"],
        "launch_date": routine["launch_date"],
        "tech_stack": routine["tech_stack"],
        "field_sources": routine["field_sources"],
        "contact_email": _emails(home_page),
        "business_phone": "",
        "business_address": {"street": "", "city": "", "zip": ""},
        "social": _social(ordered, home),
        "allowed_categories_for_listing": [],
        "exclude_niches": [],
        "do_not_say": [],
        "paid_mode": False,
    }


def apply_model_suggestions(intake: dict, suggestion: dict, corpus: str) -> dict:
    """Keep a model field only when that exact text is already on the site."""
    text_keys = (
        "product_name",
        "one_line",
        "description_short",
        "description_long",
        "pricing_summary",
        "contact_email",
        "category",
    )
    merged = dict(intake)
    for key in text_keys:
        value = suggestion.get(key)
        if not isinstance(value, str):
            continue
        clipped = value.strip()
        if key == "one_line":
            clipped = _clip(clipped, ONE_LINE_LIMIT)
        elif key == "description_short":
            clipped = _clip(clipped, SHORT_LIMIT)
        elif key == "description_long":
            clipped = _clip(clipped, LONG_LIMIT)
        elif key == "pricing_summary":
            clipped = _clip(clipped, 240)
        if _grounded(clipped, corpus):
            merged[key] = clipped
    tags = suggestion.get("tags")
    if isinstance(tags, list):
        kept = []
        for tag in tags:
            if isinstance(tag, str) and _grounded(tag.strip(), corpus):
                kept.append(tag.strip())
        if kept:
            merged["tags"] = kept[:8]
    merged["draft"] = True
    return merged


def fetch_pages(home: str, getter) -> dict[str, str]:
    """getter(url) -> HTML. Missing extra pages are skipped."""
    home_html = getter(home)
    pages = {home: home_html}
    for url in discover_urls(home, home_html):
        if url in pages:
            continue
        try:
            pages[url] = getter(url)
        except Exception:
            continue
    return pages


def draft_intake(home: str, getter, model=None) -> dict:
    pages = fetch_pages(home, getter)
    intake = extract_intake(home, pages)
    if model is not None:
        intake = apply_model_suggestions(intake, model(_visible_text(pages)) or {}, _visible_text(pages))
    intake["draft"] = True
    intake["website"] = home
    return intake


def _quote(value: str) -> str:
    if value == "":
        return ""
    if re.search(r"[:#\n\"']", value) or value.lower() in {"true", "false", "null", "yes", "no"}:
        return json.dumps(value)
    return value


def _line(name: str, value: str, todo: str) -> str:
    if not value:
        return f"{name}: # TODO {todo}"
    return f"{name}: {_quote(value)}"


def render_yaml(intake: dict) -> str:
    tags = intake.get("tags") or []
    shots = intake.get("screenshot_urls") or []
    social = intake.get("social") or {}
    address = intake.get("business_address") or {}
    lines = [
        "# DRAFT. Review every line, then set draft to false before a live run.",
        "# Blank fields were not on the site. Do not fill them with a guess.",
        "draft: true",
        _line("product_name", intake.get("product_name") or "", "product name from the site"),
        _line("website", intake.get("website") or "", "canonical site URL"),
        _line("one_line", intake.get("one_line") or "", "one sentence, max 100 characters"),
        _line("description_short", intake.get("description_short") or "", "max 160 characters"),
        _line("description_long", intake.get("description_long") or "", "max 500 characters, from the site"),
        _line("category", intake.get("category") or "", "category only if the site states one"),
    ]
    if tags:
        lines.append("tags:")
        lines.extend(f"  - {_quote(tag)}" for tag in tags)
    else:
        lines.append("tags: [] # TODO tags the site itself uses")
    lines.append(_line("pricing_summary", intake.get("pricing_summary") or "", "price sentence from the pricing page"))
    lines.append(_line("logo_url", intake.get("logo_url") or "", "logo URL"))
    if shots:
        lines.append("screenshot_urls:")
        lines.extend(f"  - {_quote(url)}" for url in shots)
    else:
        lines.append("screenshot_urls: [] # TODO screenshot URLs if the site shows them")
    lines.append(_line("maker_name", intake.get("maker_name") or "", "maker name"))
    lines.append(_line("maker_role", intake.get("maker_role") or "", "maker role"))
    lines.append(_line("vendor_name", intake.get("vendor_name") or "", "vendor name the site publishes"))
    lines.append(_line("company_name", intake.get("company_name") or "", "company name the site publishes"))
    lines.append(_line("year_founded", str(intake.get("year_founded") or ""), "year founded, only if the site states it"))
    lines.append(_line("launch_date", str(intake.get("launch_date") or ""), "launch or release date, only if the site states it"))
    stack = intake.get("tech_stack") or []
    if stack:
        lines.append("tech_stack:")
        lines.extend(f"  - {_quote(str(item))}" for item in stack)
    else:
        lines.append("tech_stack: [] # TODO built-with tools only if the page source shows them")
    sources = intake.get("field_sources") or {}
    if sources:
        lines.append("field_sources:")
        for key in ROUTINE_FIELDS:
            if sources.get(key):
                lines.append(f"  {key}: {_quote(str(sources[key]))}")
    else:
        lines.append("field_sources: {} # TODO where each routine value was found")
    lines.append(_line("contact_email", intake.get("contact_email") or "", "public contact email, or your dedicated inbox"))
    lines.append(_line("business_phone", intake.get("business_phone") or "", "optional business phone"))
    lines.append("business_address:")
    lines.append(_line("  street", address.get("street") or "", "street"))
    lines.append(_line("  city", address.get("city") or "", "city"))
    lines.append(_line("  zip", address.get("zip") or "", "ZIP"))
    lines.append("social:")
    lines.append(_line("  x", social.get("x") or "", "X or Twitter URL"))
    lines.append(_line("  linkedin", social.get("linkedin") or "", "LinkedIn URL"))
    lines.append(_line("  github", social.get("github") or "", "GitHub URL"))
    lines.append(_line("  youtube", social.get("youtube") or "", "YouTube URL or demo video"))
    lines.append(_line("  producthunt", social.get("producthunt") or "", "Product Hunt URL"))
    lines.append("# Extra fields many directories ask for. Fill from the site or the founder. Never guess.")
    lines.append("pricing_model: # free | freemium | paid | open-source, only if the pricing page shows it")
    lines.append("features: [] # TODO short feature list from the site")
    lines.append("use_cases: [] # TODO use cases the site names")
    lines.append("target_audience: [] # TODO who the site says it is for")
    lines.append("alternatives: [] # TODO products the founder says it replaces")
    lines.append("video_url: # TODO demo video, if one exists")
    lines.append("maker_note: # TODO a first-person note from the founder, written by the founder")
    lines.append("allowed_categories_for_listing: [] # TODO niches this product may join")
    lines.append("exclude_niches: []")
    lines.append("do_not_say: [] # TODO claims you cannot support")
    lines.append("baseline_score: # TODO free AI-visibility scan score from step 0. A zero is a real baseline.")
    lines.append("paid_mode: false")
    lines.append("")
    return "\n".join(lines)


def _model_from_env(corpus_builder):
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        return None
    from client import parse_model_json, post_chat

    model = os.environ.get("OPENROUTER_MODEL", "qwen/qwen3.7-flash")

    def suggest(_corpus: str) -> dict:
        content = post_chat(
            key,
            model,
            [
                {
                    "role": "system",
                    "content": (
                        "Copy facts from the site text into JSON. "
                        "Do not add a fact that is not in the text. "
                        "Keys: product_name, one_line, description_short, description_long, "
                        "tags, pricing_summary, contact_email, category. "
                        "one_line max 100 characters, description_short max 160, description_long max 500."
                    ),
                },
                {"role": "user", "content": _corpus[:12000]},
            ],
        )
        try:
            loaded = parse_model_json(content)
        except (json.JSONDecodeError, TypeError, ValueError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    return suggest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draft an intake YAML from a product website.")
    parser.add_argument("url")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    home = args.url.strip()
    if not home.startswith(("http://", "https://")):
        raise SystemExit("Pass a full http or https URL.")

    def getter(url: str) -> str:
        import urllib.request

        request = urllib.request.Request(url, headers={"User-Agent": "directory-submission-skill/1.0"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read().decode("utf-8", errors="replace")

    intake = draft_intake(home, getter, model=_model_from_env(None))
    path = Path(args.out)
    path.write_text(render_yaml(intake), encoding="utf-8")
    print(f"Wrote {path}")
    print("This is a draft. Review every line and set draft: false before a live run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
