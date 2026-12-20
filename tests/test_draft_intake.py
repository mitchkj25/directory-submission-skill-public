import json
from pathlib import Path

import pytest
from draft_from_site import apply_model_suggestions, draft_intake, render_yaml
from fit_image import fit_image
from runner import main

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "site"
HOME = "https://northwind.example/"


def _getter(url: str) -> str:
    name = "home.html"
    if url.rstrip("/").endswith("/about"):
        name = "about.html"
    elif url.rstrip("/").endswith("/pricing"):
        name = "pricing.html"
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_draft_uses_only_facts_from_the_fixture_pages():
    intake = draft_intake(HOME, _getter)
    assert intake["draft"] is True
    assert intake["product_name"] == "Northwind Notes"
    assert intake["website"] == HOME
    assert intake["one_line"].startswith("Shared notes for a small team")
    assert len(intake["one_line"]) <= 100
    assert len(intake["description_short"]) <= 160
    assert len(intake["description_long"]) <= 500
    assert "history" in intake["description_long"]
    assert intake["tags"] == ["notes", "team"]
    assert "invented-tag" not in intake["tags"]
    assert "$8 a month" in intake["pricing_summary"]
    assert intake["logo_url"] == "https://northwind.example/logo.png"
    assert intake["screenshot_urls"] == ["https://northwind.example/screen-home.png"]
    assert intake["social"]["x"] == "https://x.com/northwindnotes"
    assert "linkedin.com/company/northwind-notes" in intake["social"]["linkedin"]
    assert intake["contact_email"] == "hello@northwind.example"
    assert intake["maker_name"] == ""
    assert intake["category"] == ""
    assert intake["year_founded"] == ""
    assert intake["launch_date"] == ""
    assert intake["tech_stack"] == []
    text = render_yaml(intake)
    assert "draft: true" in text
    assert "# TODO maker name" in text
    assert "year_founded: # TODO" in text
    assert "tech_stack: []" in text
    assert "Invented" not in text


def test_draft_prefers_site_name_and_clips_one_line_on_a_sentence():
    html = """<!DOCTYPE html>
<html>
<head>
  <title>Why Example Mention My Product? SEO on Autopilot</title>
  <meta name="description" content="See what Googlebot, Bingbot and 4 AI crawlers get from your site and what AI says about you. Then fix it with a 30-day plan, pull requests and Ask Why.">
  <meta property="og:title" content="Why Example Mention My Product?">
  <meta property="og:site_name" content="Why Example">
</head>
<body>
  <p>Why Example finds what stops assistants from naming a product, then writes the fixes.</p>
</body>
</html>
"""

    def getter(url: str) -> str:
        if url.rstrip("/") == "https://why.example":
            return html
        raise FileNotFoundError(url)

    intake = draft_intake("https://why.example", getter)
    assert intake["product_name"] == "Why Example"
    assert intake["one_line"] == "See what Googlebot, Bingbot and 4 AI crawlers get from your site and what AI says about you."
    assert not intake["one_line"].endswith("Then")
    assert len(intake["one_line"]) <= 100


def test_draft_keeps_a_short_complete_sentence_and_prefers_a_named_logo():
    html = """<!DOCTYPE html>
<html>
<head>
  <title>Example Tickets</title>
  <meta name="description" content="Same seats. Lower price. Example compares every major site so you always pay the cheapest price for the exact same seats.">
  <meta property="og:image" content="https://cdn.example/generated_image.png">
  <link rel="icon" href="https://cdn.example/generated_image.png">
</head>
<body>
  <div data-logo-src="https://cdn.example/brand-logo-transparent.png"></div>
  <img src="https://cdn.example/hero-desktop.png" alt="Product on a laptop">
</body>
</html>
"""

    def getter(url: str) -> str:
        if url.rstrip("/") == "https://tickets.example":
            return html
        raise FileNotFoundError(url)

    intake = draft_intake("https://tickets.example", getter)
    assert intake["one_line"] == "Same seats. Lower price."
    assert "cheapest" not in intake["one_line"]
    assert intake["logo_url"] == "https://cdn.example/brand-logo-transparent.png"
    assert "generated_image.png" not in intake["logo_url"]
    assert "https://cdn.example/generated_image.png" in intake["screenshot_urls"]


