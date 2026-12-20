import csv
import os
from pathlib import Path

from logic import PASSWORD_SKIP_REASON, attempted_keys, partition_candidates, rerun_skip_lines, row_requires_badge, skip_reason
from mail import extract_signals, link_for_domain
from runner import _password_row, main, prepare_env


def _row(name, domain, **extra):
    base = {
        "name": name,
        "domain": domain,
        "submit_url": f"https://{domain}/submit",
        "free_path": "yes",
        "badge_required": "no",
        "reciprocal_required": "no",
        "account_type": "none",
    }
    base.update(extra)
    return base


def test_hidden_ai_flag_does_not_skip_the_directory():
    row = _row("Warned", "warned.example", niche="general", hidden_ai_instructions="yes")
    intake = {"allowed_categories_for_listing": ["general"]}
    chosen, skips = partition_candidates([row], limit=5, intake=intake)
    assert [item["name"] for item in chosen] == ["Warned"]
    assert skips == []


def test_password_rows_are_skipped_with_the_stated_reason():
    rows = [
        _row("Free", "free.example"),
        _row("Locked", "locked.example", account_type="password"),
        _row("Badge", "badge.example", free_path="badge", badge_required="yes"),
    ]
    chosen, skips = partition_candidates(rows, limit=15, already=set())
    assert [row["name"] for row in chosen] == ["Free"]
    assert [row["name"] for row in skips] == ["Locked", "Badge"]
    assert PASSWORD_SKIP_REASON == "password signup skipped"


def test_niche_filter_and_ranking_for_a_consumer_product():
    intake = {
        "category": "Ticket price comparison",
        "allowed_categories_for_listing": ["general", "startup-launch", "consumer-apps", "saas"],
    }
    rows = [
        _row("SEO Dir", "seo.example", niche="seo", dr="90"),
        _row("Agents", "mcp.example", niche="mcp", dr="80"),
        _row("Prepper", "prep.example", niche="outdoors", dr="70"),
        _row("Launch", "launch.example", niche="startup-launch", dr="40", link_type_seen="dofollow"),
        _row("General Dir", "general.example", niche="general", dr="10"),
        _row("Software", "saas.example", niche="saas", dr="5"),
        _row("No DR", "nodr.example", niche="consumer-apps", dr="", link_type_seen="dofollow"),
        _row("OAuth", "oauth.example", niche="general", dr="99", account_type="oauth"),
    ]
    github = _row("Awesome SEO", "unused.example", niche="seo", submit_url="https://github.com/serpapi/awesome-seo-tools")
    github["domain"] = ""
    rows.append(github)
    chosen, skips = partition_candidates(rows, limit=100, intake=intake)
    assert [row["name"] for row in chosen] == ["Launch", "General Dir", "Software", "No DR"]
    reasons = {row["name"]: skip_reason(row) for row in skips}
    assert reasons["OAuth"] == "oauth signup skipped"
    assert reasons["Awesome SEO"] == "no domain"


def test_example_intake_keeps_general_and_startup_directories():
    from export_report import load_intake

    intake = load_intake(Path(__file__).resolve().parents[1] / "intake" / "intake.example.md")
    catalog = Path(__file__).resolve().parents[1] / "directories" / "directories.csv"
    with catalog.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    chosen, _skips = partition_candidates(rows, limit=1000, intake=intake)
    assert len(chosen) >= 40
    niches = {row.get("niche") for row in chosen}
    assert "general" in niches
    assert "startup-launch" in niches
    assert "seo" not in niches


def test_listing_saas_does_not_drop_general_directories():
    intake = {"category": "productivity", "allowed_categories_for_listing": ["productivity", "saas", "notes"], "tags": ["notes", "saas"]}
    rows = [
        _row("General Dir", "general.example", niche="general"),
        _row("Launch", "launch.example", niche="startup-launch"),
        _row("Software", "saas.example", niche="saas"),
        _row("SEO Dir", "seo.example", niche="seo"),
    ]
    chosen, _skips = partition_candidates(rows, limit=20, intake=intake)
    assert [row["name"] for row in chosen] == ["General Dir", "Launch", "Software"]


