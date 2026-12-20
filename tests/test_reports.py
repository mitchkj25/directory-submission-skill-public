from pathlib import Path

from export_report import (
    CREDIT,
    SCAN_QUESTION,
    WORDMARK,
    Branding,
    pdf_page_count,
    render_html,
    render_markdown,
    render_pdf,
    track,
    write_log_csv,
)

ROOT = Path(__file__).resolve().parents[1]


def rows():
    return [
        {
            "date": "2026-12-14",
            "directory": "Example Dir",
            "status": "in-review",
            "reason": "confirmation page",
            "proof_url": "https://example-dir.com/thanks",
            "live_url": "",
            "link_type": "",
            "link_checked_on": "",
            "email_used": "inbox@example.com",
            "injected_text": "",
        }
    ]


def test_scan_links_use_the_funnel_utm_pattern():
    url = track("readme")
    assert url.startswith("https://whywontai.com/?")
    assert "utm_source=github" in url
    assert "utm_medium=oss" in url
    assert "utm_campaign=dir-skill" in url
    assert "utm_content=readme" in url
    assert "ref=gh" in url
    assert url.endswith("#free-scan")


def test_day_reports_carry_the_wordmark_credit_and_footer():
    for day in (1, 14, 30):
        text = render_markdown(day, rows(), product="Northwind Notes", baseline_score="12")
        assert text.startswith("# Why Won't AI")
        assert "Why Won't AI directory submission report" in text
        assert "![Why Won't AI](data:image/png;base64," in text
        assert "logo-full-green.png" not in text
        assert "/workspace/" not in text
        assert "The report branding stays Why Won't AI." not in text
        assert CREDIT in text
        assert "whywontai.com" in text
        assert "utm_content=report-pdf" in text
        assert "Northwind Notes" in text
        assert "Starter $29/mo" in text
        assert "Pro $99/mo" in text
        assert "Agency $299/mo" in text
    day30 = render_markdown(30, rows(), product="Northwind Notes", baseline_score="12", rescan_score="14")
    assert SCAN_QUESTION in day30
    assert "utm_content=skill-step7" in day30
    assert "Day-30 AI-visibility scan: 14" in day30
    assert "not recorded" not in day30.split("Day-30")[1][:80]


def test_missing_logo_uses_the_text_wordmark(tmp_path: Path):
    branding = Branding(logo_path=str(tmp_path / "missing.png"))
    text = render_markdown(1, rows(), product="Northwind Notes", baseline_score="4", branding=branding)
    assert WORDMARK in text
    assert CREDIT in text


def test_user_logo_does_not_remove_the_credit(tmp_path: Path):
    logo = tmp_path / "ours.png"
    user = tmp_path / "user.png"
    # 1x1 png
    png = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
    )
    logo.write_bytes(png)
    user.write_bytes(png)
    branding = Branding(logo_path=str(logo), user_logo_path=str(user))
    text = render_markdown(14, rows(), product="Northwind Notes", baseline_score="4", branding=branding)
    assert "Your logo" in text
    assert CREDIT in text
    assert "Why Won't AI" in text


def test_csv_footer_is_a_credit_row_with_the_scan_link(tmp_path: Path):
    dest = tmp_path / "log.csv"
    write_log_csv(rows(), dest)
    text = dest.read_text(encoding="utf-8")
    assert text.strip().splitlines()[-1].startswith("," + CREDIT + ",credit,")
    assert "utm_content=report-csv" in text
    assert "inbox@example.com" in text


def test_pdf_is_a_real_document_and_cards_are_plain(tmp_path: Path):
    branding = Branding(logo_path=str(ROOT / "reports" / "brand" / "logo-full-green.png"))
    document = render_html(1, rows(), product="Northwind Notes", website="https://northwind.example", baseline_score="12", branding=branding)
    assert "border: 1px solid #e5e3dc" in document
    assert "box-shadow: none" in document
    assert "border-top" not in document
    assert CREDIT in document
    assert "Why Won't AI" in document
    assert 'class="logo"' in document
    assert '<span class="wordmark">Why Won\'t AI</span>' not in document
    assert "The report branding stays Why Won't AI." not in document
    assert "utm_content=report-pdf" in document
    assert "Free scan" in document
    assert "whywontai.com" in document
    assert "Northwind Notes" in document
    payload = render_pdf(1, rows(), product="Northwind Notes", website="https://northwind.example", baseline_score="12", branding=branding)
    assert payload.startswith(b"%PDF")
    assert len(payload) > 1000
    assert pdf_page_count(payload) >= 1
    missing = render_html(1, rows(), product="Northwind Notes", baseline_score="1", branding=Branding(logo_path=str(tmp_path / "nope.png")))
    assert WORDMARK in missing
    assert CREDIT in missing
