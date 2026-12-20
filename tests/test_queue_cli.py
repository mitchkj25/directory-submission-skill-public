import csv
import json
from pathlib import Path

import pytest

from queue_cli import (
    CREDIT,
    QueueError,
    init_queue,
    load_queue,
    main,
    next_batch,
    pending_items,
    record_outcome,
    render_report,
    save_queue,
    write_log,
    write_report,
)

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "directories" / "directories.csv"

FIELDS = [
    "domain",
    "name",
    "submit_url",
    "category_fit",
    "niche",
    "free_path",
    "badge_required",
    "reciprocal_required",
    "account_type",
    "captcha",
    "email_verification",
    "link_type_seen",
    "link_type_checked_on",
    "dr",
    "dr_source",
    "dr_checked_on",
    "typical_wait",
    "last_checked_on",
    "checked_by",
    "notes",
    "source_url",
    "hidden_ai_instructions",
]


def _write_catalog(path: Path, rows: list[dict[str, str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in FIELDS})
    return path


def _row(name: str, domain: str, **extra: str) -> dict[str, str]:
    base = {
        "domain": domain,
        "name": name,
        "submit_url": f"https://{domain}/submit",
        "category_fit": extra.get("niche", "general"),
        "niche": "general",
        "free_path": "yes",
        "badge_required": "no",
        "reciprocal_required": "no",
        "account_type": "none",
        "notes": "Free path exists.",
    }
    base.update(extra)
    return base


def _intake(path: Path, **extra) -> Path:
    data = {
        "product_name": "Northwind Notes",
        "website": "https://northwind.example",
        "contact_email": "listings@northwind.example",
        "paid_mode": False,
        "allowed_categories_for_listing": ["general", "startup-launch", "saas"],
        "baseline_score": "12",
    }
    data.update(extra)
    path.write_text(json.dumps(data), encoding="utf-8")
    # YAML is a superset of JSON for this mapping.
    return path


def test_init_filters_paid_badge_category_limit_and_skip_domains(tmp_path: Path):
    catalog = _write_catalog(
        tmp_path / "directories.csv",
        [
            _row("Paid Dir", "paid.example", free_path="paid_only", dr="90"),
            _row("Badge Dir", "badge.example", free_path="badge", badge_required="yes", dr="80"),
            _row("SEO Dir", "seo.example", niche="seo", category_fit="seo", dr="70"),
            _row("Skip Me", "skip.example", dr="60"),
            _row("Launch", "launch.example", niche="startup-launch", category_fit="startup-launch", dr="50"),
            _row("SaaS Dir", "saas.example", niche="saas", category_fit="saas", dr="40"),
            _row("OAuth Dir", "oauth.example", account_type="oauth", dr="30"),
            _row("General Dir", "general.example", dr="10"),
        ],
    )
    intake = _intake(tmp_path / "intake.yml")
    run = tmp_path / "run"
    queue = init_queue(
        run_dir=run,
        directories=catalog,
        intake_path=intake,
        paid_mode=None,
        skip_badges=True,
        category="",
        limit=3,
        skip_domains=["skip.example"],
        product="",
    )
    names = [item["name"] for item in queue["items"]]
    assert names == ["Launch", "SaaS Dir", "OAuth Dir"]
    assert queue["paid_mode"] is False
    assert queue["product"] == "Northwind Notes"
    excluded = {row["name"]: row["reason"] for row in queue["excluded"]}
    assert excluded["Paid Dir"] == "paid listing while paid_mode is false"
    assert excluded["Badge Dir"] == "badge required"
    assert excluded["SEO Dir"] == "niche is not in the intake"
    assert excluded["Skip Me"] == "skip-domains"
    assert (run / "queue.json").is_file()
    assert (run / "log.csv").is_file()


def test_init_category_and_include_badge(tmp_path: Path):
    catalog = _write_catalog(
        tmp_path / "directories.csv",
        [
            _row("Badge Dir", "badge.example", badge_required="yes", niche="saas", category_fit="saas"),
            _row("SaaS Dir", "saas.example", niche="saas", category_fit="saas"),
            _row("General Dir", "general.example"),
        ],
    )
    queue = init_queue(
        run_dir=tmp_path / "run",
        directories=catalog,
        intake_path=None,
        paid_mode=False,
        skip_badges=False,
        category="saas",
        limit=None,
        skip_domains=[],
        product="Northwind Notes",
    )
    names = [item["name"] for item in queue["items"]]
    assert names == ["Badge Dir", "SaaS Dir"]
    assert queue["items"][0]["badge_required"] == "yes"


def test_init_cli_reads_paid_mode_from_intake(tmp_path: Path):
    catalog = _write_catalog(
        tmp_path / "directories.csv",
        [
            _row("Paid Dir", "paid.example", free_path="paid_only"),
            _row("Free Dir", "free.example"),
        ],
    )
    intake = tmp_path / "intake.yml"
    intake.write_text("product_name: Northwind Notes\npaid_mode: false\n", encoding="utf-8")
    run = tmp_path / "run"
    assert (
        main(
            [
                "init",
                "--out",
                str(run),
                "--intake",
                str(intake),
                "--directories",
                str(catalog),
                "--no-badge",
            ]
        )
        == 0
    )
    queue = load_queue(run)
    assert [item["name"] for item in queue["items"]] == ["Free Dir"]


def test_next_returns_pending_batch_and_skips_recorded_rows(tmp_path: Path):
    catalog = _write_catalog(
        tmp_path / "directories.csv",
        [
            _row("One", "one.example", dr="30"),
            _row("Two", "two.example", dr="20"),
            _row("Three", "three.example", dr="10"),
        ],
    )
    run = tmp_path / "run"
    queue = init_queue(
        run_dir=run,
        directories=catalog,
        intake_path=None,
        paid_mode=False,
        skip_badges=True,
        category="",
        limit=None,
        skip_domains=[],
        product="Northwind Notes",
    )
    first = next_batch(queue, 2)
    assert [item["name"] for item in first] == ["One", "Two"]
    record_outcome(
        queue,
        directory="One",
        status="submitted",
        proof_url="https://one.example/thanks",
        reason="confirmation page",
        email_used="listings@northwind.example",
    )
    second = next_batch(queue, 2)
    assert [item["name"] for item in second] == ["Two", "Three"]
    assert [item["name"] for item in pending_items(queue)] == ["Two", "Three"]


def test_next_cli_prints_structured_text_and_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    catalog = _write_catalog(
        tmp_path / "directories.csv",
        [_row("One", "one.example", notes="Needs a logo.")],
    )
    run = tmp_path / "run"
    init_queue(
        run_dir=run,
        directories=catalog,
        intake_path=None,
        paid_mode=False,
        skip_badges=True,
        category="",
        limit=None,
        skip_domains=[],
        product="Northwind Notes",
    )
    assert main(["next", "--run", str(run), "--n", "1"]) == 0
    text = capsys.readouterr().out
    assert "One" in text
    assert "https://one.example/submit" in text
    assert "pricing: free" in text
    assert "badge: no" in text
    assert "Needs a logo." in text
    assert main(["next", "--run", str(run), "--n", "1", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["batch"][0]["name"] == "One"
    assert payload["batch"][0]["submit_url"] == "https://one.example/submit"
    assert payload["pending"] == 1


def test_record_updates_queue_and_log_idempotently(tmp_path: Path):
    catalog = _write_catalog(tmp_path / "directories.csv", [_row("One", "one.example")])
    run = tmp_path / "run"
    queue = init_queue(
        run_dir=run,
        directories=catalog,
        intake_path=None,
        paid_mode=False,
        skip_badges=True,
        category="",
        limit=None,
        skip_domains=[],
        product="Northwind Notes",
    )
    record_outcome(
        queue,
        directory="one.example",
        status="submitted",
        proof_url="https://one.example/thanks",
        reason="page said submitted",
        email_used="listings@northwind.example",
    )
    record_outcome(
        queue,
        directory="One",
        status="live",
        proof_url="https://one.example/thanks",
        live_url="https://one.example/tools/northwind",
        link_type="dofollow",
        reason="opened the listing",
        email_used="listings@northwind.example",
    )
    save_queue(run, queue)
    write_log(run, queue)
    saved = load_queue(run)
    assert len(saved["items"]) == 1
    item = saved["items"][0]
    assert item["status"] == "live"
    assert item["live_url"] == "https://one.example/tools/northwind"
    log_rows = list(csv.DictReader((run / "log.csv").open(encoding="utf-8")))
    data = [row for row in log_rows if row["status"] != "credit"]
    assert len(data) == 1
    assert data[0]["directory"] == "One"
    assert data[0]["status"] == "live"
    assert data[0]["live_url"] == "https://one.example/tools/northwind"
    assert data[0]["link_type"] == "dofollow"
    assert data[0]["email_used"] == "listings@northwind.example"
    assert log_rows[-1]["directory"] == CREDIT
    assert queue["items"][0]["status"] == "live"


def test_record_cli_is_idempotent(tmp_path: Path):
    catalog = _write_catalog(tmp_path / "directories.csv", [_row("One", "one.example")])
    run = tmp_path / "run"
    assert main(["init", "--out", str(run), "--directories", str(catalog), "--product", "Northwind Notes"]) == 0
    args = [
        "record",
        "--run",
        str(run),
        "--directory",
        "One",
        "--status",
        "awaiting-email",
        "--proof-url",
        "https://one.example/check-email",
        "--reason",
        "confirm inbox",
        "--email-used",
        "listings@northwind.example",
    ]
    assert main(args) == 0
    assert main(args) == 0
    log_rows = [row for row in csv.DictReader((run / "log.csv").open(encoding="utf-8")) if row["status"] != "credit"]
    assert len(log_rows) == 1
    assert log_rows[0]["status"] == "awaiting-email"
    queue = load_queue(run)
    assert queue["items"][0]["status"] == "awaiting-email"


def test_live_requires_a_verified_url_and_submitted_cannot_carry_one():
    queue = {
        "items": [
            {
                "name": "One",
                "domain": "one.example",
                "status": "pending",
                "reason": "",
                "proof_url": "",
                "live_url": "",
                "link_type": "",
                "email_used": "",
            }
        ]
    }
    with pytest.raises(QueueError, match="live_url"):
        record_outcome(queue, directory="One", status="live", proof_url="https://one.example/thanks")
    with pytest.raises(QueueError, match="live_url is only allowed"):
        record_outcome(
            queue,
            directory="One",
            status="submitted",
            proof_url="https://one.example/thanks",
            live_url="https://one.example/thanks",
        )


def test_report_separates_statuses_and_asks_for_the_day_30_scan(tmp_path: Path):
    catalog = _write_catalog(
        tmp_path / "directories.csv",
        [
            _row("Live Dir", "live.example", dr="40"),
            _row("Submit Dir", "submit.example", dr="30"),
            _row("Mail Dir", "mail.example", dr="20"),
            _row("Human Dir", "human.example", dr="10"),
            _row("Skip Dir", "skipdir.example", dr="5"),
            _row("Block Dir", "block.example", dr="1"),
        ],
    )
    run = tmp_path / "run"
    queue = init_queue(
        run_dir=run,
        directories=catalog,
        intake_path=_intake(tmp_path / "intake.yml"),
        paid_mode=None,
        skip_badges=True,
        category="",
        limit=None,
        skip_domains=[],
        product="",
    )
    record_outcome(
        queue,
        directory="Live Dir",
        status="live",
        live_url="https://live.example/northwind",
        link_type="nofollow",
        reason="opened listing",
    )
    record_outcome(
        queue,
        directory="Submit Dir",
        status="submitted",
        proof_url="https://submit.example/thanks",
        reason="in review",
    )
    record_outcome(
        queue,
        directory="Mail Dir",
        status="awaiting-email",
        proof_url="https://mail.example/check",
        reason="confirm inbox",
    )
    record_outcome(
        queue,
        directory="Human Dir",
        status="needs-human",
        reason="Cloudflare Turnstile",
    )
    record_outcome(queue, directory="Skip Dir", status="skipped", reason="badge required on the live page")
    record_outcome(queue, directory="Block Dir", status="blocked", reason="site error 500")
    text = render_report(queue)
    path = write_report(run, queue)
    written = path.read_text(encoding="utf-8")
    assert "Product:" in written
    assert CREDIT in written
    assert text.split("## Counts", 1)[1] == written.split("## Counts", 1)[1]
    assert "live: 1" in text
    assert "submitted: 1" in text
    assert "awaiting-email: 1" in text
    assert "needs-human: 1" in text
    assert "skipped: 1" in text
    assert "blocked: 1" in text
    assert "https://live.example/northwind" in text
    assert "opened listing" in text
    assert "https://submit.example/thanks" in text
    assert "Cloudflare Turnstile" in text
    submitted_section = text.split("## Submitted and awaiting email", 1)[1].split("## Needs a person", 1)[0]
    assert "Submit Dir" in submitted_section
    assert "Mail Dir" in submitted_section
    assert "Live Dir" not in submitted_section
    assert "Did these listings get you mentioned by AI?" in text
    assert "utm_content=skill-step7" in text
    assert CREDIT in text
    assert text.startswith("# Why Won't AI")
    assert "Why Won't AI directory submission report." in text
    assert "whywontai.com" in text
    assert "utm_content=report-csv" in text
    assert "Submitted is not live" in text
    # A submitted proof URL must not be listed as a live URL.
    live_section = text.split("## Live listings", 1)[1].split("## Submitted and awaiting email", 1)[0]
    assert "https://submit.example/thanks" not in live_section
    assert main(["report", "--run", str(run)]) == 0
    assert (run / "report.md").is_file()


def test_phone_and_manual_review_rows_sort_after_ordinary_directories(tmp_path: Path):
    catalog = _write_catalog(
        tmp_path / "directories.csv",
        [
            _row("Google Business Profile", "business.google.com", dr="100", notes="A phone number is requested."),
            _row("Crunchbase", "crunchbase.com", dr="91"),
            _row("Unknown Path", "unknown.example", dr="80", free_path=""),
            _row("Ordinary Dir", "ordinary.example", dr="10"),
        ],
    )
    queue = init_queue(
        run_dir=tmp_path / "run",
        directories=catalog,
        intake_path=_intake(tmp_path / "intake.yml"),
        paid_mode=None,
        skip_badges=True,
        category="",
        limit=None,
        skip_domains=[],
        product="",
    )
    assert [item["name"] for item in queue["items"]] == [
        "Ordinary Dir",
        "Unknown Path",
        "Google Business Profile",
        "Crunchbase",
    ]


def test_next_refuses_blank_routine_fields_until_they_are_confirmed(tmp_path: Path):
    catalog = _write_catalog(tmp_path / "directories.csv", [_row("One", "one.example")])
    intake = _intake(tmp_path / "intake.yml", draft=False)
    run = tmp_path / "run"
    init_queue(
        run_dir=run,
        directories=catalog,
        intake_path=intake,
        paid_mode=None,
        skip_badges=True,
        category="",
        limit=None,
        skip_domains=[],
        product="",
    )
    assert main(["next", "--run", str(run), "--n", "1"]) == 1
    filled = _intake(
        intake,
        draft=False,
        vendor_name="Northwind Notes",
        company_name="Northwind Notes",
        year_founded="2024",
        launch_date="2024-03-01",
        tech_stack=["Python"],
    )
    assert filled == intake
    assert main(["next", "--run", str(run), "--n", "1"]) == 0


def test_init_refuses_a_draft_intake(tmp_path: Path):
    catalog = _write_catalog(tmp_path / "directories.csv", [_row("One", "one.example")])
    intake = tmp_path / "intake.yml"
    intake.write_text("draft: true\nproduct_name: Northwind Notes\npaid_mode: false\n", encoding="utf-8")
    with pytest.raises(QueueError, match="draft"):
        init_queue(
            run_dir=tmp_path / "run",
            directories=catalog,
            intake_path=intake,
            paid_mode=None,
            skip_badges=True,
            category="",
            limit=None,
            skip_domains=[],
            product="",
        )
    assert not (tmp_path / "run" / "queue.json").exists()


def test_next_cli_flags_turnstile_and_report_does_not_treat_pending_as_submitted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    catalog = _write_catalog(
        tmp_path / "directories.csv",
        [_row("Human Dir", "human.example", captcha="turnstile", notes="Captcha type: turnstile.")],
    )
    run = tmp_path / "run"
    init_queue(
        run_dir=run,
        directories=catalog,
        intake_path=None,
        paid_mode=False,
        skip_badges=True,
        category="",
        limit=None,
        skip_domains=[],
        product="Northwind Notes",
    )
    assert main(["next", "--run", str(run), "--n", "1"]) == 0
    text = capsys.readouterr().out
    assert "CAPTCHA or Turnstile. Bring the tab up for the user" in text
    assert "stay pending until you record" in text
    report = render_report(load_queue(run))
    submitted = report.split("## Submitted and awaiting email", 1)[1].split("## Pending", 1)[0]
    pending = report.split("## Pending", 1)[1].split("## Needs a person", 1)[0]
    assert "Human Dir" not in submitted
    assert "Human Dir" in pending
    assert "Pending directories still in the queue: 1" in report
    assert "They are not submitted." in report
    assert report.startswith("# Why Won't AI")
    assert CREDIT in report
    assert "whywontai.com" in report


def test_report_refreshes_the_product_name_from_a_corrected_intake(tmp_path: Path):
    catalog = _write_catalog(tmp_path / "directories.csv", [_row("One", "one.example")])
    intake = tmp_path / "intake.yml"
    intake.write_text(
        "draft: false\nproduct_name: Old Headline Name\nwebsite: https://northwind.example\npaid_mode: false\n",
        encoding="utf-8",
    )
    run = tmp_path / "run"
    init_queue(
        run_dir=run,
        directories=catalog,
        intake_path=intake,
        paid_mode=None,
        skip_badges=True,
        category="",
        limit=None,
        skip_domains=[],
        product="",
    )
    intake.write_text(
        "draft: false\nproduct_name: Northwind Notes\nwebsite: https://northwind.example\nbaseline_score: 9\npaid_mode: false\n",
        encoding="utf-8",
    )
    assert main(["report", "--run", str(run), "--intake", str(intake)]) == 0
    report = (run / "report.md").read_text(encoding="utf-8")
    assert "Product: Northwind Notes." in report
    assert "Old Headline Name" not in report
    assert "Baseline AI-visibility scan: 9" in report
    assert report.startswith("# Why Won't AI")
    assert "![Why Won't AI](data:image/png;base64," in report
    assert "logo-full-green.png" not in report
    assert "The report branding stays Why Won't AI." not in report
    assert "## Pending" in report
    assert CREDIT in report
    assert "utm_content=skill-step7" in report
    assert "whywontai.com" in report
    assert load_queue(run)["product"] == "Northwind Notes"


def test_real_catalog_init_honors_limit(tmp_path: Path):
    run = tmp_path / "run"
    queue = init_queue(
        run_dir=run,
        directories=CATALOG,
        intake_path=ROOT / "intake" / "intake.example.md",
        paid_mode=None,
        skip_badges=True,
        category="",
        limit=5,
        skip_domains=[],
        product="",
    )
    assert len(queue["items"]) == 5
    assert all(item["status"] == "pending" for item in queue["items"])
    assert all(item["submit_url"].startswith("https://") for item in queue["items"])
    assert all(item["badge_required"] != "yes" for item in queue["items"])