def test_manual_review_directories_sort_after_ordinary_ones():
    intake = {"allowed_categories_for_listing": ["general"]}
    rows = [
        _row("BBB.org", "bbb.org", niche="general", dr="93"),
        _row("Crunchbase", "crunchbase.com", niche="general", dr="91"),
        _row("Wikidata", "wikidata.org", niche="general", dr="90"),
        _row("F6S", "f6s.com", niche="general", dr="83"),
        _row("Small", "small.example", niche="general", dr="10"),
    ]
    chosen, _skips = partition_candidates(rows, limit=10, intake=intake)
    assert [row["name"] for row in chosen] == ["Small", "BBB.org", "Crunchbase", "Wikidata", "F6S"]


def test_phone_and_address_directories_sort_last_until_the_intake_has_them():
    rows = [
        _row("Call Us", "call.example", niche="general", dr="80", notes="A phone number is required."),
        _row("Mail Us", "mail.example", niche="general", dr="70", notes="Street address and ZIP are required."),
        _row("Plain", "plain.example", niche="general", dr="5"),
        _row("BBB.org", "bbb.org", niche="general", dr="99"),
    ]
    bare = {"allowed_categories_for_listing": ["general"]}
    without, _skips = partition_candidates(rows, limit=10, intake=bare)
    assert [row["name"] for row in without] == ["Plain", "BBB.org", "Call Us", "Mail Us"]
    supplied = {
        "allowed_categories_for_listing": ["general"],
        "business_phone": "+1 555 0100",
        "business_address": {"street": "1 Market Street", "city": "Austin", "zip": "78701"},
    }
    with_facts, _skips = partition_candidates(rows, limit=10, intake=supplied)
    assert [row["name"] for row in with_facts] == ["Call Us", "Mail Us", "Plain", "BBB.org"]


def test_ranking_puts_higher_dr_and_dofollow_first():
    intake = {"allowed_categories_for_listing": ["general"]}
    rows = [
        _row("Alpha", "alpha.example", niche="general", dr="20", link_type_seen="nofollow"),
        _row("Beta", "beta.example", niche="general", dr="20", link_type_seen="dofollow"),
        _row("Gamma", "gamma.example", niche="general", dr="50"),
    ]
    chosen, _skips = partition_candidates(rows, limit=10, intake=intake)
    assert [row["name"] for row in chosen] == ["Gamma", "Beta", "Alpha"]


def test_rerun_continues_confirmation_rows_and_prints_the_rest(tmp_path: Path, capsys):
    directories = tmp_path / "directories.csv"
    directories.write_text(
        "name,domain,submit_url,free_path,badge_required,reciprocal_required,account_type\n"
        "Waiting,waiting.example,https://waiting.example/submit,yes,no,no,none\n"
        "Retry,retry.example,https://retry.example/submit,yes,no,no,none\n"
        "Done,done.example,https://done.example/submit,yes,no,no,none\n"
        "Captcha,captcha.example,https://captcha.example/submit,yes,no,no,none\n",
        encoding="utf-8",
    )
    out = tmp_path / "runs"
    out.mkdir()
    log = out / "log.csv"
    log.write_text(
        "date,directory,domain,status,reason\n"
        "2026-01-01,Waiting,waiting.example,awaiting email confirmation,confirmation email requested\n"
        "2026-01-01,Retry,retry.example,needs-human,magic link\n"
        "2026-01-01,Done,done.example,submitted,success message\n"
        "2026-01-01,Captcha,captcha.example,needs-human,captcha\n",
        encoding="utf-8",
    )
    intake = tmp_path / "intake.yml"
    intake.write_text("product_name: Northwind\nwebsite: https://northwind.example\ncontact_email: listings@northwind.example\n", encoding="utf-8")
    code = main(["--intake", str(intake), "--batch", "10", "--out", str(out), "--directories", str(directories)])
    printed = capsys.readouterr().out
    assert code == 0
    assert "Waiting" in printed and "waiting.example" in printed
    assert "Retry" in printed and "retry.example" in printed
    assert "Skipped Done: status submitted (success message)" in printed
    assert "Skipped Captcha: status needs-human (captcha)" in printed
    assert "awaiting email confirmation" in log.read_text(encoding="utf-8")
    lines = rerun_skip_lines(
        [{"name": "Done", "domain": "done.example"}],
        [{"directory": "Done", "domain": "done.example", "status": "submitted", "reason": "success message"}],
    )
    assert lines == ["Skipped Done: status submitted (success message)"]