def test_draft_copies_routine_fields_and_records_their_sources():
    html = """<!DOCTYPE html>
<html>
<head>
  <title>Northwind Notes</title>
  <meta property="og:site_name" content="Northwind Notes">
  <meta name="generator" content="Next.js">
  <script type="application/ld+json">
    {"@type": "Organization", "name": "Northwind Notes"}
  </script>
  <script src="/_next/static/chunks/main.js"></script>
  <script src="/static/react.production.min.js"></script>
</head>
<body>
  <p>Northwind Notes stores team notes in workspaces.</p>
  <footer>
    <p>Founded in 2024. Launched on 2024-03-01.</p>
    <p>© 2024 Northwind Notes</p>
  </footer>
</body>
</html>
"""

    def getter(url: str) -> str:
        if url.rstrip("/") == "https://northwind.example":
            return html
        raise FileNotFoundError(url)

    intake = draft_intake("https://northwind.example", getter)
    assert intake["vendor_name"] == "Northwind Notes"
    assert intake["company_name"] == "Northwind Notes"
    assert intake["year_founded"] == "2024"
    assert intake["launch_date"] == "2024-03-01"
    assert "Next.js" in intake["tech_stack"]
    assert "React" in intake["tech_stack"]
    assert "Founded in 2024" in intake["field_sources"]["year_founded"]
    assert "footer" in intake["field_sources"]["year_founded"]
    assert "2024-03-01" in intake["field_sources"]["launch_date"]
    assert "page source" in intake["field_sources"]["tech_stack"]
    text = render_yaml(intake)
    assert "year_founded: 2024" in text or 'year_founded: "2024"' in text
    assert "field_sources:" in text
    assert "Invented" not in text


def test_draft_does_not_treat_a_copyright_year_as_the_founding_year():
    html = """<!DOCTYPE html>
<html>
<head><title>Northwind Notes</title></head>
<body>
  <p>Northwind Notes stores team notes in workspaces.</p>
  <footer><p>© 2026 Northwind Notes</p></footer>
</body>
</html>
"""

    def getter(url: str) -> str:
        if url.rstrip("/") == "https://northwind.example":
            return html
        raise FileNotFoundError(url)

    intake = draft_intake("https://northwind.example", getter)
    assert intake["year_founded"] == ""
    assert intake["launch_date"] == ""
    assert intake["company_name"] == "Northwind Notes"
    assert "copyright" in intake["field_sources"]["company_name"]


def test_fit_image_shrinks_a_logo_to_the_directory_limit(tmp_path: Path):
    from PIL import Image

    source = tmp_path / "logo.png"
    Image.new("RGB", (895, 216), "white").save(source)
    destination = tmp_path / "logo-fit.png"
    width, height = fit_image(source, destination, 512, 512)
    assert width <= 512
    assert height <= 512
    assert width == 512
    assert destination.is_file()
    with Image.open(destination) as fitted:
        assert fitted.size == (width, height)


def test_skill_handles_routine_fields_resize_and_closest_category():
    skill = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
    guidelines = (Path(__file__).resolve().parents[1] / "playbook" / "copy-guidelines.md").read_text(encoding="utf-8")
    for text in (skill, guidelines):
        assert "year_founded" in text or "Year founded" in text
        assert "tech_stack" in text or "tech stack" in text or "built-with" in text
        assert "fit_image.py" in text
        assert "closest suitable option" in text
        assert "routine_fields_confirmed" in text or "ask the user once" in text
    assert "Never invent a fact" in skill
    assert "Do not invent a founding year" in guidelines
    assert "incomplete" in skill
    assert "intake cannot fill a required fact" not in skill


def test_a_model_fact_that_is_not_on_the_page_is_dropped():
    intake = draft_intake(HOME, _getter)

    def model(_corpus: str) -> dict:
        return {
            "product_name": "Invented App",
            "one_line": "Shared notes for a small team, with a page history.",
            "tags": ["notes", "not-on-the-page"],
        }

    merged = apply_model_suggestions(intake, model(""), "Shared notes for a small team, with a page history. notes team")
    assert merged["product_name"] == "Northwind Notes"
    assert merged["one_line"].startswith("Shared notes")
    assert merged["tags"] == ["notes"]
    assert merged["draft"] is True


def test_live_run_refuses_a_draft_intake(tmp_path: Path):
    intake = tmp_path / "intake.yml"
    intake.write_text(
        "draft: true\nproduct_name: Northwind Notes\nwebsite: https://northwind.example\n",
        encoding="utf-8",
    )
    out = tmp_path / "runs" / "northwind"
    with pytest.raises(SystemExit) as caught:
        main(["--intake", str(intake), "--batch", "1", "--out", str(out), "--live"])
    assert "draft" in str(caught.value).lower()
    assert not (out / "log.csv").exists()


def test_dry_run_still_lists_a_draft_intake(tmp_path: Path, capsys):
    intake = tmp_path / "intake.yml"
    intake.write_text("draft: true\nproduct_name: Northwind Notes\nwebsite: https://northwind.example\n", encoding="utf-8")
    out = tmp_path / "runs" / "northwind"
    code = main(["--intake", str(intake), "--batch", "1", "--out", str(out)])
    assert code == 0
    assert "Dry run" in capsys.readouterr().out