def test_supabase_redirect_is_a_confirmation_link():
    link = "https://abc.supabase.co/auth/v1/verify?type=magiclink&redirect_to=https%3A%2F%2Ffounder.best%2Fsubmit"
    found = extract_signals(f"Sign in: {link}", "founder.best")
    assert found["link"] == link
    assert link_for_domain("https://founder.best/confirm?token=1", "founder.best")
    assert not link_for_domain(link.replace("founder.best", "other.example"), "founder.best")


def test_already_logged_sites_are_not_selected_again():
    rows = [
        _row("Free", "free.example"),
        _row("Next", "next.example", free_path="queue"),
    ]
    already = attempted_keys([{"domain": "free.example", "directory": "Free", "status": "submitted"}])
    chosen, skips = partition_candidates(rows, limit=15, already=already)
    assert skips == []
    assert [row["name"] for row in chosen] == ["Next"]


def test_dry_run_lists_directories_and_does_not_write_a_log(tmp_path: Path, capsys):
    intake = tmp_path / "intake.yml"
    intake.write_text("product_name: Northwind Notes\nwebsite: https://northwind.example\ncontact_email: listings@northwind.example\n", encoding="utf-8")
    out = tmp_path / "runs" / "northwind"
    code = main(["--intake", str(intake), "--batch", "2", "--out", str(out)])
    assert code == 0
    printed = capsys.readouterr().out
    assert "Dry run" in printed
    assert "https://" in printed
    assert not (out / "log.csv").exists()
    assert not (out / "report.pdf").exists()


def test_paid_config_is_resolved_from_the_env_file_directory(tmp_path: Path, monkeypatch):
    env_dir = tmp_path / "runners" / "openrouter"
    env_dir.mkdir(parents=True)
    target = tmp_path / "paid-mode"
    target.mkdir()
    (target / "paid.example.yml").write_text("paid_mode:\n  enabled: false\n", encoding="utf-8")
    (env_dir / ".env").write_text("PAID_CONFIG=../../paid-mode/paid.example.yml\n", encoding="utf-8")
    monkeypatch.delenv("PAID_CONFIG", raising=False)
    prepare_env(env_dir / ".env")
    assert Path(os.environ["PAID_CONFIG"]) == (target / "paid.example.yml").resolve()


def test_negated_badge_notes_stay_eligible_and_a_real_badge_is_logged():
    maker = _row(
        "MakerHunt",
        "makerhunt.io",
        badge_required="no",
        notes="Free path exists. No badge required on the free path.",
    )
    explicit = _row("Plain", "plain.example", badge_required="no", notes="No badge required.")
    required = _row("HUNT0", "hunt0.com", notes="Free path exists. Badge required on the live page.")
    assert row_requires_badge(maker) is False
    assert row_requires_badge(explicit) is False
    assert row_requires_badge(required) is True
    chosen, skips = partition_candidates([maker, explicit, required], limit=5)
    assert [row["name"] for row in chosen] == ["MakerHunt", "Plain"]
    assert [row["name"] for row in skips] == ["HUNT0"]
    logged = _password_row(skips[0], "2026-12-15")
    assert logged["status"] == "skipped"
    assert logged["reason"] == "badge required"
    assert logged["directory"] == "HUNT0"


def test_imap_extracts_a_same_domain_link_and_code():
    body = "Your code: 482193\nConfirm: https://directory.example/verify?token=abc"
    found = extract_signals(body, "directory.example")
    assert found["code"] == "482193"
    assert found["link"].startswith("https://directory.example/")
