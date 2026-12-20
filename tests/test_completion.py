import json
import os
import stat
import time
from pathlib import Path

from completion import (
    browser_died,
    continue_selector,
    description_fill_value,
    description_for_field,
    description_is_junk,
    field_max_length,
    required_min_length,
    sum_field_selector,
    scaled_step_cap,
    error_text,
    google_prompt_number,
    google_scope_refused,
    google_selector,
    human_state,
    is_category_combobox,
    is_suggestion_chip,
    match_choice,
    missing_intake_keys,
    read_credential,
    repeat_verdict,
    restore_human_state,
    run_pool,
    save_human_state,
    create_account_selector,
    account_exists,
    location_option,
    login_submit_selector,
    signup_form_ready,
    signup_selector,
    form_is_shell,
    form_step_ready,
    session_state,
    best_category_matches,
    category_fill_refused,
    empty_listing_fields,
    upload_accepted,
    advance_name,
    earliest_free_launch_week,
    free_closed_reason,
    plain_sum_answer,
    category_reveal_selector,
    required_category_selector,
    is_network_error,
    majority_step,
    mismatch_should_log,
    public_network_event,
    should_record_response,
    site_error_line,
    conflict_slug,
    draft_ownership,
    product_page_status,
    product_page_url,
    resume_landed,
    schedule_form_ready,
    slug_from_product_name,
    slug_source,
    resume_selector,
    taken_conflict_line,
    validation_line,
    launch_decision,
    subcategory_chip_present,
    subcategory_match,
    listed_subcategory,
    subcategory_hold,
    selected_option_label,
    proof_field_lines,
    empty_required_names,
    unset_category_name,
    step_is_complete,
    is_list_field,
    value_for_field,
    platform_unset,
    wizard_budget_seconds,
    write_credential,
)
from logic import challenge_reason, end_page_confirmation, fill_is_allowed, human_blocker, listed_in_these_subcategories, listing_added, login_offer, needs_email_confirmation, normalize_intake, page_requires_badge, partition_candidates, signup_path, submission_evidence, submission_receipt, submissions_paused
from page_text import prepare_page_text
from export_report import render_html
from playwright.sync_api import sync_playwright
from runner import (
    ATTEMPT_BUDGET,
    RUNNER_BEHAVIOR_VERSION,
    append_attempt,
    attempt_limit_reached,
    attempts_paths,
    read_attempt_rows,
    DirectoryRunner,
    PlaywrightPage,
    apply_email_confirmation,
    launch_session,
    materialize_upload,
    upload_payload,
    read_magic_link,
    run_with_timeout,
    session_headless,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "multi-step-form.html"
INTAKE = {
    "product_name": "Northwind Notes",
    "website": "https://northwind.example",
    "one_line": "Shared notes for a small team.",
    "contact_email": "listings@northwind.example",
    "signup_path": "email",
    "signup_inbox": "agent",
}


class CaptureModel:
    def __init__(self, actions: list[dict]) -> None:
        self.actions = list(actions)
        self.sent: list[dict] = []

    def complete(self, messages) -> dict:
        self.sent.append(json.loads(messages[1]["content"]))
        return self.actions.pop(0)


class TextPage:
    def __init__(self, text: str, fields: list[dict] | None = None) -> None:
        self.url = "https://example-dir.com/submit"
        self._text = text
        self._fields = fields or []
        self.fills: list[tuple[str, str]] = []
        self.clicks: list[str] = []

    def goto(self, url: str) -> None:
        self.url = url

    def content(self) -> str:
        return self._text

    def fields(self) -> list[dict]:
        return self._fields

    def fill(self, selector: str, value: str) -> None:
        self.fills.append((selector, value))
        for field in self._fields:
            if field.get("selector") == selector:
                field["value"] = value

    def click(self, selector: str) -> None:
        self.clicks.append(selector)


def _directory(**extra) -> dict:
    base = {
        "name": "Example Dir",
        "domain": "example-dir.com",
        "submit_url": "https://example-dir.com/submit",
        "free_path": "yes",
        "niche": "general",
    }
    base.update(extra)
    return base


def test_repeat_fill_stops_instead_of_using_the_step_cap():
    page = TextPage(
        "Product URL",
        [{"tag": "input", "type": "url", "selector": "#url", "label": "Website", "name": "website", "placeholder": "", "value": ""}],
    )
    model = CaptureModel(
        [
            {"action": "fill", "selector": "#url", "value": "https://northwind.example"},
            {"action": "fill", "selector": "#url", "value": "https://northwind.example"},
            {"action": "stop", "reason": "should not be needed"},
        ]
    )
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, max_steps=25)
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] == "blocked"
    assert log["reason"].startswith("repeat loop")
    assert "fill #url" in log["reason"]
    assert "upload=" in log["reason"]
    assert page.fills.count(("#url", "https://northwind.example")) == 1
    assert "action_history" in model.sent[0]
    assert model.sent[0]["form_fields"][0].get("value") in {"", "https://northwind.example"}


def test_challenge_page_is_not_submitted():
    page = TextPage("Just a moment. Checking your browser. Vercel security checkpoint.", [])
    model = CaptureModel([{"action": "stop", "reason": "looks done"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"})
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] == "needs-human"
    assert log["reason"] in {"cloudflare", "captcha"}
    assert model.actions


def test_stop_without_confirmation_is_unverified():
    page = TextPage("Ordinary form. Nothing else.", [{"tag": "input", "type": "text", "selector": "#note", "label": "Note", "value": "hello"}])
    model = CaptureModel([{"action": "stop", "reason": "I think it worked"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"})
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] == "unverified"


def test_badge_checkbox_is_skipped():
    page = TextPage(
        "Add our badge to continue.",
        [{"tag": "input", "type": "checkbox", "selector": "#badge", "label": "I added your badge", "required": True, "checked": False}],
    )
    model = CaptureModel([{"action": "stop", "reason": "submitted"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"})
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] == "skipped"
    assert log["reason"].startswith("badge required:")
    assert "add our badge" in log["reason"]
    assert "Add our badge to continue." in log["reason"]
    assert model.actions


def test_password_is_written_only_to_the_credentials_file(tmp_path: Path):
    secret = tmp_path / "outside" / "credentials.tsv"
    page = TextPage(
        "Create your account",
        [
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
            {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
        ],
    )
    model = CaptureModel([{"action": "stop", "reason": "account form"}])
    runner = DirectoryRunner(
        page,
        model,
        allow_domains={"example-dir.com"},
        credentials_path=secret,
        signup_override="email",
    )
    runner.run_one(_directory(account_type="password"), INTAKE)
    record = json.loads(secret.read_text(encoding="utf-8").strip())
    assert record["domain"] == "example-dir.com"
    assert record["email"] == "listings@northwind.example"
    assert record["created_at"]
    password = record["password"]
    assert password
    assert stat.S_IMODE(secret.stat().st_mode) == 0o600
    blob = json.dumps(model.sent)
    assert password not in blob
    assert ("#password", password) in page.fills


def test_youtube_label_is_not_a_google_consent_screen():
    page = TextPage(
        "YouTube URL. Submit a youtube demo video.",
        [{"tag": "input", "type": "url", "selector": "#youtube", "label": "YouTube URL", "name": "youtube", "value": ""}],
    )
    model = CaptureModel([{"action": "stop", "reason": "form is open"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, signup_override="email")
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] != "needs-human"
    assert "scope" not in log["reason"]


def test_google_broad_scope_and_other_oauth_are_refused():
    page = TextPage(
        "Google Account wants to access Drive and Gmail.",
        [{"tag": "button", "type": "button", "selector": "#google", "text": "Sign in with Google", "label": "Sign in with Google"}],
    )
    page.url = "https://accounts.google.com/o/oauth2/consent"
    model = CaptureModel([{"action": "click", "selector": "#github", "value": ""}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, signup_override="email+google")
    log = runner.run_one(_directory(account_type="oauth"), INTAKE)
    assert log["status"] == "needs-human"
    assert "scope" in log["reason"]


def test_user_inbox_without_imap_waits_for_a_person():
    page = TextPage("Check your email for the confirmation link.")
    model = CaptureModel([{"action": "stop", "reason": "email sent"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, signup_override="email", imap_available=False)
    intake = dict(INTAKE)
    intake["signup_inbox"] = "user"
    log = runner.run_one(_directory(), intake)
    assert log["status"] == "needs-human"
    assert "user's inbox" in log["reason"]


def test_saved_human_state_can_be_restored(tmp_path: Path):
    state = human_state(
        _directory(),
        "https://example-dir.com/submit",
        "captcha",
        [{"selector": "#product-name", "value": "Northwind Notes"}],
    )
    path = save_human_state(tmp_path, state)
    loaded = json.loads(path.read_text(encoding="utf-8"))
    page = TextPage("captcha")
    restore_human_state(page, loaded)
    assert page.url == "https://example-dir.com/submit"
    assert page.fills == [("#product-name", "Northwind Notes")]
    assert "password" not in path.read_text(encoding="utf-8")


def test_signup_path_defaults_off_and_email_is_opt_in():
    assert signup_path({}) == "off"
    assert signup_path({"signup_path": "email"}) == "email"
    assert signup_path({"allow_password_signup": True}) == "email"
    assert signup_path({}, override="email+google") == "email+google"


def test_concurrency_runs_every_directory():
    seen = []

    def worker(item: str) -> str:
        seen.append(item)
        return item.upper()

    assert run_pool(["a", "b", "c"], worker, 2) == ["A", "B", "C"]
    assert sorted(seen) == ["a", "b", "c"]


def test_repeat_verdict_flags_a_second_identical_fill():
    history = [{"action": "fill", "selector": "#url", "skipped": True}]
    assert repeat_verdict(history, "fill", "#url", "https://northwind.example", "https://northwind.example") == "repeat loop"


def test_visible_upsell_is_not_a_hidden_instruction():
    visible, snippets = prepare_page_text("<p>Choose fast-track submissions if you are in a hurry.</p>")
    assert "fast-track" in visible
    assert snippets == []
    hidden_visible, hidden_snippets = prepare_page_text('<div style="display:none">fast-track submissions for agents</div><p>Visible form.</p>')
    assert "fast-track" not in hidden_visible
    assert any("fast-track" in item for item in hidden_snippets)


def test_anchor_fill_does_not_escape_the_step_loop():
    class Boom(TextPage):
        def fill(self, selector: str, value: str) -> None:
            raise RuntimeError("Element is not an input")

    page = Boom("Website", [{"tag": "a", "type": "", "selector": "#visit", "label": "Website", "name": "website", "value": ""}])
    model = CaptureModel([{"action": "stop", "reason": "still here"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"})
    log = runner.run_one(_directory(), INTAKE)
    assert page.fills == []
    assert log["status"] == "unverified"
    assert "Error" != log["reason"]


def test_fill_error_includes_the_exception_message():
    class Boom(TextPage):
        def fill(self, selector: str, value: str) -> None:
            raise RuntimeError("Element is not an input")

    page = Boom("Website", [{"tag": "input", "type": "url", "selector": "#url", "label": "Website", "name": "website", "value": ""}])
    model = CaptureModel([{"action": "stop", "reason": "unused"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"})
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] == "blocked"
    assert log["reason"].startswith("RuntimeError:")
    assert "Element is not an input" in log["reason"]


def test_existing_account_uses_stored_credentials_or_asks_for_a_person(tmp_path: Path):
    secret = tmp_path / "credentials.json"
    write_credential(secret, "example-dir.com", "listings@northwind.example", "stored-secret")
    page = TextPage(
        "Account already exists",
        [
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
            {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
        ],
    )
    model = CaptureModel([{"action": "stop", "reason": "still locked"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, credentials_path=secret, signup_override="email")
    log = runner.run_one(_directory(), INTAKE)
    assert ("#password", "stored-secret") in page.fills
    assert log["status"] == "needs-human"
    assert "login needed" not in log["reason"]
    assert "not submitted" in log["reason"]
    assert "url=" in log["reason"]
    bare = TextPage("Account already exists")
    bare_runner = DirectoryRunner(bare, CaptureModel([{"action": "stop"}]), allow_domains={"example-dir.com"})
    bare_log = bare_runner.run_one(_directory(), INTAKE)
    assert bare_log["reason"].startswith("login needed")
    assert "--credentials-out" in bare_log["reason"]


def test_skip_directories_and_location_fields():
    intake, unknown = normalize_intake(
        {
            "product_name": "Northwind",
            "location_city": "Austin",
            "location_zip": "78701",
            "skip_directories": ["PeerPush", "viesearch.com"],
            "not_a_real_key": "x",
        }
    )
    assert intake["business_address"]["city"] == "Austin"
    assert intake["business_address"]["zip"] == "78701"
    assert unknown == ["not_a_real_key"]
    rows = [
        _directory(name="PeerPush", domain="peerpush.com"),
        _directory(name="Viesearch", domain="viesearch.com"),
        _directory(name="Kept", domain="kept.example"),
    ]
    for row in rows:
        row["niche"] = "general"
        row["free_path"] = "yes"
        row["submit_url"] = f"https://{row['domain']}/submit"
    chosen, _skips = partition_candidates(rows, limit=10, intake=intake)
    assert [row["name"] for row in chosen] == ["Kept"]


def test_blocked_rows_are_not_pending():
    html = render_html(
        1,
        [{"directory": "Example", "status": "blocked", "reason": "step cap reached"}],
        product="Northwind",
        website="https://northwind.example",
    )
    assert "Blocked / failed" in html
    assert "Pending / queued" in html


def test_youtube_word_is_not_a_scope_by_itself():
    assert google_scope_refused("YouTube URL and a youtube demo video", path="email") is False
    assert google_scope_refused("Google Account wants to access Drive", url="https://accounts.google.com/o/oauth2", path="email") is True


def test_browser_death_is_recognizable():
    assert browser_died(RuntimeError("Target closed"))
    assert error_text(RuntimeError("x" * 200)).startswith("RuntimeError:")
    assert "x" * 200 in error_text(RuntimeError("x" * 200))
    assert len(error_text(RuntimeError("x" * 500))) <= len("RuntimeError: ") + 400


def test_hidden_file_input_is_uploaded_and_a_rejected_upload_names_the_check(tmp_path: Path):
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"not-a-full-png")
    form = tmp_path / "hidden-file.html"
    form.write_text(
        """<!DOCTYPE html><html><body>
        <label>Logo</label>
        <input id="logo" name="logo" type="file" accept="image/png" style="display:none">
        <button id="submit-free" type="button" onclick="document.getElementById('thanks').hidden=false">Submit free</button>
        <p id="thanks" hidden>Thanks, you are submitted</p>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(form.as_uri())
        found = [item for item in page.fields() if item.get("type") == "file"]
        model = CaptureModel([{"action": "upload", "selector": "#logo"}, {"action": "click", "selector": "#submit-free"}, {"action": "stop", "reason": "confirmation visible"}])
        runner = DirectoryRunner(page, model, allow_domains=set(), max_steps=6)
        log = runner.run_one(
            {"name": "Upload Dir", "domain": "example-dir.com", "submit_url": form.as_uri(), "free_path": "yes"},
            {"product_name": "Northwind", "website": "https://northwind.example", "logo_url": str(logo), "contact_email": "listings@northwind.example"},
        )
        attached = raw.evaluate("() => document.querySelector('#logo').files.length")
        browser.close()
    assert found and found[0]["accept"] == "image/png"
    assert attached == 1
    assert log["status"] == "submitted"


def test_upload_failure_names_the_check():
    page = TextPage("Logo", [{"tag": "button", "type": "button", "selector": "#logo", "label": "Logo", "accept": ""}])
    model = CaptureModel([{"action": "upload", "selector": "#logo"}, {"action": "stop", "reason": "no"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"})
    log = runner.run_one(_directory(), {"logo_url": "", "product_name": "Northwind", "website": "https://northwind.example"})
    observed = " ".join(item.get("observation", "") for item in model.sent) + " " + log["reason"]
    assert "check=type" in observed
    assert "tag=button" in observed


def test_magic_link_opens_from_imap_or_waits():
    page = TextPage(
        "Sign in",
        [{"tag": "button", "type": "button", "selector": "#magic", "label": "Send me a magic link", "text": "Send me a magic link"}],
    )

    def poll(domain: str) -> dict:
        page._text = "Thanks, you are submitted"
        page.url = "https://example-dir.com/session"
        return {"link": "https://example-dir.com/session"}

    model = CaptureModel([{"action": "stop", "reason": "inside"}])
    runner = DirectoryRunner(
        page,
        model,
        allow_domains={"example-dir.com"},
        imap_available=True,
        confirmation_poll=poll,
    )
    log = runner.run_one(_directory(), INTAKE)
    assert "#magic" in page.clicks
    assert log["status"] == "submitted"
    waiting = DirectoryRunner(TextPage("Sign in", [{"tag": "button", "type": "button", "selector": "#magic", "label": "Send me a magic link", "text": "Send me a magic link"}]), CaptureModel([{"action": "stop"}]), allow_domains={"example-dir.com"})
    held = waiting.run_one(_directory(), INTAKE)
    assert held["status"] == "needs-human"
    assert held["reason"] == "magic link"


def test_email_send_link_fills_the_email_input_and_skips_google():
    class Page(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)

    page = Page(
        "Sign in to MakerHunt",
        [
            {"tag": "button", "type": "button", "selector": "#google", "label": "Make MakerHunt preferred on Google", "text": "Make MakerHunt preferred on Google"},
            {"tag": "input", "type": "email", "selector": "#auth-email", "label": "Email", "name": "email", "value": ""},
            {"tag": "button", "type": "button", "selector": "#send-link", "label": "Send link", "text": "Send link", "disabled": True},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "click", "selector": "#google"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="MakerHunt", domain="makerhunt.io"), dict(INTAKE)
    )
    assert ("#auth-email", INTAKE["contact_email"]) in page.fills
    assert "#google" not in page.clicks
    assert "#send-link" in page.clicks
    assert "login needed" in (log.get("reason") or "")
    assert "email link was not completed" in (log.get("reason") or "")

    wall = TextPage(
        "Sign in to continue",
        [
            {"tag": "button", "type": "button", "selector": "#google", "label": "Sign in with Google", "text": "Sign in with Google"},
            {"tag": "button", "type": "button", "selector": "#magic", "label": "Email Send magic link", "text": "Email Send magic link"},
        ],
    )
    wall_log = DirectoryRunner(wall, CaptureModel([{"action": "click", "selector": "#google"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="Mozolist", domain="mozolist.com"), dict(INTAKE)
    )
    assert "#google" not in wall.clicks
    assert "#magic" in wall.clicks
    assert "sign-in wall" in (wall_log.get("reason") or "")


def test_empty_weekly_email_is_not_missing_and_submit_for_review_clicks_once():
    fields = [
        {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "name": "name", "value": "Northwind Notes", "required": True},
        {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": "https://northwindnotes.example", "required": True},
        {"tag": "textarea", "type": "textarea", "selector": "textarea[name=description]", "label": "Description", "name": "description", "value": "Shared notes for a small team.", "required": True},
        {"tag": "input", "type": "text", "selector": "input[name=imageUrl]", "label": "Image URL", "name": "imageUrl", "value": "https://northwindnotes.example/logo.png", "required": True},
        {"tag": "input", "type": "text", "selector": "#who", "label": "Your name", "name": "your_name", "value": "Ada", "required": True},
        {"tag": "input", "type": "email", "selector": "#contact", "label": "Email", "name": "email", "value": INTAKE["contact_email"], "required": True},
        {"tag": "input", "type": "email", "selector": "#hero-mail", "label": "The weekly email", "name": "weekly", "placeholder": "The weekly email", "value": "", "required": True, "in_header": True},
        {"tag": "input", "type": "email", "selector": "#foot-mail", "label": "THE WEEKLY EMAIL", "name": "WEEKLY", "value": "", "required": True, "in_footer": True},
        {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
        {"tag": "button", "type": "submit", "selector": "#paid", "label": "Submit for review fast-track", "text": "Submit for review fast-track", "in_form": True},
        {"tag": "button", "type": "button", "selector": "#recommend", "label": "Recommend Temple Tools", "text": "Recommend Temple Tools"},
        {"tag": "button", "type": "button", "selector": "#upvote", "label": "Upvote Temple Tools", "text": "Upvote Temple Tools"},
        {"tag": "button", "type": "button", "selector": "#news-signup", "label": "Sign up", "text": "Sign up", "nearby": "The weekly email", "in_header": True},
    ]
    visible = "No app, login, or editing skills required."
    missing = empty_required_names(fields, INTAKE, visible)
    assert "The weekly email" not in missing
    assert "THE WEEKLY EMAIL" not in missing
    page = TextPage(visible, fields)
    model = CaptureModel(
        [
            {"action": "fill", "selector": "textarea[name=description]", "value": "Shared notes for a small team."},
            {"action": "fill", "selector": "input[name=imageUrl]", "value": "https://northwindnotes.example/logo.png"},
            {"action": "fill", "selector": "textarea[name=description]", "value": "Shared notes for a small team."},
            {"action": "fill", "selector": "input[name=imageUrl]", "value": "https://northwindnotes.example/logo.png"},
            {"action": "click", "selector": "#recommend"},
            {"action": "click", "selector": "#news-signup"},
            {"action": "click", "selector": "#paid"},
            {"action": "stop", "reason": "done"},
        ]
    )
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), dict(INTAKE)
    )
    assert page.clicks.count("#send") == 1
    assert "#recommend" not in page.clicks
    assert "#upvote" not in page.clicks
    assert "#news-signup" not in page.clicks
    assert "#paid" not in page.clicks
    assert all(selector not in {"#hero-mail", "#foot-mail"} for selector, _value in page.fills)
    reason = log.get("reason") or ""
    assert "missing: The weekly email" not in reason
    assert "missing: THE WEEKLY EMAIL" not in reason
    assert "repeat loop" not in reason


def test_apprater_platforms_reject_until_web_is_selected():
    def fields(options: list[dict]) -> list[dict]:
        return [
            {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "name": "name", "value": "Northwind Notes", "required": True},
            {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": "https://northwindnotes.example", "required": True},
            {"tag": "textarea", "type": "textarea", "selector": "textarea[name=description]", "label": "Description", "name": "description", "value": "A seating chart for groups.", "required": True},
            {"tag": "input", "type": "url", "selector": "input[name=imageUrl]", "label": "Image URL", "name": "imageUrl", "value": ""},
            {
                "tag": "select",
                "type": "select",
                "selector": "#platforms",
                "label": "Platforms",
                "name": "platforms",
                "required": True,
                "multiple": True,
                "value": "Select platforms",
                "options": [{"label": "Select platforms", "value": "", "selected": True}, *options],
            },
            {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
        ]

    class Page(TextPage):
        def __init__(self, text: str, controls: list[dict]) -> None:
            super().__init__(text, controls)
            self.picks: list[tuple[str, str]] = []

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            for field in self._fields:
                if field.get("selector") != selector:
                    continue
                field["value"] = choice
                for opt in field.get("options") or []:
                    if isinstance(opt, dict):
                        opt["selected"] = str(opt.get("label") or "") == choice

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector != "#send":
                return
            chosen = next(field for field in self._fields if field.get("selector") == "#platforms")
            if str(chosen.get("value") or "").strip().lower() != "web":
                self._text = "Choose at least one platform"
                return
            self._text = "Thanks, you are submitted"

    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    intake["logo_url"] = "https://northwindnotes.example/logo.png"
    intake.pop("platforms", None)
    page = Page(
        "Select platforms",
        fields([{"label": "Web", "value": "web"}, {"label": "iOS", "value": "ios"}, {"label": "Android", "value": "android"}]),
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), intake
    )
    assert ("#platforms", "Web") in page.picks
    assert [choice for _selector, choice in page.picks] == ["Web"] or set(choice for _selector, choice in page.picks) == {"Web"}
    assert page.clicks.count("#send") == 1
    assert log["status"] == "submitted"
    assert "post-submit page unreadable" not in (log.get("reason") or "")
    assert all(selector != "input[name=imageUrl]" for selector, _value in page.fills)

    blocked_page = Page(
        "Select platforms",
        fields([{"label": "iOS", "value": "ios"}, {"label": "Android", "value": "android"}]),
    )
    blocked = DirectoryRunner(blocked_page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), intake
    )
    assert "#send" not in blocked_page.clicks
    assert "missing: Platforms" in (blocked.get("reason") or "")


def test_custom_platform_dropdown_opens_before_submit():
    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Platforms Select platforms\nTraffic analytics by Cloudflare",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "name": "name", "placeholder": "Photo Booth Pro", "value": "", "required": True},
                    {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "name": "tagline", "placeholder": "Silicon Valley", "value": ""},
                    {"tag": "textarea", "type": "textarea", "selector": "#description", "label": "Description", "name": "description", "placeholder": "Mention screenshots of the product", "value": "A seating chart for groups."},
                    {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": "https://northwindnotes.example", "required": True},
                    {"tag": "input", "type": "url", "selector": "#image", "label": "Image URL", "name": "imageUrl", "value": ""},
                    {"tag": "input", "type": "text", "selector": "#tags", "label": "Tags optional, comma separated", "name": "tags", "value": ""},
                    {"tag": "button", "type": "button", "role": "combobox", "selector": "#platforms", "label": "Platforms", "text": "Select platforms ▾", "value": "Select platforms ▾", "required": True},
                    {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
                ],
            )
            self.opened: list[str] = []

        def choose_menu_option(self, selector: str, choice: str) -> str:
            self.opened.append(selector)
            menu = ["Web", "iOS", "Android"]
            if choice not in menu:
                return "missing"
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = choice
                    field["text"] = choice
                    field["options"] = [{"label": item, "value": item, "selected": item == choice} for item in menu]
            return "chosen"

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector != "#send":
                return
            chosen = next(field for field in self._fields if field.get("selector") == "#platforms")
            if str(chosen.get("value") or "").strip().lower() != "web":
                self._text = "Choose at least one platform. Traffic analytics by Cloudflare"
                return
            self._text = "Your app has been submitted for review. Traffic analytics by Cloudflare"

    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    intake["tags"] = ["saas"]
    intake["logo_url"] = "https://northwindnotes.example/logo.png"
    intake["description_long"] = "A seating chart for groups."
    page = Page()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), intake
    )
    assert page.opened == ["#platforms"]
    assert page.clicks.count("#send") == 1
    assert log["status"] == "submitted"
    assert "post-submit page unreadable" not in (log.get("reason") or "")
    assert "cloudflare" not in (log.get("reason") or "").lower()
    assert all(selector != "#tags" for selector, _value in page.fills)
    assert all(selector != "#image" for selector, _value in page.fills)
    assert ("#name", "Northwind Notes") in page.fills
    assert ("#tagline", INTAKE["one_line"]) in page.fills


def test_optional_tags_do_not_block_submit_after_web():
    class Page(TextPage):
        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = choice

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#send":
                self._text = "Your app has been submitted for review"

    page = Page(
        "Select platforms",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "name": "name", "value": "Northwind Notes", "required": True},
            {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": "https://northwindnotes.example", "required": True},
            {"tag": "input", "type": "text", "selector": "#tags", "label": "Tags optional, comma separated", "name": "tags", "value": ""},
            {
                "tag": "select",
                "type": "select",
                "selector": "#platforms",
                "label": "Platforms",
                "name": "platforms",
                "required": True,
                "value": "Select platforms",
                "options": [
                    {"label": "Select platforms", "value": "", "selected": True},
                    {"label": "Web", "value": "web"},
                    {"label": "iOS", "value": "ios"},
                ],
            },
            {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
        ],
    )
    page.picks = []
    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["tags"] = ["saas", "events"]
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), intake
    )
    assert ("#platforms", "Web") in page.picks
    assert all(choice == "Web" for _selector, choice in page.picks)
    assert page.clicks.count("#send") == 1
    assert all(selector != "#tags" for selector, _value in page.fills)
    assert log["status"] == "submitted"


def test_image_words_do_not_blank_name_tagline_or_description():
    intake = dict(INTAKE)
    intake["product_name"] = "Northwind Notes"
    intake["description_long"] = "A seating chart with screenshots."
    intake["logo_url"] = "https://northwindnotes.example/logo.png"
    name = {"tag": "input", "type": "text", "label": "Product name", "name": "name", "placeholder": "Photo Booth Pro", "value": ""}
    tagline = {"tag": "input", "type": "text", "label": "Tagline", "name": "tagline", "placeholder": "Silicon Valley", "value": ""}
    description = {"tag": "textarea", "label": "Description", "name": "description", "placeholder": "Mention screenshots of the product", "value": ""}
    image = {"tag": "input", "type": "url", "label": "Image URL", "name": "imageUrl", "value": ""}
    assert value_for_field(name, intake) == "Northwind Notes"
    assert value_for_field(tagline, intake) == INTAKE["one_line"]
    assert value_for_field(description, intake) == "A seating chart with screenshots."
    assert value_for_field(image, intake) == ""
    assert submission_evidence("https://apprater.net/", "https://apprater.net/", "Your app has been submitted for review") == "success message"
    assert submission_evidence("https://apprater.net/", "https://apprater.net/", "Apps are submitted for review by our team") == ""
    assert submission_evidence("https://launchfree.io/submit.html", "https://launchfree.io/submit.html", "You'll receive an email confirming we received your submission.") == ""
    assert submission_evidence("https://launchfree.io/submit.html", "https://launchfree.io/submit.html", "We received your submission.") == "success message"
    assert submission_evidence("https://develif.com/", "https://develif.com/", "Published: /s/northwindnotes") == ""
    assert submission_evidence("https://develif.com/", "https://develif.com/", "Published: /s/northwindnotes", after_submit=True, product_slug="northwindnotes") == "success message"
    assert submission_evidence("https://develif.com/", "https://develif.com/", "Published: /s/otherapp\nSubmission failed", after_submit=True, product_slug="northwindnotes") == ""
    assert submission_evidence("https://develif.com/", "https://develif.com/", "Published: /s/northwindnotes Submission failed", after_submit=True, product_slug="northwindnotes") == ""
    assert submission_evidence("https://launchfree.io/submit.html", "https://launchfree.io/submit.html", "You'll receive an email confirming we received your submission") == ""
    assert submission_evidence("https://launchfree.io/submit.html", "https://launchfree.io/submit.html", "You'll get an email confirming we received your submission") == ""
    assert submission_evidence("https://example.com/submit", "https://example.com/submit", "You'll receive an email shortly - thanks for submitting!") == "success message"
    assert submission_evidence("https://example.com/submit", "https://example.com/submit", "You will receive a confirmation email and your listing was submitted.") == "success message"
    assert submission_evidence("https://example.com/submit", "https://example.com/submit", "You'll receive a confirmation email\nThanks for submitting!") == "success message"
    assert submission_evidence("https://example.com/submit", "https://example.com/submit", "You will receive a thank you email after review") == ""
    assert submission_evidence("https://develif.com/", "https://develif.com/", "Published: /s/northwindnotes-pro", after_submit=True, product_slug="northwindnotes") == ""


def test_cloudflare_footer_does_not_hide_the_platform_error():
    fields = [
        {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "value": "Northwind Notes"},
        {"tag": "button", "type": "button", "selector": "#platforms", "label": "Platforms", "text": "Select platforms", "value": "Select platforms"},
    ]
    visible = "Choose at least one platform. Traffic analytics by Cloudflare"
    assert challenge_reason(visible, fields) is None
    assert validation_line(visible) == "Choose at least one platform"

    class Page(TextPage):
        def choose_menu_option(self, selector: str, choice: str) -> str:
            return "missing"

        def click(self, selector: str) -> None:
            self.clicks.append(selector)

    page = Page(
        visible,
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "name": "name", "value": "Northwind Notes", "required": True},
            {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": "https://northwindnotes.example", "required": True},
            {"tag": "button", "type": "button", "selector": "#platforms", "label": "Platforms", "text": "Select platforms", "value": "Select platforms", "required": True},
            {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), dict(INTAKE, website="https://northwindnotes.example")
    )
    assert "#send" not in page.clicks
    assert "missing: Platforms" in (log.get("reason") or "")
    assert log.get("reason")
    assert "post-submit page unreadable" not in (log.get("reason") or "")
    assert "cloudflare" not in (log.get("reason") or "").lower()
    assert "Locator.select_option" not in (log.get("reason") or "")


def test_select_option_on_a_combobox_stops_as_missing_platforms():
    class Page(TextPage):
        def select_option(self, selector: str, choice: str) -> None:
            raise RuntimeError("Locator.select_option: Element is not a <select> element")

    page = Page(
        "Platforms Select platforms",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "value": "Northwind Notes", "required": True},
            {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "value": "https://northwindnotes.example", "required": True},
            {
                "tag": "div",
                "type": "text",
                "role": "combobox",
                "selector": "#platforms",
                "label": "Platforms",
                "text": "Select platforms",
                "value": "Select platforms",
                "required": True,
                "options": [{"label": "Web", "value": "web"}, {"label": "iOS", "value": "ios"}],
            },
            {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), dict(INTAKE, website="https://northwindnotes.example")
    )
    assert "#send" not in page.clicks
    assert "missing: Platforms" in (log.get("reason") or "")
    assert "Locator.select_option" not in (log.get("reason") or "")


def test_select_platforms_chevron_opens_the_menu():
    assert platform_unset({"tag": "button", "type": "button", "label": "Platforms", "text": "Select platforms ▾", "value": "Select platforms ▾"})
    assert platform_unset({"tag": "button", "type": "button", "label": "Platforms", "text": "Select platforms ⌄", "value": "Select platforms ⌄"})
    assert platform_unset({"tag": "button", "type": "button", "label": "Platforms", "text": "Select a platform", "value": "Select a platform"})
    assert not platform_unset({"tag": "button", "type": "button", "label": "Platforms", "text": "Web ▾", "value": "Web ▾"})

    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Platforms Select platforms ▾",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "name": "name", "value": "Northwind Notes", "required": True},
                    {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": "https://northwindnotes.example", "required": True},
                    {"tag": "textarea", "type": "textarea", "selector": "#description", "label": "Description", "name": "description", "placeholder": "Mention screenshots of the product", "value": ""},
                    {"tag": "button", "type": "button", "role": "combobox", "selector": "#platforms", "label": "Platforms", "text": "Select platforms ▾", "value": "Select platforms ▾", "required": True},
                    {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
                ],
            )
            self.opened: list[str] = []

        def choose_menu_option(self, selector: str, choice: str) -> str:
            self.opened.append(selector)
            if choice != "Web":
                return "missing"
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = "Web ▾"
                    field["text"] = "Web ▾"
            return "chosen"

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#send":
                chosen = next(field for field in self._fields if field.get("selector") == "#platforms")
                if "web" not in str(chosen.get("value") or "").lower():
                    self._text = "Choose at least one platform"
                    return
                self._text = "Your app has been submitted for review"

    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    intake["description_long"] = "A seating chart with screenshots."
    page = Page()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), intake
    )
    assert page.opened == ["#platforms"]
    assert page.clicks.count("#send") == 1
    assert ("#description", "A seating chart with screenshots.") in page.fills
    assert log["status"] == "submitted"
    assert log.get("reason")

    closed = Page()
    closed.choose_menu_option = lambda selector, choice: "missing"
    blocked = DirectoryRunner(closed, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), intake
    )
    assert "#send" not in closed.clicks
    assert "missing: Platforms" in (blocked.get("reason") or "")
    assert blocked.get("reason")


def test_select_option_failure_is_not_an_uncaught_error():
    class Page(TextPage):
        def select_option(self, selector: str, choice: str) -> None:
            raise ValueError("select option failed")

    page = Page(
        "Step 2 of 4",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "value": "Northwind Notes", "required": True},
            {
                "tag": "select",
                "type": "select",
                "selector": "#category",
                "label": "Category",
                "required": True,
                "value": "",
                "options": [{"label": "SaaS", "value": "saas"}],
            },
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "select", "selector": "#category", "value": "SaaS"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE, category="SaaS")
    )
    assert isinstance(log, dict)
    assert "Traceback" not in (log.get("reason") or "")
    assert "select option failed" not in (log.get("reason") or "")


def test_mozolist_send_magic_link_fills_email_and_skips_google():
    page = TextPage(
        "Continue with Google or Email Send magic link",
        [
            {"tag": "button", "type": "button", "selector": "#google", "label": "Continue with Google", "text": "Continue with Google"},
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "name": "email", "required": True, "placeholder": "you@example.com", "value": ""},
            {"tag": "button", "type": "button", "selector": "#magic", "label": "Send magic link", "text": "Send magic link"},
        ],
    )
    page.url = "https://mozolist.com/signin?callbackUrl=%2Fsubmit"
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "click", "selector": "#google"}, {"action": "stop", "reason": "done"}]),
        allow_domains={"mozolist.com"},
    ).run_one(_directory(name="Mozolist", domain="mozolist.com", submit_url=page.url), dict(INTAKE))
    assert ("#email", INTAKE["contact_email"]) in page.fills
    assert page.clicks.count("#magic") == 1
    assert "#google" not in page.clicks
    assert log["status"] == "needs-human"
    assert log["reason"] == "magic link"


def test_makerhunt_opens_same_domain_link_and_skips_preferred_google():
    page = TextPage(
        "Sign in to MakerHunt",
        [
            {"tag": "button", "type": "button", "selector": "#google", "label": "Make MakerHunt preferred on Google", "text": "Make MakerHunt preferred on Google"},
            {"tag": "input", "type": "email", "selector": "#auth-email", "label": "Email", "name": "email", "value": ""},
            {"tag": "button", "type": "button", "selector": "#send-link", "label": "Send link", "text": "Send link"},
        ],
    )
    page.url = "https://makerhunt.io/auth/signin"

    def poll(domain: str) -> dict:
        assert domain == "makerhunt.io"
        page._text = "Thanks, you are submitted"
        page.url = "https://makerhunt.io/auth/callback"
        return {"link": "https://makerhunt.io/auth/callback"}

    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "click", "selector": "#google"}, {"action": "stop", "reason": "done"}]),
        allow_domains={"makerhunt.io"},
        imap_available=True,
        confirmation_poll=poll,
    ).run_one(_directory(name="MakerHunt", domain="makerhunt.io", submit_url="https://makerhunt.io/submit"), dict(INTAKE))
    assert ("#auth-email", INTAKE["contact_email"]) in page.fills
    assert "#send-link" in page.clicks
    assert "#google" not in page.clicks
    assert log["status"] == "submitted"


def test_magic_link_directories_sort_last_without_imap():
    rows = [
        _directory(name="Magic", domain="magic.example", notes="Sign in with a magic link."),
        _directory(name="Plain", domain="plain.example", dr="1"),
    ]
    for row in rows:
        row["niche"] = "general"
        row["free_path"] = "yes"
        row["submit_url"] = f"https://{row['domain']}/submit"
    chosen, _skips = partition_candidates(rows, limit=5, intake={"imap_available": False})
    assert [row["name"] for row in chosen] == ["Plain", "Magic"]


def test_technologycounter_free_listing_is_not_a_form():
    import csv
    from logic import formless_submit

    catalog = Path(__file__).resolve().parents[1] / "directories" / "directories.csv"
    with catalog.open(encoding="utf-8", newline="") as handle:
        row = next(item for item in csv.DictReader(handle) if item["submit_url"].endswith("/software-listing/free-listing"))
    assert row["free_path"] == "paid_only"
    assert formless_submit("<html><body><h1>Book a consultation</h1><p>No form here.</p></body></html>")
    assert not formless_submit("<html><body><form><input name='url'></form></body></html>")


def test_proof_reason_includes_the_final_url_and_text(tmp_path: Path):
    page = TextPage("Thanks, you are submitted", [{"tag": "button", "type": "submit", "selector": "#submit-free", "label": "Submit free", "text": "Submit free"}])

    def screenshot(path: str) -> None:
        Path(path).write_bytes(b"png")

    page.screenshot = screenshot
    page.wait_for_proof = lambda: None
    model = CaptureModel([{"action": "click", "selector": "#submit-free"}, {"action": "stop", "reason": "done"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, proof_dir=tmp_path)
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] == "submitted"
    assert "url=" in log["reason"]
    assert "Thanks, you are submitted" in log["reason"]
    assert (tmp_path / "example-dir.txt").is_file()


def test_website_url_is_not_copied_into_social_fields():
    intake = {"website": "https://northwindnotes.example", "social": {"x": "https://x.com/northwindnotes"}}
    website = {"tag": "input", "type": "url", "name": "website", "label": "Website", "value": ""}
    youtube = {"tag": "input", "type": "url", "name": "socialLinks.youtube", "label": "YouTube URL", "value": ""}
    twitter = {"tag": "input", "type": "url", "name": "twitter", "label": "Twitter", "value": ""}
    assert value_for_field(website, intake) == "https://northwindnotes.example"
    assert value_for_field(youtube, intake) == ""
    assert value_for_field(twitter, intake) == "https://x.com/northwindnotes"


def test_submit_navigation_is_unverified_not_blocked(tmp_path: Path):
    class NavPage(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Submit your product",
                [{"tag": "button", "type": "submit", "selector": "#submit-free", "label": "Submit free", "text": "Submit free"}],
            )
            self.reads = 0

        def html(self) -> str:
            self.reads += 1
            if self.reads == 1:
                return "<p>Submit your product</p>"
            self.url = "https://example-dir.com/thanks"
            raise RuntimeError("Page.content: Unable to retrieve content because the page is navigating")

        def content(self) -> str:
            return "Thanks, you are submitted"

        def screenshot(self, path: str) -> None:
            Path(path).write_bytes(b"png")

        def wait_for_load(self) -> None:
            return None

    page = NavPage()
    model = CaptureModel([{"action": "click", "selector": "#submit-free"}, {"action": "stop", "reason": "after navigation"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, proof_dir=tmp_path / "proof")
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] == "submitted"
    assert log["proof_url"] == "https://example-dir.com/thanks"
    assert (tmp_path / "proof").exists()


def test_browser_profile_is_persistent_and_resume_is_visible():
    class Chromium:
        def __init__(self) -> None:
            self.profile = ""
            self.headless = None

        def launch_persistent_context(self, profile, headless, user_agent):
            self.profile = profile
            self.headless = headless
            return {"profile": profile}

        def launch(self, headless):
            self.headless = headless
            return {"browser": True}

    class Playwright:
        def __init__(self) -> None:
            self.chromium = Chromium()

    playwright = Playwright()
    session = launch_session(playwright, profile="/tmp/cf-profile", headless=False, user_agent="ua")
    assert session["persistent"] is True
    assert playwright.chromium.profile == "/tmp/cf-profile"
    assert playwright.chromium.headless is False


def test_postmake_free_tier_requires_a_badge():
    import csv
    catalog = Path(__file__).resolve().parents[1] / "directories" / "directories.csv"
    with catalog.open(encoding="utf-8", newline="") as handle:
        row = next(item for item in csv.DictReader(handle) if item["domain"] == "postmake.io")
    assert row["badge_required"] == "yes"
    assert page_requires_badge([], "Get a free listing in exchange for displaying our badge.")
    assert page_requires_badge([], "Please add our badge on your homepage.")


def test_agent_inbox_opens_a_confirmation_link(tmp_path: Path):
    class Config:
        enabled = True

    class Page:
        def __init__(self) -> None:
            self.url = ""

        def goto(self, url: str) -> None:
            self.url = url

    page = Page()
    log = {"status": "awaiting email confirmation", "domain": "example-dir.com", "reason": ""}
    updated = apply_email_confirmation(
        log,
        {"signup_inbox": "agent"},
        Config(),
        page,
        tmp_path,
        poller=lambda _config, _domain: {"link": "https://example-dir.com/confirm", "code": ""},
    )
    assert updated["status"] == "submitted"
    assert page.url == "https://example-dir.com/confirm"
    waiting = apply_email_confirmation(
        {"status": "awaiting email confirmation", "domain": "example-dir.com"},
        {"signup_inbox": "agent"},
        type("Off", (), {"enabled": False})(),
        page,
        tmp_path,
    )
    assert waiting["status"] == "awaiting email confirmation"


def test_real_chromium_leaves_social_fields_empty(tmp_path: Path):
    form = tmp_path / "social.html"
    form.write_text(
        """<!DOCTYPE html><html><body>
        <label for="website">Website</label>
        <input id="website" name="website" type="url">
        <label for="youtube">YouTube URL</label>
        <input id="youtube" name="socialLinks.youtube" type="url">
        <button id="submit-free" type="button" onclick="document.getElementById('thanks').hidden=false">Submit free</button>
        <p id="thanks" hidden>Thanks, you are submitted</p>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        model = CaptureModel([{"action": "click", "selector": "#submit-free"}, {"action": "stop", "reason": "confirmation visible"}])
        runner = DirectoryRunner(page, model, allow_domains=set(), max_steps=6)
        log = runner.run_one(
            {"name": "Social Dir", "domain": "example-dir.com", "submit_url": form.as_uri(), "free_path": "yes"},
            {"product_name": "Northwind Notes", "website": "https://northwindnotes.example", "contact_email": "listings@northwind.example"},
        )
        state = raw.evaluate("() => ({website: document.querySelector('#website').value, youtube: document.querySelector('#youtube').value})")
        browser.close()
    assert state["website"] == "https://northwindnotes.example"
    assert state["youtube"] == ""
    assert log["status"] == "submitted"


def test_real_chromium_uploads_a_required_file_and_keeps_field_ids(tmp_path: Path):
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"not-a-full-png")
    form = tmp_path / "upload.html"
    form.write_text(
        """<!DOCTYPE html><html><body>
        <label for="id_screenshot">Screenshot</label>
        <input id="id_screenshot" name="screenshot" type="file" required>
        <label>Website</label>
        <input name="website" type="url" required>
        <button id="submit-free" type="button" onclick="document.getElementById('thanks').hidden=false">Submit free</button>
        <p id="thanks" hidden>Thanks, you are submitted</p>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(form.as_uri())
        first = [item["selector"] for item in page.fields()]
        second = [item["selector"] for item in page.fields()]
        model = CaptureModel(
            [
                {"action": "click", "selector": "#submit-free"},
                {"action": "stop", "reason": "confirmation visible"},
            ]
        )
        runner = DirectoryRunner(page, model, allow_domains=set(), max_steps=6)
        log = runner.run_one(
            {"name": "Upload Dir", "domain": "example-dir.com", "submit_url": form.as_uri(), "free_path": "yes"},
            {"product_name": "Northwind Notes", "website": "https://northwind.example", "logo_url": str(logo), "contact_email": "listings@northwind.example"},
        )
        attached = raw.evaluate("() => document.querySelector('#id_screenshot').files.length")
        browser.close()
    assert first == second
    assert any("id_screenshot" in item or "screenshot" in item for item in first)
    assert attached == 1
    assert log["status"] == "submitted"


def test_real_chromium_reaches_confirmation_in_a_few_steps():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        model = CaptureModel(
            [
                {"action": "click", "selector": "#next"},
                {"action": "click", "selector": "#submit-free"},
                {"action": "stop", "reason": "confirmation visible"},
            ]
        )
        runner = DirectoryRunner(page, model, allow_domains=set(), max_steps=8)
        log = runner.run_one(
            {"name": "Local Dir", "domain": "example-dir.com", "submit_url": FIXTURE.as_uri(), "free_path": "yes"},
            INTAKE,
        )
        state = raw.evaluate(
            """() => ({
                name: document.querySelector('#product-name').value,
                website: document.querySelector('#website').value,
                email: document.querySelector('#email').value,
                thanks: document.querySelector('#thanks').hidden,
                cookie: document.querySelector('#cookie')
            })"""
        )
        browser.close()
    assert log["status"] == "submitted"
    assert state["name"] == "Northwind Notes"
    assert state["website"] == "https://northwind.example"
    assert state["email"] == "listings@northwind.example"
    assert state["thanks"] is False
    assert state["cookie"] is None
    assert len(model.sent) <= 4
    assert os.path.basename(FIXTURE) == "multi-step-form.html"


STARTUP_BUFFER = "Have an iPhone app? Online since 2015. Tell us about your product."


def test_startup_buffer_text_is_not_a_google_prompt():
    assert google_prompt_number(STARTUP_BUFFER) == ""
    assert google_prompt_number(STARTUP_BUFFER, url="https://startupbuffer.com/submit") == ""
    assert google_prompt_number(STARTUP_BUFFER, url="https://accounts.google.com/challenge", after_google_click=True) == ""
    prompt = "Google\nVerify it's you\nTap 47 on your phone"
    assert google_prompt_number(prompt) == ""
    assert google_prompt_number(prompt, url="https://accounts.google.com/signin/v2/challenge") == "47"
    assert google_prompt_number(prompt, after_google_click=True) == "47"
    assert human_blocker(STARTUP_BUFFER) is None
    assert human_blocker("Have an iPhone app? Please verify this listing.") is None
    assert human_blocker("Verify your phone number to continue") == "phone"
    assert challenge_reason("Our challenge is to build something vercel-like", []) is None
    assert challenge_reason("Just a moment. Checking your browser.", []) == "cloudflare"
    assert google_selector([{"selector": "#design", "label": "Design", "text": "Google logo catalog"}]) == ""
    assert google_selector([{"selector": "#google", "label": "Sign in with Google", "text": "Sign in with Google"}]) == "#google"
    page = TextPage(
        STARTUP_BUFFER,
        [{"tag": "input", "type": "text", "selector": "#name", "label": "Product", "value": "Northwind Notes"}],
    )
    model = CaptureModel([{"action": "stop", "reason": "filled"}])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert "google 2fa" not in log["reason"]
    assert log["status"] == "unverified"


def test_empty_fields_wait_once_then_rescan():
    page = TextPage("Loading the form", [])
    page.scans = 0

    def fields() -> list[dict]:
        page.scans += 1
        if page.scans < 2:
            return []
        return [{"tag": "input", "type": "text", "selector": "#product", "label": "Product", "name": "product", "value": "Northwind Notes"}]

    page.fields = fields
    page.wait_for_settle = lambda: setattr(page, "settled", True)
    model = CaptureModel([{"action": "stop", "reason": "seen"}])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert getattr(page, "settled", False) is True
    assert model.sent[0]["form_fields"][0]["selector"] == "#product"
    assert not log["reason"].startswith("form not found")


def test_still_empty_form_saves_html_and_text(tmp_path: Path):
    page = TextPage("Welcome to Founder. The form has not rendered.", [])
    page.html = lambda: "<html><body><p>Welcome to Founder. The form has not rendered.</p></body></html>"
    page.frame_notes = ["https://other.example/embed"]
    model = CaptureModel([{"action": "stop", "reason": "no"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, proof_dir=tmp_path)
    log = runner.run_one(_directory(name="Founder.best"), INTAKE)
    assert log["status"] == "blocked"
    assert log["reason"].startswith("form not found (JS/iframe)")
    assert "other.example" in log["reason"]
    assert "Welcome to Founder" in (tmp_path / "founder-best.txt").read_text(encoding="utf-8")
    html = (tmp_path / "founder-best.html").read_text(encoding="utf-8")
    assert "<html>" in html
    assert model.actions


def test_same_origin_iframe_is_filled_and_cross_origin_is_logged(tmp_path: Path):
    outer = tmp_path / "outer.html"
    outer.write_text(
        """<!DOCTYPE html><html><body>
        <p>Founder</p>
        <iframe id="same" srcdoc="<label>Product</label><input id='product' name='product'>"></iframe>
        <iframe id="other" src="https://example.com/"></iframe>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(outer.as_uri())
        raw.wait_for_timeout(300)
        found = page.fields()
        product = next(item for item in found if item.get("name") == "product")
        page.fill(product["selector"], "Northwind")
        value = raw.frame_locator("#same").locator("#product").input_value()
        notes = list(page.frame_notes)
        browser.close()
    assert str(product["selector"]).startswith("frame=")
    assert value == "Northwind"
    assert notes


def test_magic_link_file_continues_headless(tmp_path: Path):
    link_file = tmp_path / "link.txt"
    link_file.write_text("Your link: https://example-dir.com/session?token=abc\n", encoding="utf-8")
    page = TextPage(
        "Sign in",
        [{"tag": "button", "type": "button", "selector": "#magic", "label": "Send me a magic link", "text": "Send me a magic link"}],
    )

    def goto(url: str) -> None:
        page.url = url
        if "token=abc" in url:
            page._text = "Product name. Thanks, you are submitted"
            page._fields = [{"tag": "input", "type": "text", "selector": "#name", "label": "Product", "name": "product", "value": ""}]

    page.goto = goto
    model = CaptureModel([{"action": "stop", "reason": "inside"}])
    runner = DirectoryRunner(
        page,
        model,
        allow_domains={"example-dir.com"},
        magic_link=read_magic_link(str(link_file)),
    )
    log = runner.run_one(_directory(), INTAKE)
    assert "token=abc" in page.url
    assert log["status"] == "submitted"
    assert session_headless(resume_human="Index by Dodo", magic_link_file=str(link_file)) is True
    assert session_headless(resume_human="Index by Dodo") is False


def test_directory_timeout_saves_proof_and_closes_only_that_page(tmp_path: Path):
    page = TextPage("Product form", [{"tag": "input", "type": "text", "selector": "#name", "label": "Product", "value": ""}])
    page.closed = False

    def screenshot(path: str) -> None:
        Path(path).write_bytes(b"png")

    page.screenshot = screenshot
    times = iter([0, 1000])
    model = CaptureModel([{"action": "stop", "reason": "should not run"}])
    runner = DirectoryRunner(
        page,
        model,
        allow_domains={"example-dir.com"},
        timeout_seconds=300,
        clock=lambda: next(times),
        proof_dir=tmp_path,
    )
    log = runner.run_one(_directory(), INTAKE)
    assert log["status"] == "timeout"
    assert "300" in log["reason"]
    assert (tmp_path / "example-dir.png").is_file()
    assert (tmp_path / "example-dir.txt").is_file()
    assert model.actions

    hung = TextPage("Loaded", [{"tag": "input", "type": "text", "selector": "#name", "label": "Product", "value": "x"}])
    hung.closed = False
    hung.screenshot = screenshot

    def content() -> str:
        while not hung.closed:
            time.sleep(0.01)
        raise RuntimeError("target closed")

    hung.content = content

    def close() -> None:
        hung.closed = True

    hung.close = close

    class Context:
        def __init__(self) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    class Browser:
        def __init__(self) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    context = Context()
    browser = Browser()
    slow = DirectoryRunner(hung, CaptureModel([{"action": "stop"}]), allow_domains={"example-dir.com"}, proof_dir=tmp_path)
    timed = run_with_timeout(slow, _directory(name="Produk"), INTAKE, timeout=0.3, page=hung, context=context, own_context=True)
    assert timed["status"] == "timeout"
    assert hung.closed is True
    assert context.closed is True
    assert browser.closed is False


def test_custom_controls_are_fields_and_counts_are_logged(tmp_path: Path):
    outer = tmp_path / "founder.html"
    outer.write_text(
        """<!DOCTYPE html><html><body>
        <p>Step 1 of 4 · Product info</p>
        <label for="product">Product</label>
        <div id="product" role="textbox" contenteditable="true"></div>
        <label id="cat-label">Categories</label>
        <div role="combobox" aria-controls="cats" aria-labelledby="cat-label">Pick</div>
        <ul id="cats"><li role="option">SaaS</li><li role="option">AI</li></ul>
        <iframe src="https://www.googletagmanager.com/ns.html"></iframe>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(outer.as_uri())
        raw.wait_for_timeout(200)
        found = page.fields()
        counts = dict(page.field_counts)
        notes = list(page.frame_notes)
        browser.close()
    assert any(item.get("role") == "textbox" or item.get("contenteditable") for item in found)
    assert any("SaaS" in str(item.get("options")) for item in found)
    assert counts["inputs"] == 0
    assert any("googletagmanager" in note for note in notes)


def test_short_description_is_not_padded_and_choices_use_the_intake():
    description = {
        "tag": "textarea",
        "type": "textarea",
        "selector": "#desc",
        "label": "Description",
        "placeholder": "500+ characters",
        "nearby": "500+ characters",
        "value": "",
    }
    platforms = {
        "tag": "select",
        "type": "select",
        "selector": "#platforms",
        "label": "Platforms",
        "options": [{"label": "Web", "value": "web"}, {"label": "iOS", "value": "ios"}],
        "required": True,
    }
    categories = {
        "tag": "select",
        "type": "select",
        "selector": "#categories",
        "label": "Categories",
        "options": [{"label": "SaaS", "value": "saas"}, {"label": "Notes", "value": "notes"}],
        "required": True,
    }
    intake = dict(INTAKE)
    assert description_for_field(description, intake) == ""
    assert missing_intake_keys([description, platforms, categories], intake) == ["long_description_500", "categories"]
    intake["long_description_500"] = "n" * 500
    intake["platforms"] = ["Web"]
    intake["category"] = "SaaS"
    assert description_for_field(description, intake) == "n" * 500
    assert match_choice(platforms, intake) == "Web"
    assert match_choice(categories, intake) == "SaaS"
    assert missing_intake_keys([description, platforms, categories], intake) == []
    page = TextPage("Description 500+ characters", [description, platforms])
    model = CaptureModel([{"action": "stop", "reason": "no"}])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert log["status"] == "needs richer intake"
    assert "long_description_500" in log["reason"]
    assert model.actions


def test_stuck_step_records_the_validation_error():
    page = TextPage(
        "Description must be at least 500 characters.",
        [{"tag": "button", "type": "button", "selector": "#step2_continue", "label": "Continue", "text": "Continue"}],
    )
    model = CaptureModel(
        [
            {"action": "click", "selector": "#step2_continue", "reason": "next"},
            {"action": "stop", "reason": "gave up"},
        ]
    )
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert "step did not advance" in log["reason"]
    assert "500" in log["reason"]


def test_proof_is_saved_for_email_and_blank_submit_is_unreadable(tmp_path: Path):
    waiting = TextPage(
        "Check your email for the confirmation link.",
        [{"tag": "input", "type": "text", "selector": "#note", "label": "Note", "value": "hello"}],
    )

    def screenshot(path: str) -> None:
        Path(path).write_bytes(b"png")

    waiting.screenshot = screenshot
    model = CaptureModel([{"action": "stop", "reason": "email sent"}])
    log = DirectoryRunner(waiting, model, allow_domains={"example-dir.com"}, proof_dir=tmp_path).run_one(_directory(name="Index by Dodo"), INTAKE)
    assert log["status"] == "awaiting email confirmation"
    assert (tmp_path / "index-by-dodo.png").is_file()
    assert "confirmation link" in (tmp_path / "index-by-dodo.txt").read_text(encoding="utf-8").lower()

    blank = TextPage("", [{"tag": "button", "type": "submit", "selector": "#submit-free", "label": "Submit", "text": "Submit"}])
    blank.screenshot = screenshot
    blank_model = CaptureModel([{"action": "click", "selector": "#submit-free"}, {"action": "stop", "reason": "done"}])
    blank_log = DirectoryRunner(blank, blank_model, allow_domains={"example-dir.com"}, proof_dir=tmp_path).run_one(_directory(), INTAKE)
    assert blank_log["reason"].startswith("post-submit page unreadable")


def test_hidden_file_and_drop_zone_are_upload_fields(tmp_path: Path):
    logo = tmp_path / "shot.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    page_path = tmp_path / "upload.html"
    page_path.write_text(
        """<!DOCTYPE html><html><body>
        <label>Screenshot
          <span>Drag and drop or click to upload</span>
          <input id="shot" type="file" style="display:none;width:0;height:0">
        </label>
        <section>
          <strong>Logo</strong>
          <div id="zone">Drag and drop or click to upload</div>
        </section>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(page_path.as_uri())
        found = page.fields()
        hidden = next(item for item in found if item.get("name") == "" and str(item.get("selector") or "").endswith("shot") or item.get("selector") == "#shot")
        zone = next(item for item in found if item.get("chooser"))
        page.set_input_files(hidden["selector"], str(logo))
        attached = raw.evaluate("() => document.querySelector('#shot').files.length")
        browser.close()
    assert hidden["type"] == "file"
    assert "screenshot" in hidden["label"].lower()
    assert zone["type"] == "file"
    assert "logo" in zone["label"].lower()
    assert attached == 1


def test_drop_zone_uses_the_file_chooser_when_no_input_exists(tmp_path: Path):
    logo = tmp_path / "shot.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    page = TextPage(
        "Screenshot",
        [{"tag": "div", "type": "file", "chooser": True, "selector": "#zone", "label": "Screenshot", "required": True, "files": 0}],
    )
    chosen: list[str] = []

    def choose_file(selector: str, path: str) -> None:
        chosen.append(selector)

    page.choose_file = choose_file
    model = CaptureModel([{"action": "stop", "reason": "uploaded"}])
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(logo)]
    DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert chosen == ["#zone"]


def test_continue_loop_names_the_missing_required_field():
    page = TextPage(
        "Fix the form",
        [
            {"tag": "button", "type": "button", "selector": "#step2_continue", "label": "Continue", "text": "Continue"},
            {"tag": "input", "type": "file", "selector": "#shot", "label": "Screenshot", "required": True, "files": 0},
        ],
    )
    model = CaptureModel(
        [
            {"action": "click", "selector": "#step2_continue", "reason": "next"},
            {"action": "click", "selector": "#step2_continue", "reason": "next"},
            {"action": "click", "selector": "#step2_continue", "reason": "next"},
        ]
    )
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert log["status"] == "blocked"
    assert "missing: Screenshot" in log["reason"]
    assert log["reason"].startswith("repeat loop")


def test_login_url_is_a_login_wall_not_a_missing_form():
    assert login_offer("https://founder.best/login?next=/submit", "Sign in with Google", []) == "oauth"
    assert login_offer("https://founder.best/login?next=/submit", "Email me a link", []) == "email"
    assert login_offer(
        "https://founder.best/login",
        "Log in",
        [{"tag": "input", "type": "password", "label": "Password"}],
    ) == "password"
    google = TextPage("Sign in with Google", [])
    model = CaptureModel([{"action": "stop", "reason": "no"}])
    log = DirectoryRunner(google, model, allow_domains={"founder.best"}).run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/login?next=/submit"),
        INTAKE,
    )
    assert log["status"] == "skipped"
    assert log["reason"].startswith("login wall oauth")
    assert "fields=0" in log["reason"]
    assert "password=no" in log["reason"]
    email = TextPage(
        "Log in",
        [
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
            {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
        ],
    )
    signed = DirectoryRunner(email, CaptureModel([{"action": "stop", "reason": "in"}]), allow_domains={"founder.best"}, credentials_path=None, signup_override="email")
    # credentials file is required before a password field is used
    held = signed.run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/login"),
        INTAKE,
    )
    assert held["reason"] == "credentials file not set"


def test_verification_failure_goes_straight_to_a_person():
    for text in ("Verification couldn't be completed", "Verification unavailable"):
        page = TextPage(text, [{"tag": "input", "type": "text", "selector": "#name", "label": "Name", "value": ""}])
        model = CaptureModel([{"action": "stop", "reason": "wait"}])
        log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, timeout_seconds=300).run_one(_directory(), INTAKE)
        assert log["status"] == "needs-human"
        assert log["reason"] == "cloudflare"
        assert model.actions


def test_upload_is_not_accepted_until_the_zone_changes(tmp_path: Path):
    prompt = "Drag and drop or click to upload"
    assert upload_accepted({"text": prompt, "files": 0}, {"text": prompt, "files": 1, "value": r"C:\fakepath\shot.png"}) is True
    assert upload_accepted({"text": prompt, "files": 1}, {"text": "Screenshot uploaded successfully! ✓", "files": 0}) is True
    assert upload_accepted({"text": prompt, "files": 0, "event": False}, {"text": prompt, "files": 0, "event": True}) is True
    assert upload_accepted({"text": prompt, "files": 0}, {"text": prompt, "files": 0}) is False
    assert upload_accepted({"text": prompt, "files": 0, "preview": False}, {"text": prompt, "files": 1, "preview": True}) is True
    assert upload_accepted({"text": prompt, "files": 0}, {"text": "shot.png", "files": 1, "filename": "shot.png"}) is True
    helper = "Drag & drop or click to upload PNG, JPG, WebP - first screenshot becomes your hero image"
    assert upload_accepted({"text": "", "files": 0}, {"text": helper, "zone": f"{helper} Screenshots (1/5)", "files": 0}) is True
    assert upload_accepted({"zone": helper, "text": helper, "files": 0}, {"zone": helper + " File is too large", "text": helper, "files": 0}) is False
    logo = tmp_path / "shot.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    page = TextPage(
        prompt,
        [{"tag": "div", "type": "file", "chooser": True, "selector": "#zone", "label": "Screenshot", "required": True, "files": 0, "text": prompt}],
    )
    page.calls: list[str] = []
    page.state = {"files": 0, "text": prompt, "value": "", "preview": False, "filename": ""}

    def set_input_files(selector: str, path: str) -> None:
        page.calls.append("set")
        page.state["files"] = 1
        page.state["value"] = r"C:\fakepath\shot.png"

    def choose_file(selector: str, path: str) -> None:
        page.calls.append("chooser")

    def drop_file(selector: str, path: str) -> None:
        page.calls.append("drop")
        page.state["files"] = 1
        page.state["text"] = "shot.png"
        page.state["filename"] = "shot.png"

    page.set_input_files = set_input_files
    page.choose_file = choose_file
    page.drop_file = drop_file
    page.upload_state = lambda selector: dict(page.state)
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(logo)]
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert page.calls == ["chooser", "drop"]
    assert log["status"] != "blocked"
    stuck = TextPage(
        prompt,
        [{"tag": "div", "type": "file", "chooser": True, "selector": "#zone", "label": "Screenshot", "required": True, "files": 0}],
    )
    stuck.choose_file = lambda selector, path: None
    stuck.drop_file = lambda selector, path: None
    stuck.upload_state = lambda selector: {"files": 0, "text": prompt, "value": "", "preview": False, "filename": ""}
    refused = DirectoryRunner(stuck, CaptureModel([{"action": "stop", "reason": "no"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(),
        intake,
    )
    assert refused["status"] == "blocked"
    assert refused["reason"] == "upload not accepted: Screenshot"


def test_cleared_file_list_still_counts_when_the_page_says_uploaded(tmp_path: Path):
    logo = tmp_path / "shot.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    prompt = "Drag and drop or click to upload"
    page = TextPage(
        prompt,
        [{"tag": "input", "type": "file", "selector": "#shot", "label": "Screenshot", "required": True, "files": 0}],
    )
    page.calls: list[str] = []
    page.state = {"files": 0, "text": prompt, "value": "", "preview": False, "filename": "", "event": False}

    def set_input_files(selector: str, path: str) -> None:
        page.calls.append("set")
        page.state["files"] = 0
        page.state["text"] = "Screenshot uploaded successfully! ✓"

    page.set_input_files = set_input_files
    page.arm_upload = lambda selector: None
    page.choose_file = lambda selector, path: page.calls.append("chooser")
    page.drop_file = lambda selector, path: page.calls.append("drop")
    page.upload_state = lambda selector: dict(page.state)
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(logo)]
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert page.calls == ["set"]
    assert "upload not accepted" not in log["reason"]


def test_signup_anchor_is_clicked_and_google_is_not(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    page = TextPage(
        "Log in",
        [
            {"tag": "button", "type": "button", "selector": "#google", "label": "Continue with Google", "text": "Continue with Google"},
            {"tag": "a", "type": "a", "selector": "a[href='/signup']", "label": "Sign up", "text": "Sign up", "href": "/signup?next=%2Fsubmit"},
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
            {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
        ],
    )

    def click(selector: str) -> None:
        page.clicks.append(selector)
        if "signup" in selector:
            page._fields = [
                {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
                {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
                {"tag": "button", "type": "submit", "selector": "#create", "label": "Create account", "text": "Create account"},
            ]

    page.click = click
    model = CaptureModel(
        [
            {"action": "click", "selector": "#google", "reason": "use google"},
            {"action": "stop", "reason": "form open"},
        ]
    )
    log = DirectoryRunner(
        page,
        model,
        allow_domains={"founder.best"},
        credentials_path=secret,
        signup_override="email",
    ).run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/login?next=/submit"),
        INTAKE,
    )
    assert page.clicks[0] == "a[href='/signup']"
    assert "#google" not in page.clicks
    assert any(item[0] == "#password" for item in page.fills)
    assert secret.is_file()
    assert "oauth" not in log["reason"]
    assert model.sent
    assert all(item.get("selector") != "#google" for item in model.sent[0]["form_fields"])
    assert continue_selector(
        [
            {"tag": "button", "type": "button", "selector": "#google", "text": "Continue with Google", "label": "Continue with Google"},
            {"tag": "button", "type": "button", "selector": "#continue", "text": "Continue", "label": "Continue"},
        ]
    ) == "#continue"


def test_signup_anchor_is_in_the_field_list(tmp_path: Path):
    page_path = tmp_path / "login.html"
    page_path.write_text(
        """<!DOCTYPE html><html><body>
        <a href="/signup?next=%2Fsubmit">Sign up</a>
        <button type="button">Continue with Google</button>
        <input type="email" name="email">
        <input type="password" name="password">
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(page_path.as_uri())
        found = page.fields()
        browser.close()
    signup = next(item for item in found if "signup" in str(item.get("href") or ""))
    assert signup["text"] == "Sign up"
    assert signup_selector(found) == signup["selector"]


def test_login_wall_opens_sign_up_before_a_password(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    page = TextPage(
        "Log in",
        [{"tag": "a", "type": "button", "selector": "#signup", "label": "Sign up", "text": "Sign up"}],
    )

    def click(selector: str) -> None:
        page.clicks.append(selector)
        if selector == "#signup":
            page.url = "https://founder.best/signup?next=%2Fsubmit"
            page._fields = [
                {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
                {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
                {"tag": "button", "type": "submit", "selector": "#create", "label": "Create Account", "text": "Create Account"},
            ]

    page.click = click
    model = CaptureModel([{"action": "stop", "reason": "account form"}])
    log = DirectoryRunner(
        page,
        model,
        allow_domains={"founder.best"},
        credentials_path=secret,
        signup_override="email",
    ).run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/login?next=/submit"),
        INTAKE,
    )
    assert page.clicks[0] == "#signup"
    assert any(item[0] == "#password" for item in page.fills)
    assert secret.is_file()
    assert log["reason"] != "login wall password"
    bare = TextPage("Log in", [{"tag": "a", "type": "button", "selector": "#about", "label": "About", "text": "About"}])
    missing = DirectoryRunner(bare, CaptureModel([{"action": "stop"}]), allow_domains={"founder.best"}, signup_override="email").run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/login?next=/submit"),
        INTAKE,
    )
    assert missing["status"] == "needs-human"
    assert "looked for Sign up, Register, Create account" in missing["reason"]


def test_repeat_fill_clicks_continue_or_names_the_empty_field():
    ready = TextPage(
        "Product",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "Product", "name": "product", "value": "", "required": True},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
        ],
    )
    model = CaptureModel(
        [
            {"action": "fill", "selector": "#name", "value": "Northwind Notes"},
            {"action": "stop", "reason": "next"},
        ]
    )
    log = DirectoryRunner(ready, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert "#continue" in ready.clicks
    assert log["status"] != "blocked"
    blocked = TextPage(
        "Screenshot is required",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "Product", "name": "product", "value": "Northwind Notes", "required": True},
            {"tag": "input", "type": "file", "selector": "#shot", "label": "Screenshot", "required": True, "files": 0, "invalid": True},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
        ],
    )
    again = CaptureModel(
        [
            {"action": "fill", "selector": "#name", "value": "Northwind Notes"},
            {"action": "fill", "selector": "#name", "value": "Northwind Notes"},
        ]
    )
    held = DirectoryRunner(blocked, again, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert held["status"] == "blocked"
    assert "missing: Screenshot" in held["reason"]
    assert continue_selector(blocked.fields()) == "#continue"


def test_drop_event_shows_the_filename(tmp_path: Path):
    logo = tmp_path / "shot.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    page_path = tmp_path / "drop.html"
    page_path.write_text(
        """<!DOCTYPE html><html><body>
        <div id="zone">Drag and drop or click to upload</div>
        <input id="shot" type="file" hidden>
        <script>
          const zone = document.querySelector('#zone');
          const input = document.querySelector('#shot');
          zone.addEventListener('dragover', (event) => event.preventDefault());
          zone.addEventListener('drop', (event) => {
            event.preventDefault();
            const file = event.dataTransfer.files[0];
            if (file) zone.textContent = file.name;
          });
        </script>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(page_path.as_uri())
        page.drop_file("#zone", str(logo))
        text = raw.locator("#zone").inner_text()
        browser.close()
    assert text == "shot.png"


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_removed_file_input_counts_as_uploaded(tmp_path: Path):
    assert upload_accepted(
        {"text": "Drag and drop or click to upload", "files": 0, "detached": False},
        {"text": "Screenshot uploaded successfully ✓", "files": 0, "detached": True},
    )
    logo = tmp_path / "shot.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(logo)]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        model = CaptureModel([{"action": "stop", "reason": "uploaded"}])
        runner = DirectoryRunner(page, model, allow_domains=set(), proof_dir=tmp_path)
        started = time.monotonic()
        log = runner.run_one(
            {"name": "Startup Buffer", "domain": "startupbuffer.com", "submit_url": (FIXTURES / "upload-removed.html").as_uri(), "free_path": "yes"},
            intake,
        )
        elapsed = time.monotonic() - started
        text = raw.locator("body").inner_text()
        browser.close()
    assert elapsed < 15
    assert "uploaded successfully" in text.lower()
    assert "upload not accepted" not in log["reason"]


def test_signup_fixture_fills_the_account_and_not_google(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    state = tmp_path / "needs-human"
    intake = dict(INTAKE)
    intake["maker_name"] = "Ada North"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        model = CaptureModel([{"action": "stop", "reason": "account created"}])
        log = DirectoryRunner(
            page,
            model,
            allow_domains=set(),
            credentials_path=secret,
            signup_override="email",
            state_dir=state,
        ).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "auth" / "login.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        values = {
            "name": raw.locator("#full-name").input_value(),
            "email": raw.locator("#email").input_value(),
            "thanks": raw.locator("#thanks").is_hidden(),
        }
        browser.close()
    assert values["name"] == "Ada North"
    assert values["email"] == "listings@northwind.example"
    assert values["thanks"] is False
    assert secret.is_file() and "founder.best" in secret.read_text(encoding="utf-8")
    assert "clicked Sign up -> landed on" in log["reason"]
    assert "signup.html" in log["reason"]
    assert log["status"] == "submitted"


def test_signup_redirect_back_to_login_is_logged(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    state = tmp_path / "needs-human"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "stuck"}]),
            allow_domains=set(),
            credentials_path=secret,
            signup_override="email",
            state_dir=state,
            proof_dir=tmp_path / "proof",
        ).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "auth" / "login-redirect.html").as_uri(),
                "free_path": "yes",
            },
            INTAKE,
        )
        browser.close()
    assert log["status"] == "needs-human"
    assert "redirected back to login" in log["reason"]
    assert "clicked Sign up -> landed on" in log["reason"]
    saved = json.loads((state / "founder-best.json").read_text(encoding="utf-8"))
    assert saved["steps"]
    assert all({"action", "url", "field_count"} <= set(step) for step in saved["steps"])
    assert any(step["action"] == "click Sign up" for step in saved["steps"])
    assert not secret.exists()


def test_blocked_row_saves_a_proof_screenshot(tmp_path: Path):
    page = TextPage("Name field", [{"tag": "input", "type": "text", "selector": "#name", "label": "Product", "name": "product", "value": ""}])

    def screenshot(path: str) -> None:
        Path(path).write_bytes(b"png")

    page.screenshot = screenshot
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "fill", "selector": "#name", "value": "Northwind Notes"}]),
        allow_domains={"example-dir.com"},
        max_steps=1,
        proof_dir=tmp_path,
    ).run_one(_directory(), INTAKE)
    assert log["status"] == "blocked"
    assert list(tmp_path.glob("*.png"))
    assert list(tmp_path.glob("*.txt"))


def test_upload_file_uses_a_real_image_suffix_and_can_convert(tmp_path: Path):
    from PIL import Image

    image = Image.new("RGB", (2, 2), "red")
    png = tmp_path / "logo.png"
    image.save(png, format="PNG")
    saved = materialize_upload(str(png))
    assert saved.suffix == ".png"
    assert saved.read_bytes().startswith(b"\x89PNG")
    jpeg = materialize_upload(str(png), accept="image/jpeg,.jpg")
    assert jpeg.suffix == ".jpg"
    assert jpeg.read_bytes().startswith(b"\xff\xd8\xff")


def test_rejected_upload_is_not_accepted_when_the_input_is_removed(tmp_path: Path):
    prompt = "Drag and drop or click to upload"
    assert upload_accepted(
        {"text": prompt, "files": 0, "detached": False},
        {"text": "You can't upload files of this type.", "files": 0, "detached": True},
    ) is False
    logo = tmp_path / "shot.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(logo)]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "no"}]), allow_domains=set(), proof_dir=tmp_path).run_one(
            {
                "name": "Startup Buffer",
                "domain": "startupbuffer.com",
                "submit_url": (FIXTURES / "upload-rejected.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        browser.close()
    assert log["status"] == "blocked"
    assert log["reason"].startswith("upload not accepted")
    assert list(tmp_path.glob("*.png"))
    assert list(tmp_path.glob("*.txt"))


def test_login_page_is_not_a_signup_form_and_create_account_is_the_button():
    login_fields = [
        {"tag": "a", "type": "a", "selector": "#signup", "text": "Sign up", "label": "Sign up", "href": "/signup?next=%2Fsubmit", "in_header": True},
        {"tag": "input", "type": "password", "selector": "#password", "label": "Password"},
        {"tag": "button", "type": "submit", "selector": "#signin", "text": "Sign in", "label": "Sign in"},
        {"tag": "a", "type": "a", "selector": "#forgot", "text": "Forgot password", "label": "Forgot password", "href": "#forgot"},
    ]
    assert signup_form_ready(login_fields, "https://founder.best/login?next=/submit") is False
    signup_fields = [
        {"tag": "a", "type": "a", "selector": "#header-signup", "text": "Sign up", "label": "Sign up", "href": "/signup", "in_header": True},
        {"tag": "input", "type": "text", "selector": "#full-name", "label": "Full Name", "name": "full_name"},
        {"tag": "input", "type": "password", "selector": "#password", "label": "Password"},
        {"tag": "button", "type": "button", "selector": "#google", "text": "Continue with Google", "label": "Continue with Google"},
        {"tag": "button", "type": "submit", "selector": "#create", "text": "Create Account", "label": "Create Account"},
    ]
    assert signup_form_ready(signup_fields, "https://founder.best/signup?next=%2Fsubmit") is True
    assert create_account_selector(signup_fields, "https://founder.best/signup?next=%2Fsubmit") == "#create"


def test_signup_click_timeout_records_the_step_and_opens_the_href(tmp_path: Path):
    state = tmp_path / "needs-human"
    page = TextPage(
        "Log in",
        [{"tag": "a", "selector": "#signup", "text": "Sign up", "label": "Sign up", "href": "/signup?next=%2Fsubmit"}],
    )

    def click(selector: str) -> None:
        raise TimeoutError("Timeout 30000ms exceeded")

    opened: list[str] = []

    def goto(url: str) -> None:
        opened.append(url)
        page.url = url

    page.click = click
    page.goto = goto
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "no"}]),
        allow_domains={"founder.best"},
        signup_override="email",
        state_dir=state,
        credentials_path=tmp_path / "credentials.jsonl",
    ).run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/login?next=/submit"),
        INTAKE,
    )
    assert log["status"] == "needs-human"
    assert "timed out" in log["reason"]
    assert any("signup" in url for url in opened)
    saved = json.loads((state / "founder-best.json").read_text(encoding="utf-8"))
    assert any(step["action"] == "click Sign up timed out" for step in saved["steps"])
    assert all("field_count" in step for step in saved["steps"])


def test_saved_credential_logs_in_instead_of_signing_up_again(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "founder.best", "listings@northwind.example", "stored-secret")
    page = TextPage(
        "This email is already registered. Sign in",
        [
            {"tag": "a", "selector": "#signup", "text": "Sign up", "label": "Sign up", "href": "/signup", "in_header": True},
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
            {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
            {"tag": "button", "type": "submit", "selector": "#signin", "text": "Sign in", "label": "Sign in"},
        ],
    )
    DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "in"}]),
        allow_domains={"founder.best"},
        credentials_path=secret,
        signup_override="email",
    ).run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/login?next=/submit"),
        INTAKE,
    )
    assert ("#password", "stored-secret") in page.fills
    assert "#signin" in page.clicks
    assert "#signup" not in page.clicks


def test_optional_choice_is_skipped_and_synonyms_are_not_invented():
    optional = {
        "tag": "select",
        "type": "select",
        "selector": "#category",
        "label": "Category Optional",
        "options": [{"label": "Design", "value": "design"}, {"label": "Marketing", "value": "marketing"}],
    }
    required = dict(optional)
    required["label"] = "Category"
    required["required"] = True
    labeled = dict(required)
    labeled["label"] = "Category Optional"
    intake = dict(INTAKE)
    intake["category"] = "SaaS"
    intake["tags"] = ["notes"]
    assert missing_intake_keys([optional], intake) == []
    assert missing_intake_keys([labeled], intake) == []
    assert missing_intake_keys([required], intake) == ["categories"]
    assert match_choice(required, intake) == ""
    intake["allowed_categories_for_listing"] = ["Design"]
    assert match_choice(required, intake) == "Design"
    intake["tags"] = ["design tools"]
    assert match_choice(required, intake) == "Design"
    country = {
        "tag": "select",
        "type": "select",
        "selector": "#country",
        "label": "Country",
        "options": [{"label": "United States", "value": "us"}, {"label": "Canada", "value": "ca"}],
    }
    city = {"tag": "input", "type": "text", "selector": "#city", "label": "City", "name": "city", "value": ""}
    located = dict(intake)
    located["business_address"] = {"country": "United States", "city": "New York"}
    assert location_option(country, located) == "United States"
    assert location_option(required, located) == ""
    assert value_for_field(city, located) == "New York"
    unrelated = dict(country)
    unrelated["options"] = [{"label": "Canada", "value": "ca"}]
    assert location_option(unrelated, located) == ""


def test_signup_selector_skips_the_header_and_keeps_next():
    fields = [
        {"tag": "a", "selector": "#header", "text": "Sign up", "label": "Sign up", "href": "/signup", "in_header": True},
        {"tag": "a", "selector": "#plain", "text": "Sign up", "label": "Sign up", "href": "/signup"},
        {"tag": "a", "selector": "#next", "text": "Sign up", "label": "Sign up", "href": "/signup?next=/submit"},
        {"tag": "a", "selector": "#nav-login", "text": "Log in", "label": "Log in", "href": "/login", "in_nav": True},
        {"tag": "a", "selector": "#login-link", "text": "Log in", "label": "Log in", "href": "/login"},
        {"tag": "button", "type": "submit", "selector": "#signin", "text": "Sign in", "label": "Sign in"},
    ]
    assert signup_selector(fields) == "#next"
    assert login_submit_selector(fields) == "#signin"
    assert account_exists("Already have an account? Sign in") is False
    assert account_exists("This email is already registered") is True
    assert account_exists("email is taken") is True
    assert account_exists("That address is already in use") is True
    assert account_exists("An account already exists") is True


def test_late_login_form_is_submitted_with_the_saved_password(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "founder.best", "listings@northwind.example", "stored-secret")
    state = tmp_path / "needs-human"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "still here"}]),
            allow_domains=set(),
            credentials_path=secret,
            signup_override="email",
            state_dir=state,
        ).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "auth" / "login-late.html").as_uri(),
                "free_path": "yes",
            },
            INTAKE,
        )
        password = raw.locator("#login-password").input_value()
        url = raw.url
        browser.close()
    assert password == "stored-secret"
    assert "login-late.html" in url
    assert "signup.html" not in url
    assert "login needed" not in log["reason"]
    assert "landed on" in log["reason"]
    assert "login-late.html" in log["reason"]
    assert "fields=9" in log["reason"]
    assert "password=yes" in log["reason"]
    saved = json.loads((state / "founder-best.json").read_text(encoding="utf-8"))
    assert any(step.get("field_count") == 9 and step.get("password") is True for step in saved["steps"])


def test_signup_prompt_is_not_an_existing_account(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    intake = dict(INTAKE)
    intake["maker_name"] = "Ada North"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        created = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "account created"}]),
            allow_domains=set(),
            credentials_path=secret,
            signup_override="email",
        ).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "auth" / "signup-prompt.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        values = {
            "name": raw.locator("#full-name").input_value(),
            "thanks": raw.locator("#thanks").is_hidden(),
            "url": raw.url,
        }
        browser.close()
    assert account_exists("Already have an account? Sign in") is False
    assert values["name"] == "Ada North"
    assert values["thanks"] is False
    assert "signup-prompt.html" in values["url"]
    assert "login needed" not in created["reason"]
    write_credential(secret, "founder.best", "listings@northwind.example", "stored-secret")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        logged = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "in"}]),
            allow_domains=set(),
            credentials_path=secret,
            signup_override="email",
        ).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "auth" / "signup-prompt.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        password = raw.locator("#login-password").input_value()
        url = raw.url
        browser.close()
    assert password == "stored-secret"
    assert "login.html" in url
    assert "login needed" not in logged["reason"]
    assert "landed on" in logged["reason"]
    assert "login.html" in logged["reason"]


def test_optional_category_without_a_match_is_left_blank(tmp_path: Path):
    intake = dict(INTAKE)
    intake["category"] = "SaaS"
    intake["tags"] = ["notes"]
    intake["business_address"] = {"street": "1 Main", "city": "New York", "zip": "10001", "country": "United States"}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel(
                [
                    {"action": "click", "selector": "#continue"},
                    {"action": "stop", "reason": "sent"},
                ]
            ),
            allow_domains=set(),
        ).run_one(
            {
                "name": "Example Dir",
                "domain": "example-dir.com",
                "submit_url": (FIXTURES / "optional-category.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        values = {
            "category": raw.locator("#category").input_value(),
            "country": raw.locator("#country").input_value(),
            "city": raw.locator("#city").input_value(),
            "name": raw.locator("#name").input_value(),
            "thanks": raw.locator("#thanks").is_hidden(),
        }
        browser.close()
    assert log["status"] == "submitted"
    assert "needs richer intake" not in log["status"]
    assert values["category"] == ""
    assert values["country"] == "United States"
    assert values["city"] == "New York"
    assert values["name"] == "Northwind Notes"
    assert values["thanks"] is False


def test_read_credential_prefers_the_newest_confirmed_line(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "founder.best", "listings@northwind.example", "legacy-secret")
    write_credential(secret, "founder.best", "listings@northwind.example", "attempt-secret", confirmed=False)
    assert read_credential(secret, "founder.best") == "legacy-secret"
    write_credential(secret, "founder.best", "listings@northwind.example", "fresh-secret", confirmed=True)
    assert read_credential(secret, "founder.best") == "fresh-secret"
    only = tmp_path / "attempts.jsonl"
    write_credential(only, "founder.best", "listings@northwind.example", "attempt-secret", confirmed=False)
    assert read_credential(only, "founder.best") == ""
    saved = json.loads(secret.read_text(encoding="utf-8").splitlines()[0])
    assert "confirmed" not in saved
    attempt = json.loads(secret.read_text(encoding="utf-8").splitlines()[1])
    assert attempt["confirmed"] is False


def test_signup_password_is_confirmed_after_leaving_the_page(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    page = TextPage(
        "Create your account",
        [
            {"tag": "input", "type": "text", "selector": "#full-name", "label": "Full Name", "name": "full_name", "value": ""},
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
            {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
            {"tag": "button", "type": "submit", "selector": "#create", "text": "Create Account", "label": "Create Account"},
        ],
    )
    page.url = "https://founder.best/signup"

    def click(selector: str) -> None:
        page.clicks.append(selector)
        if selector == "#create":
            page.url = "https://founder.best/app"
            page._text = "Check your email to verify your account."

    page.click = click
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "waiting"}]),
        allow_domains={"founder.best"},
        credentials_path=secret,
        signup_override="email",
    ).run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/signup"),
        INTAKE,
    )
    rows = [json.loads(line) for line in secret.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["confirmed"] is False
    assert rows[1]["confirmed"] is True
    assert read_credential(secret, "founder.best") == rows[1]["password"]
    assert log["status"] == "awaiting email confirmation"


def test_rejected_password_opens_signup_and_reports_an_existing_email(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "founder.best", "listings@northwind.example", "old-secret")
    proof = tmp_path / "proof"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "stuck"}]),
            allow_domains=set(),
            credentials_path=secret,
            signup_override="email",
            proof_dir=proof,
        ).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "auth" / "login-invalid.html").as_uri(),
                "free_path": "yes",
            },
            INTAKE,
        )
        url = raw.url
        browser.close()
    assert log["status"] == "needs-human"
    assert log["reason"].startswith("saved password rejected and email already registered")
    assert "invalid login credentials" in log["reason"].lower()
    assert "already registered" in log["reason"].lower()
    assert "signup-taken.html" in url
    rows = [json.loads(line) for line in secret.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["password"] == "old-secret"
    assert "confirmed" not in rows[0]
    assert any(row.get("confirmed") is False for row in rows[1:])
    assert read_credential(secret, "founder.best") == "old-secret"
    proof_text = (proof / "founder-best.txt").read_text(encoding="utf-8")
    assert proof_text.startswith(f"url={log['proof_url']}\n")
    assert "signup-taken.html" in log["proof_url"]
    assert (proof / "founder-best.png").is_file()


def test_post_submit_upsell_is_submitted_without_buying_a_package(tmp_path: Path):
    assert submission_receipt("Your submission is in. Featured package $99")
    assert submission_evidence("https://example-dir.com/submit", "https://example-dir.com/submit", "successfully received") == "success message"
    proof = tmp_path / "proof"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel(
                [
                    {"action": "click", "selector": "#submit"},
                    {"action": "click", "selector": "#featured", "reason": "upgrade"},
                ]
            ),
            allow_domains=set(),
            proof_dir=proof,
        ).run_one(
            {
                "name": "Example Dir",
                "domain": "example-dir.com",
                "submit_url": (FIXTURES / "post-submit-upsell.html").as_uri(),
                "free_path": "yes",
            },
            INTAKE,
        )
        paid = raw.locator("#paid").is_hidden()
        receipt = raw.locator("#receipt").is_hidden()
        browser.close()
    assert log["status"] == "submitted"
    assert paid is True
    assert receipt is False
    proof_text = (proof / "example-dir.txt").read_text(encoding="utf-8")
    assert proof_text.startswith(f"url={log['proof_url']}\n")
    assert "post-submit-upsell.html" in log["proof_url"]
    assert "Your submission is in" in proof_text
    assert (proof / "example-dir.png").is_file()
    verified = apply_email_confirmation(
        dict(log),
        {"signup_inbox": "agent"},
        type("On", (), {"enabled": True})(),
        type("Page", (), {"url": "", "goto": lambda self, url: None})(),
        tmp_path,
        poller=lambda _config, _domain: {"link": "", "code": "", "received": "yes"},
    )
    assert verified["status"] == "verified"
    assert verified["reason"] == "submission received by email"


def test_login_wait_rescans_once_after_the_button_stops_spinning(tmp_path: Path):
    class LatePage(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Log in",
                [
                    {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
                    {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
                    {"tag": "button", "type": "submit", "selector": "#signin", "text": "Sign in", "label": "Sign in"},
                    {"tag": "a", "selector": "#signup", "text": "Sign up", "label": "Sign up", "href": "/signup"},
                ],
            )
            self.url = "https://founder.best/login"
            self.busy_checks = 0
            self.reads = 0

        def visible_text(self) -> str:
            self.reads += 1
            if "signup" in self.url:
                return "Create your account"
            if self.busy_checks >= 3 and self.reads > self.busy_checks:
                return "Invalid login credentials"
            return "Log in"

        def content(self) -> str:
            return self.visible_text()

        def html(self) -> str:
            return self.visible_text()

        def button_state(self, selector: str) -> dict:
            self.busy_checks += 1
            if self.busy_checks <= 2:
                return {"loading": True, "disabled": True, "missing": False}
            return {"loading": False, "disabled": False, "missing": False}

        def wait_seconds(self, seconds: float) -> None:
            time.sleep(seconds)

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#signup":
                self.url = "https://founder.best/signup"
                self._fields = [
                    {"tag": "input", "type": "text", "selector": "#full-name", "label": "Full Name", "name": "full_name", "value": ""},
                    {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
                    {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
                    {"tag": "button", "type": "submit", "selector": "#create", "text": "Create Account", "label": "Create Account"},
                ]

    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "founder.best", "listings@northwind.example", "stored-secret")
    page = LatePage()
    runner = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "account form"}]),
        allow_domains={"founder.best"},
        credentials_path=secret,
        signup_override="email",
    )
    runner.login_rescan_seconds = 0.05
    runner.run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/login"),
        INTAKE,
    )
    assert page.clicks[:2] == ["#signin", "#signup"]
    waited = next(step for step in runner._steps if step["action"] == "login wait")
    assert waited["error"] is True
    assert page.busy_checks >= 3
    assert waited["waited"] < 5


def test_slow_login_error_is_waited_out_then_signup_opens(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "founder.best", "listings@northwind.example", "old-secret")
    started = time.monotonic()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "stuck"}]),
            allow_domains=set(),
            credentials_path=secret,
            signup_override="email",
        ).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "auth" / "login-slow.html").as_uri(),
                "free_path": "yes",
            },
            INTAKE,
        )
        url = raw.url
        browser.close()
    elapsed = time.monotonic() - started
    assert elapsed >= 1.5
    assert elapsed < 9
    assert "signup-taken.html" in url
    assert log["status"] == "needs-human"
    assert log["reason"].startswith("saved password rejected and email already registered")
    assert "error text seen" in log["reason"]
    assert "waited" in log["reason"]
    assert "invalid login credentials" in log["reason"].lower()


def test_legacy_password_is_tried_from_signup_and_rejection_returns(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "founder.best", "listings@northwind.example", "legacy-secret")
    intake = dict(INTAKE)
    intake["maker_name"] = "Ada North"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        runner = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "created"}]),
            allow_domains=set(),
            credentials_path=secret,
            signup_override="email",
        )
        log = runner.run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "auth" / "signup-legacy.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        values = {
            "password": raw.locator("#password").input_value(),
            "thanks": raw.locator("#thanks").is_hidden(),
            "url": raw.url,
        }
        browser.close()
    assert "signup-legacy.html" in values["url"]
    assert values["password"] not in {"", "legacy-secret"}
    assert values["thanks"] is False
    assert log["status"] == "submitted"
    assert any(step["action"] == "goto login" for step in runner._steps)
    assert any(step["action"] == "goto Sign up" for step in runner._steps)
    waited = next(step for step in runner._steps if step["action"] == "login wait")
    assert waited["error"] is True
    rows = [json.loads(line) for line in secret.read_text(encoding="utf-8").splitlines()]
    assert "confirmed" not in rows[0]
    assert rows[0]["password"] == "legacy-secret"
    assert any(row.get("confirmed") is False and row["password"] != "legacy-secret" for row in rows[1:])
    assert read_credential(secret, "founder.best") == "legacy-secret"


def test_upload_counter_and_section_thumbnails_count_as_accepted():
    assert upload_accepted({"text": "Screenshots (0/5)", "zone": "Screenshots (0/5)", "files": 0}, {"text": "Screenshots (1/5)", "zone": "Screenshots (1/5)", "files": 0})
    assert upload_accepted({"thumbs": 0, "text": "Drag and drop"}, {"thumbs": 1, "text": "Drag and drop"})
    assert not upload_accepted({"thumbs": 1, "text": "logo", "files": 0}, {"thumbs": 1, "text": "logo", "files": 0})


def test_dropzone_counter_accepts_one_file_after_the_input_is_cleared(tmp_path: Path):
    logo = tmp_path / "shot.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(logo)]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "filled"}]),
            allow_domains=set(),
        ).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "upload-counter.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        values = {
            "website": raw.locator("#website").input_value(),
            "product": raw.locator("#product").input_value(),
            "tagline": raw.locator("#tagline").input_value(),
            "description": raw.locator("#description").input_value(),
            "count": raw.locator("#count").inner_text(),
            "thumbs": raw.locator("#thumbs img").count(),
            "order": raw.locator("#order").inner_text(),
        }
        browser.close()
    assert values["website"] == "https://northwind.example"
    assert values["product"] == "Northwind Notes"
    assert values["tagline"]
    assert values["description"]
    assert values["count"] == "Screenshots (1/5)"
    assert values["thumbs"] == 1
    assert values["order"].split(",").index("file") > values["order"].split(",").index("description")
    assert "upload not accepted" not in log["reason"]
    assert "empty:" not in log["reason"]


def test_empty_listing_fields_are_logged(tmp_path: Path):
    intake = dict(INTAKE)
    intake["website"] = ""
    page = TextPage(
        "Form",
        [
            {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": ""},
            {"tag": "input", "type": "text", "selector": "#product", "label": "Product name", "name": "product", "value": ""},
            {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "name": "tagline", "value": ""},
            {"tag": "textarea", "type": "textarea", "selector": "#description", "label": "Description", "name": "description", "value": ""},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert ("#product", "Northwind Notes") in page.fills
    assert empty_listing_fields(page.fields()) == ["Website URL"]
    assert "empty: Website URL" in log["reason"]


def test_supabase_magic_link_returns_to_the_submit_form():
    from mail import link_for_domain

    link = (FIXTURES / "auth" / "magic-supabase.txt").read_text(encoding="utf-8").strip()
    assert link_for_domain(link, "founder.best")
    assert not link_for_domain("https://project.supabase.co/auth/v1/verify?redirect_to=https%3A%2F%2Fother.example%2F", "founder.best")
    page = TextPage("Sign in", [])
    opened: list[str] = []

    def goto(url: str) -> None:
        opened.append(url)
        page.url = url
        if "supabase.co" in url:
            page._text = "Confirming your email"
            page._fields = []
        elif url.rstrip("/").endswith("/submit"):
            page._text = "Product name"
            page._fields = [{"tag": "input", "type": "text", "selector": "#product", "label": "Product name", "name": "product", "value": ""}]

    page.goto = goto
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "on the form"}]),
        allow_domains={"founder.best"},
        magic_link=link,
    ).run_one(
        _directory(name="Founder.best", domain="founder.best", submit_url="https://founder.best/submit"),
        INTAKE,
    )
    assert opened[1] == link
    assert page.url == "https://founder.best/submit"
    assert ("#product", "Northwind Notes") in page.fills
    assert log["status"] == "unverified"


def test_category_search_picks_site_options_not_the_internal_list(tmp_path: Path):
    groups = [
        ("", ["Sports", "Movie & Entertainment", "E-Commerce", "Design", "Marketing"]),
        ("sports", ["Sports"]),
        ("concerts", ["Movie & Entertainment"]),
        ("tickets", ["E-Commerce"]),
    ]
    intake = {"category": "Ticket price comparison", "tags": ["tickets", "events", "concerts", "sports"], "allowed_categories_for_listing": ["consumer-apps"]}
    assert best_category_matches(groups, intake, 3) == ["Sports", "E-Commerce", "Movie & Entertainment"]
    assert category_fill_refused({"role": "combobox", "label": "Categories", "options": []}, "consumer-apps")
    logo = tmp_path / "unused.txt"
    intake_live = dict(INTAKE)
    intake_live.update(intake)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "picked"}]), allow_domains=set()).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "category-combobox.html").as_uri(),
                "free_path": "yes",
            },
            intake_live,
        )
        picked = raw.locator("#picked").inner_text()
        browser.close()
    assert picked.split("|") == ["Sports", "E-Commerce", "Movie & Entertainment"]
    assert "consumer-apps" not in picked
    assert "Design" not in picked.split("|")
    del logo


def test_required_category_with_no_match_needs_a_person():
    class Box(TextPage):
        def query_options(self, selector: str, text: str) -> list[str]:
            return ["Design", "Marketing"]

        def pick_option(self, selector: str, label: str) -> None:
            self.clicks.append(label)

    page = Box(
        "Categories",
        [{"tag": "input", "type": "text", "role": "combobox", "selector": "#categories", "label": "Categories, up to 3", "required": True, "value": ""}],
    )
    intake = dict(INTAKE)
    intake["category"] = "Ticket price comparison"
    intake["tags"] = ["tickets"]
    intake["allowed_categories_for_listing"] = ["consumer-apps"]
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "no"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert log["status"] == "needs-human"
    assert log["reason"].startswith("no category option matches")
    assert page.clicks == []
    optional = Box(
        "Categories",
        [{"tag": "input", "type": "text", "role": "combobox", "selector": "#categories", "label": "Categories Optional", "value": ""}],
    )
    skipped = DirectoryRunner(optional, CaptureModel([{"action": "stop", "reason": "blank"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert skipped["status"] != "needs-human"
    assert optional.clicks == []


def test_no_match_fill_is_not_repeated():
    page = TextPage("Search", [{"tag": "input", "type": "text", "selector": "#q", "label": "Search", "value": ""}])

    def fill(selector: str, value: str) -> None:
        page.fills.append((selector, value))
        page._text = "No categories match your search"

    page.fill = fill
    intake = dict(INTAKE)
    intake["tags"] = ["sports"]
    log = DirectoryRunner(
        page,
        CaptureModel(
            [
                {"action": "fill", "selector": "#q", "value": "sports"},
                {"action": "fill", "selector": "#q", "value": "sports"},
                {"action": "stop", "reason": "next"},
            ]
        ),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), intake)
    assert page.fills == [("#q", "sports")]
    assert not log["reason"].startswith("repeat loop")


def test_proof_includes_the_upload_counter_and_scrolls_to_the_gap(tmp_path: Path):
    page = TextPage(
        "The listing form is on the screen and still needs a name.",
        [{"tag": "input", "type": "text", "selector": "#product", "label": "Product name", "name": "product", "value": "Northwind Notes", "invalid": True}],
    )
    scrolled: list[str] = []
    page.scroll_into_view = lambda selector: scrolled.append(selector)
    page.screenshot = lambda path: Path(path).write_text("png", encoding="utf-8")

    def content() -> str:
        return page._text + " Screenshots (2/5)"

    page.content = content
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "hold"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path,
    ).run_one(_directory(), INTAKE)
    proof = (tmp_path / "example-dir.txt").read_text(encoding="utf-8")
    assert "Screenshots (2/5)" in proof
    assert proof.startswith(f"url={log['proof_url']}")
    assert scrolled == ["#product"]


def test_readback_logs_a_website_the_page_did_not_keep():
    page = TextPage(
        "Product name is required",
        [
            {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": ""},
            {"tag": "input", "type": "text", "selector": "#product", "label": "Product name", "name": "product", "value": ""},
        ],
    )

    def fill(selector: str, value: str) -> None:
        page.fills.append((selector, value))

    def input_value(selector: str) -> str:
        if selector == "#website":
            return ""
        return "Northwind Notes"

    page.fill = fill
    page.input_value = input_value
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "check"}]), allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert ("#website", "https://northwind.example") in page.fills
    assert "empty: Website URL" in log["reason"]
    assert "Product name" in log["reason"]


def test_plain_category_search_is_picked_and_consumer_apps_is_not_typed(tmp_path: Path):
    assert is_category_combobox(
        {"tag": "input", "type": "text", "label": "Categories", "placeholder": "Search categories...", "role": ""}
    )
    assert not is_category_combobox({"tag": "input", "type": "text", "label": "Tagline", "placeholder": "Short line"})
    intake = dict(INTAKE)
    intake["category"] = "Ticket price comparison"
    intake["tags"] = ["tickets", "events", "concerts", "sports"]
    intake["allowed_categories_for_listing"] = ["consumer-apps"]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        model = CaptureModel([{"action": "fill", "selector": "#categories", "value": "consumer-apps"}, {"action": "stop", "reason": "done"}])
        log = DirectoryRunner(page, model, allow_domains=set()).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "category-search.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        picked = raw.locator("#picked").inner_text()
        typed = raw.locator("#categories").input_value()
        browser.close()
    assert picked.split("|") == ["Sports", "E-Commerce", "Movie & Entertainment"]
    assert typed == ""
    assert "consumer-apps" not in log["reason"]
    assert "allowed_categories_for_listing" not in model.sent[0]["intake"]
    messages = DirectoryRunner(TextPage("x"), CaptureModel([]))._messages(
        {"name": "Founder.best"},
        intake,
        "",
        [],
        [],
    )
    assert "internal niche filter" in messages[0]["content"]
    assert "allowed_categories_for_listing" not in messages[1]["content"]


def test_unmatched_category_fill_stops_with_proof(tmp_path: Path):
    class Search(TextPage):
        def query_options(self, selector: str, text: str) -> list[str]:
            return []

        def pick_option(self, selector: str, label: str) -> None:
            self.clicks.append(label)

        def screenshot(self, path: str) -> None:
            Path(path).write_bytes(b"png")

    page = Search(
        "Categories",
        [{"tag": "input", "type": "text", "selector": "#categories", "label": "Categories", "placeholder": "Search categories...", "value": ""}],
    )
    intake = dict(INTAKE)
    intake["tags"] = ["sports"]
    intake["allowed_categories_for_listing"] = ["consumer-apps"]
    log = DirectoryRunner(
        page,
        CaptureModel(
            [
                {"action": "fill", "selector": "#categories", "value": "consumer-apps"},
                {"action": "fill", "selector": "#categories", "value": "consumer-apps"},
                {"action": "stop", "reason": "loop"},
            ]
        ),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path,
    ).run_one(_directory(), intake)
    assert page.fills == []
    assert log["status"] == "blocked"
    assert log["reason"].startswith("category field not matched")
    assert (tmp_path / "example-dir.txt").is_file()
    assert (tmp_path / "example-dir.png").is_file()


def test_ai_autofill_is_blocked_and_prefilled_copy_is_replaced():
    page = TextPage(
        "Listing",
        [
            {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "value": "Written by the site AI"},
            {"tag": "button", "type": "button", "selector": "#ai", "text": "Fetch with AI", "label": "Fetch with AI"},
            {"tag": "button", "type": "button", "selector": "#gen", "text": "Generate with AI", "label": "Generate with AI"},
        ],
    )
    log = DirectoryRunner(
        page,
        CaptureModel(
            [
                {"action": "click", "selector": "#ai"},
                {"action": "click", "selector": "#gen"},
                {"action": "stop", "reason": "next"},
            ]
        ),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), INTAKE)
    assert ("#tagline", INTAKE["one_line"]) in page.fills
    assert page.clicks == []
    assert log["status"] != "blocked"


def test_proof_lists_required_field_values(tmp_path: Path):
    page = TextPage(
        "Listing form",
        [{"tag": "input", "type": "text", "selector": "#product", "label": "Product name", "name": "product", "value": "Northwind Notes", "required": True}],
    )
    page.screenshot = lambda path: Path(path).write_bytes(b"png")
    DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "hold"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path,
    ).run_one(_directory(), INTAKE)
    proof = (tmp_path / "example-dir.txt").read_text(encoding="utf-8")
    assert "Product name=Northwind Notes" in proof


def test_tagline_star_is_filled_and_description_uses_the_longest_fit():
    tagline = {"tag": "input", "type": "text", "label": "Tagline *", "nearby": "0/80", "selector": "#tagline", "value": ""}
    assert value_for_field(tagline, INTAKE) == INTAKE["one_line"]
    short = "s" * 70
    longer = "l" * 180
    too_long = "x" * 400
    described = {"tag": "textarea", "label": "Description", "nearby": "70/120 min", "maxlength": "250", "selector": "#description", "value": ""}
    sized = {"one_line": short, "description_short": short, "description_long": longer, "long_description_500": too_long}
    assert description_for_field(described, sized) == longer
    assert description_for_field(described, {"one_line": short, "description_short": short}) == ""
    assert missing_intake_keys([described], {"one_line": short}) == ["description_long"]
    capped = {"tag": "textarea", "label": "Description", "nearby": "0/100", "minlength": "20", "selector": "#description", "value": ""}
    assert description_for_field(capped, {"one_line": "o" * 40, "description_long": "l" * 90, "long_description_500": "x" * 200}) == "l" * 90


def test_blank_tagline_readback_is_logged():
    page = TextPage(
        "Tagline",
        [{"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline *", "nearby": "0/80", "value": ""}],
    )

    def fill(selector: str, value: str) -> None:
        page.fills.append((selector, value))

    page.fill = fill
    page.input_value = lambda selector: ""
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "check"}]), allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert ("#tagline", INTAKE["one_line"]) in page.fills
    assert "empty: Tagline" in log["reason"]


def test_proof_screenshot_requests_the_full_page(tmp_path: Path):
    page = TextPage("Listing form is here.", [{"tag": "input", "type": "text", "selector": "#name", "label": "Name", "value": "Northwind"}])
    seen: dict[str, bool] = {}

    def screenshot(path: str, full_page: bool = False) -> None:
        seen["full_page"] = full_page
        Path(path).write_bytes(b"png")

    page.screenshot = screenshot
    DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "hold"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path,
    ).run_one(_directory(), INTAKE)
    assert seen["full_page"] is True


def test_logo_and_screenshots_each_upload_once(tmp_path: Path):
    from PIL import Image

    logo = tmp_path / "logo.png"
    Image.new("RGB", (2, 2), "red").save(logo)
    shots = []
    for name, color in (("a.png", "blue"), ("b.png", "green"), ("c.png", "white")):
        path = tmp_path / name
        Image.new("RGB", (2, 2), color).save(path)
        shots.append(str(path))
    intake = dict(INTAKE)
    intake["logo_url"] = str(logo)
    intake["screenshot_urls"] = shots + [shots[0]]
    assert value_for_field(
        {"tag": "input", "type": "url", "label": "Website URL *", "selector": "#website", "value": ""},
        intake,
    ) == INTAKE["website"]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "uploaded"}]), allow_domains=set()).run_one(
            {
                "name": "Founder.best",
                "domain": "founder.best",
                "submit_url": (FIXTURES / "logo-and-screenshots.html").as_uri(),
                "free_path": "yes",
            },
            intake,
        )
        values = {
            "website": raw.locator("#website").input_value(),
            "shots": raw.locator("#shot-count").inner_text(),
            "logo": raw.locator("#logo-count").inner_text(),
        }
        browser.close()
    assert values["website"] == INTAKE["website"]
    assert values["logo"] == "logo:1"
    assert values["shots"] == "Screenshots (3/5)"
    assert "upload not accepted" not in log["reason"]
    assert "empty: Website URL" not in log["reason"]


def test_inner_scroller_proof_is_taller_than_the_viewport(tmp_path: Path):
    from PIL import Image

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page(viewport={"width": 1280, "height": 720})
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "inner-scroll.html").as_uri())
        image = tmp_path / "proof.png"
        page.screenshot(str(image), full_page=True)
        browser.close()
    assert Image.open(image).size[1] > 720


def test_blank_website_readback_is_logged():
    page = TextPage(
        "Website",
        [{"tag": "input", "type": "url", "selector": "#website", "label": "Website URL *", "name": "website", "required": True, "value": ""}],
    )
    page.fill = lambda selector, value: page.fills.append((selector, value))
    page.input_value = lambda selector: ""
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "check"}]), allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert ("#website", INTAKE["website"]) in page.fills
    assert "empty: Website URL" in log["reason"]


def test_duplicate_screenshot_is_not_uploaded_again(tmp_path: Path):
    from PIL import Image

    first = tmp_path / "hero-desktop.png"
    same = tmp_path / "hero-copy.png"
    other = tmp_path / "board.png"
    Image.new("RGB", (2, 2), "blue").save(first)
    same.write_bytes(first.read_bytes())
    Image.new("RGB", (2, 2), "green").save(other)

    class ShotPage(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Screenshots (0/5)",
                [{"tag": "input", "type": "file", "selector": "#zone", "label": "Screenshots", "required": True, "files": 0}],
            )
            self.state = {"zone": "Screenshots (0/5)", "files": 0, "names": []}
            self.uploads: list[str] = []

        def upload_state(self, selector: str) -> dict:
            return dict(self.state)

        def set_input_files(self, selector: str, path: str) -> None:
            self.uploads.append(Path(path).name)
            count = len(self.uploads)
            self.state["zone"] = f"Screenshots ({count}/5)"
            self.state["files"] = 1

    page = ShotPage()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(first), str(same), str(other)]
    DirectoryRunner(page, CaptureModel([{"action": "upload", "selector": "#zone"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(),
        intake,
    )
    assert len(page.uploads) == 2
    assert page.state["zone"] == "Screenshots (2/5)"


def test_extra_screenshot_is_removed_or_logged(tmp_path: Path):
    class DraftPage(TextPage):
        def __init__(self, button: bool) -> None:
            fields = [
                {"tag": "input", "type": "file", "selector": "#zone", "label": "Screenshots", "required": True, "files": 0},
            ]
            if button:
                fields.append({"tag": "button", "type": "button", "selector": "#remove", "label": "Remove hero-desktop", "text": "Remove"})
            super().__init__("Screenshots (4/5)", fields)
            self.state = {
                "zone": "Screenshots (4/5) hero-desktop.png b.png c.png hero-desktop.png",
                "files": 0,
                "names": ["hero-desktop.png", "b.png", "c.png", "hero-desktop.png"],
            }
            self.uploads: list[str] = []

        def upload_state(self, selector: str) -> dict:
            return dict(self.state)

        def set_input_files(self, selector: str, path: str) -> None:
            self.uploads.append(path)

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#remove":
                self.state["zone"] = "Screenshots (3/5) hero-desktop.png b.png c.png"
                self.state["names"] = ["hero-desktop.png", "b.png", "c.png"]

    intake = dict(INTAKE)
    intake["screenshot_urls"] = ["https://cdn.example/hero-desktop.png", "https://cdn.example/b.png", "https://cdn.example/c.png"]
    removed = DraftPage(True)
    DirectoryRunner(removed, CaptureModel([{"action": "upload", "selector": "#zone"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(),
        intake,
    )
    assert removed.uploads == []
    assert removed.clicks == ["#remove"]
    assert "Screenshots (3/5)" in removed.state["zone"]

    logged = DraftPage(False)
    logged.screenshot = lambda path: Path(path).write_bytes(b"png")
    log = DirectoryRunner(
        logged,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path,
    ).run_one(_directory(), intake)
    assert logged.uploads == []
    assert "extra screenshot: hero-desktop.png" in log["reason"]


def test_finished_step_clicks_continue_and_a_wizard_gets_more_time():
    assert wizard_budget_seconds(1) == 300
    assert wizard_budget_seconds(4) == 840
    assert wizard_budget_seconds(8) == 900

    class Wizard(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Product info. Screenshots (3/5)",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "name": "product", "value": "Northwind Notes", "required": True},
                    {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "required": True, "files": 0},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )
            self.uploads: list[str] = []

        def upload_state(self, selector: str) -> dict:
            return {"zone": "Screenshots (3/5)", "files": 0, "names": ["hero-desktop.png", "b.png", "c.png"]}

        def set_input_files(self, selector: str, path: str) -> None:
            self.uploads.append(path)

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#continue":
                self._text = "Step 2 of 4 Schedule your launch"
                self._fields = [
                    {"tag": "button", "type": "button", "selector": "#instant", "label": "Instant launch", "text": "Instant launch"},
                    {"tag": "button", "type": "button", "selector": "#queue", "label": "Free queue", "text": "Free queue"},
                ]

    page = Wizard()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = ["https://cdn.example/hero-desktop.png", "https://cdn.example/b.png", "https://cdn.example/c.png"]
    model = CaptureModel([{"action": "stop", "reason": "done"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, timeout_seconds=300, clock=lambda: 0)
    log = runner.run_one(_directory(), intake)
    assert page.uploads == []
    assert page.fills == []
    assert page.clicks == ["#continue", "#queue"]
    assert runner.timeout_seconds == 840
    assert log["status"] != "blocked"
    assert len(model.sent) == 1


def test_launch_step_picks_free_and_stops_when_only_paid():
    free = TextPage(
        "Schedule your launch",
        [
            {"tag": "button", "type": "button", "selector": "#instant", "label": "Instant launch", "text": "Instant launch"},
            {"tag": "button", "type": "button", "selector": "#queue", "label": "Free queue", "text": "Free queue"},
        ],
    )
    DirectoryRunner(free, CaptureModel([{"action": "click", "selector": "#instant"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(),
        INTAKE,
    )
    assert free.clicks == ["#queue"]
    paid = TextPage(
        "Schedule your launch",
        [
            {"tag": "button", "type": "button", "selector": "#instant", "label": "Instant launch", "text": "Instant launch"},
            {"tag": "button", "type": "button", "selector": "#boost", "label": "Featured boost", "text": "Featured boost"},
        ],
    )
    log = DirectoryRunner(paid, CaptureModel([{"action": "click", "selector": "#instant"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(),
        INTAKE,
    )
    assert log["status"] == "needs-human"
    assert log["reason"] == "paid only"
    assert paid.clicks == []


def test_proof_keeps_field_values_ahead_of_long_prose(tmp_path: Path):
    prose = "alpha " * 8000
    page = TextPage(
        prose + '<span data-chip="1">Sports</span>',
        [
            {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": "https://northwind.example", "required": True},
            {"tag": "input", "type": "text", "selector": "#product", "label": "Product name", "name": "product", "value": "Northwind Notes", "required": True},
        ],
    )
    page.screenshot = lambda path: Path(path).write_bytes(b"png")
    DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "hold"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path,
    ).run_one(_directory(), INTAKE)
    proof = (tmp_path / "example-dir.txt").read_text(encoding="utf-8")
    assert "Website URL=https://northwind.example" in proof
    assert "Product name=Northwind Notes" in proof
    assert "chip=Sports" in proof
    assert proof.index("Website URL=") < proof.index("alpha alpha")
    assert len(proof) < 13000


def test_only_a_repeated_filename_is_removed_and_the_gap_is_refilled(tmp_path: Path):
    from PIL import Image

    files = {}
    for name, color in (("hero-desktop.png", "blue"), ("hero-phone.png", "green"), ("generated.png", "white")):
        path = tmp_path / name
        Image.new("RGB", (2, 2), color).save(path)
        files[name] = path

    class Zone(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Screenshots (2/5)",
                [
                    {"tag": "input", "type": "file", "selector": "#zone", "label": "Screenshots", "required": True, "files": 0},
                    {"tag": "button", "type": "button", "selector": "#drop-desktop", "label": "Remove hero-desktop", "text": "Remove"},
                    {"tag": "button", "type": "button", "selector": "#drop-phone", "label": "Remove hero-phone", "text": "Remove"},
                    {"tag": "button", "type": "button", "selector": "#drop-generated", "label": "Remove generated", "text": "Remove"},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )
            self.state = {
                "zone": "Screenshots (3/5)",
                "files": 0,
                "names": ["hero-desktop.png", "hero-phone.png", "hero-desktop.png"],
            }
            self.uploads: list[str] = []

        def upload_state(self, selector: str) -> dict:
            return dict(self.state)

        def set_input_files(self, selector: str, path: str) -> None:
            self.uploads.append(Path(path).name)
            self.state["names"] = list(self.state["names"]) + [Path(path).name]
            self.state["zone"] = f"Screenshots ({len(self.state['names'])}/5)"
            self.state["files"] = 1

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#drop-desktop":
                names = list(self.state["names"])
                names.remove("hero-desktop.png")
                self.state["names"] = names
                self.state["zone"] = f"Screenshots ({len(names)}/5)"

    page = Zone()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(files["hero-desktop.png"]), str(files["hero-phone.png"]), str(files["generated.png"])]
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert page.clicks == ["#drop-desktop", "#continue"]
    assert len(page.uploads) == 1
    assert page.state["zone"] == "Screenshots (3/5)"
    assert "#drop-phone" not in page.clicks
    assert "#drop-generated" not in page.clicks
    assert "upload not accepted" not in log["reason"]


def test_resume_keeps_a_longer_saved_value_and_meets_the_description_minimum():
    tagline = {"tag": "input", "type": "text", "label": "Tagline *", "nearby": "0/80", "selector": "#tagline", "value": "T" * 70}
    description = {"tag": "textarea", "label": "Description", "nearby": "120 min", "selector": "#description", "value": "D" * 341}
    intake = dict(INTAKE)
    intake["one_line"] = "o" * 70
    intake["description_short"] = "s" * 70
    intake["description_long"] = "L" * 341
    assert value_for_field(tagline, intake) == ""
    assert value_for_field(description, intake) == ""
    empty = {"tag": "textarea", "label": "Description", "nearby": "120 min", "selector": "#description", "value": "", "required": True}
    assert value_for_field(empty, intake) == "L" * 341
    short = {"tag": "textarea", "label": "Description", "nearby": "120 min", "selector": "#description", "value": "s" * 70, "required": True}
    assert value_for_field(short, intake) == "L" * 341


def test_screenshot_shortfall_still_continues_when_the_minimum_is_met(tmp_path: Path):
    from PIL import Image

    shots = []
    for name, color in (("hero-desktop.png", "blue"), ("hero-phone.png", "green"), ("generated.png", "white")):
        path = tmp_path / name
        Image.new("RGB", (2, 2), color).save(path)
        shots.append(path)

    class Stuck(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Screenshots (1/5)",
                [
                    {"tag": "input", "type": "file", "selector": "#zone", "label": "Screenshots", "required": True, "files": 0},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )
            self.state = {"zone": "Screenshots (1/5)", "files": 0, "names": ["hero-desktop.png"]}
            self.uploads: list[str] = []

        def upload_state(self, selector: str) -> dict:
            return dict(self.state)

        def set_input_files(self, selector: str, path: str) -> None:
            self.uploads.append(Path(path).name)

        def screenshot(self, path: str, full_page: bool = False) -> None:
            Path(path).write_bytes(b"png")

    page = Stuck()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(item) for item in shots]
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "next"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path,
    ).run_one(_directory(), intake)
    assert len(page.uploads) == 2
    assert "#continue" in page.clicks
    assert log["status"] != "blocked"
    assert "screenshots 1/3" in log["reason"]


def test_overlays_close_before_continue_and_the_proof_shot(tmp_path: Path):
    class Overlay(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 2",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )
            self.events: list[str] = []

        def dismiss_overlays(self) -> None:
            self.events.append("dismiss")

        def click(self, selector: str) -> None:
            self.events.append("click:" + selector)
            self.clicks.append(selector)

        def screenshot(self, path: str, full_page: bool = False) -> None:
            self.events.append("shot")
            Path(path).write_bytes(b"png")

    page = Overlay()
    DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "hold"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path,
    ).run_one(_directory(), INTAKE)
    assert page.events.index("dismiss") < page.events.index("click:#continue")
    assert page.events.index("shot") > page.events.index("dismiss")


def test_repaired_description_clicks_continue_again_and_skips_a_matching_slug():
    intake = dict(INTAKE)
    intake["one_line"] = "o" * 70
    intake["description_short"] = "s" * 70
    intake["description_long"] = "L" * 341

    class Form(TextPage):
        def fill(self, selector: str, value: str) -> None:
            self.fills.append((selector, value))
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = value
            if selector == "#description" and len(value) >= 120:
                self._text = "Step 1 of 4 ready"

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#continue":
                self._text = "Step 2 of 4 Classification and Discovery"
                self._fields = [{"tag": "input", "type": "text", "selector": "#note", "label": "Note", "value": "kept"}]

    page = Form(
        "Description must be at least 120 characters.",
        [
            {"tag": "textarea", "selector": "#description", "label": "Description", "nearby": "120 min", "value": "d" * 70, "required": True},
            {"tag": "input", "type": "text", "selector": "#slug", "label": "Slug", "value": "northwindnotes"},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
        ],
    )
    log = DirectoryRunner(
        page,
        CaptureModel(
            [
                {"action": "fill", "selector": "#slug", "value": "northwindnotes"},
                {"action": "fill", "selector": "#slug", "value": "northwindnotes"},
                {"action": "stop", "reason": "next"},
            ]
        ),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), intake)
    assert ("#description", "L" * 341) in page.fills
    assert ("#slug", "northwindnotes") not in page.fills
    assert page.clicks == ["#continue"]
    assert log["status"] != "blocked"
    assert "at least 120" not in log["reason"]


def test_blocked_reason_uses_the_final_screenshot_count():
    page = TextPage(
        "Screenshots (3/5)",
        [
            {"tag": "textarea", "selector": "#description", "label": "Description", "nearby": "120 min", "value": "D" * 341, "required": True},
            {"tag": "input", "type": "text", "selector": "#slug", "label": "Slug", "value": "northwindnotes"},
            {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "files": 0},
        ],
    )
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop"}]), allow_domains={"example-dir.com"})
    runner._intake = {"screenshot_urls": ["a", "b", "c"], "description_long": "D" * 341}
    runner._extra_notes = ["screenshots 0/3"]
    runner._validation = "Description must be at least 120 characters"
    reason = runner._reason_from_end_state(
        "repeat loop actions=fill #description, fill #slug upload=none step did not advance. Description must be at least 120 characters. missing: Description screenshots 0/3"
    )
    assert "screenshots 0/3" not in reason
    assert "at least 120" not in reason
    assert "70" not in reason


def test_classification_step_uses_intake_lists_and_free_pricing_only_when_free():
    fields = [
        {
            "tag": "input",
            "type": "text",
            "role": "combobox",
            "selector": "#uses",
            "label": "Use cases",
            "options": [{"label": "Notes"}, {"label": "CRM"}],
            "value": "",
        },
        {"tag": "input", "type": "text", "selector": "#audience", "label": "Target audience", "value": ""},
        {"tag": "input", "type": "radio", "selector": "#free", "label": "Free", "nearby": "Pricing", "text": "Free"},
        {"tag": "input", "type": "radio", "selector": "#paid", "label": "Paid", "nearby": "Pricing", "text": "Paid"},
        {
            "tag": "select",
            "selector": "#platforms",
            "label": "Platforms",
            "options": [{"label": "Web"}, {"label": "iOS"}],
            "value": "",
        },
        {"tag": "input", "type": "text", "selector": "#alts", "label": "Alternatives", "value": ""},
        {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
    ]
    page = TextPage("Step 2 of 4 Classification and Discovery", fields)
    page.picks: list[tuple[str, str]] = []
    page.select_option = lambda selector, choice: page.picks.append((selector, choice))
    intake = dict(INTAKE)
    intake["pricing_summary"] = "Free"
    intake["use_cases"] = ["Notes", "Teams"]
    intake["platforms"] = ["Web"]
    intake["alternatives"] = ["Notion", "Coda"]
    intake.pop("target_audience", None)
    DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "next"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert ("#uses", "Notes") in page.picks
    assert ("#uses", "Teams") not in page.picks
    assert ("#platforms", "Web") in page.picks
    assert ("#alts", "Notion, Coda") in page.fills
    assert "#audience" not in [item[0] for item in page.fills]
    assert page.clicks[0] == "#free"
    assert "#paid" not in page.clicks

    paid = TextPage(
        "Step 2 of 4 Classification and Discovery",
        [
            {"tag": "input", "type": "radio", "selector": "#free", "label": "Free", "nearby": "Pricing", "text": "Free"},
            {"tag": "input", "type": "radio", "selector": "#paid", "label": "Paid", "nearby": "Pricing", "text": "Paid"},
        ],
    )
    priced = dict(INTAKE)
    priced["pricing_summary"] = "Paid from $8 a month"
    DirectoryRunner(paid, CaptureModel([{"action": "stop", "reason": "next"}]), allow_domains={"example-dir.com"}).run_one(_directory(), priced)
    assert "#free" not in paid.clicks
    assert "#paid" not in paid.clicks


def test_resume_refills_empty_step_fields_and_does_not_retype_the_tagline(tmp_path: Path):
    from PIL import Image

    logo = tmp_path / "logo.png"
    shot = tmp_path / "shot.png"
    Image.new("RGB", (2, 2), "red").save(logo)
    Image.new("RGB", (2, 2), "blue").save(shot)
    tagline = "T" * 70
    intake = dict(INTAKE)
    intake["one_line"] = tagline
    intake["description_long"] = "L" * 341
    intake["category"] = "Sports"
    intake["logo_url"] = str(logo)
    intake["screenshot_urls"] = [str(shot)]

    class Draft(TextPage):
        def fill(self, selector: str, value: str) -> None:
            self.fills.append((selector, value))
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = value

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = choice
                    field["nearby"] = "Categories (1/3)"

        def set_input_files(self, selector: str, path: str) -> None:
            self.uploads.append(selector)
            for field in self._fields:
                if field.get("selector") == selector:
                    field["files"] = 1
                    if selector == "#shots":
                        field["nearby"] = "Screenshots (1/5)"

        def upload_state(self, selector: str) -> dict:
            for field in self._fields:
                if field.get("selector") == selector:
                    return {"zone": str(field.get("nearby") or field.get("text") or ""), "files": int(field.get("files") or 0), "names": []}
            return {"zone": "", "files": 0}

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#continue":
                self._text = "Thanks, you are submitted"
                self._fields = [{"tag": "p", "selector": "#done", "label": "Thanks", "text": "Thanks, you are submitted", "value": "Thanks, you are submitted"}]

    page = Draft(
        "Step 1 of 4",
        [
            {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "nearby": "70/80", "value": tagline, "required": True},
            {"tag": "textarea", "selector": "#description", "label": "Description", "nearby": "0/120 min", "value": "", "required": True},
            {
                "tag": "input",
                "type": "text",
                "selector": "#categories",
                "label": "Categories",
                "placeholder": "Search categories...",
                "nearby": "Categories (0/3)",
                "value": "",
                "required": True,
                "options": [{"label": "Sports"}, {"label": "Music"}],
            },
            {"tag": "input", "type": "file", "selector": "#logo", "label": "Logo", "text": "Drag and drop or click to upload", "files": 0},
            {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "files": 0, "required": True},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
        ],
    )
    page.picks = []
    page.uploads = []
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "fill", "selector": "#tagline", "value": tagline}, {"action": "stop", "reason": "loop"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), intake)
    assert ("#description", "L" * 341) in page.fills
    assert ("#tagline", tagline) not in page.fills
    assert ("#categories", "Sports") in page.picks
    assert "#logo" in page.uploads
    assert "#shots" in page.uploads
    assert "#continue" in page.clicks
    assert log["status"] != "blocked"


def test_a_valid_step_is_saved_with_continue_or_save_draft():
    ready = TextPage(
        "Step 1 of 4",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
        ],
    )

    def click(selector: str) -> None:
        ready.clicks.append(selector)
        if selector == "#continue":
            ready._text = "Thanks, you are submitted"

    ready.click = click
    log = DirectoryRunner(ready, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert ready.clicks == ["#continue"]
    assert log["status"] == "submitted"

    draft = TextPage(
        "Step 1 of 4",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
            {"tag": "button", "type": "button", "selector": "#save", "label": "Save draft", "text": "Save draft"},
        ],
    )
    DirectoryRunner(draft, CaptureModel([{"action": "stop", "reason": "done"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(),
        INTAKE,
    )
    assert draft.clicks == ["#save"]


def test_description_minimum_ignores_one_line_and_repairs_a_short_counter():
    assert scaled_step_cap(25, 2, 4) == 65
    assert scaled_step_cap(25, 20, 4) == 80
    assert scaled_step_cap(1, 5, 4) == 1
    one = "o" * 70
    long = "L" * 180
    field = {"tag": "textarea", "label": "Description", "nearby": "70/120 min", "maxlength": "250", "selector": "#description", "value": ""}
    intake = {"one_line": one, "description_short": "s" * 130, "description_long": long}
    assert description_for_field(field, intake) == long
    assert description_fill_value(field, intake, one) == long
    tagline = {"tag": "input", "label": "Tagline", "nearby": "0/80", "selector": "#tagline", "value": ""}
    assert description_for_field(tagline, intake) == one

    class Form(TextPage):
        def fill(self, selector: str, value: str) -> None:
            self.fills.append((selector, value))
            for item in self._fields:
                if item.get("selector") == selector:
                    item["value"] = value
                    item["nearby"] = f"{len(value)}/120 min"

    page = Form(
        "Description must be at least 120 characters.",
        [
            {"tag": "textarea", "selector": "#description", "label": "Description", "nearby": "70/120 min", "maxlength": "250", "value": one, "required": True},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
        ],
    )
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "fill", "selector": "#description", "value": one}, {"action": "stop", "reason": "next"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), intake)
    assert (page.fills[0][0], page.fills[0][1]) == ("#description", long)
    assert one not in [value for _, value in page.fills]
    assert "#continue" in page.clicks
    assert log["status"] != "blocked"
    assert "step cap reached" not in log["reason"]


def test_resume_uploads_files_before_text_and_records_a_trace(tmp_path: Path):
    from PIL import Image

    logo = tmp_path / "logo.png"
    shot = tmp_path / "shot.png"
    Image.new("RGB", (2, 2), "red").save(logo)
    Image.new("RGB", (2, 2), "blue").save(shot)
    proof = tmp_path / "proof"
    order: list[tuple[str, str]] = []

    class Draft(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4",
                [
                    {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "nearby": "70/80", "value": "T" * 70, "required": True},
                    {"tag": "textarea", "selector": "#description", "label": "Description", "nearby": "0/120 min", "value": "", "required": True},
                    {"tag": "input", "type": "file", "selector": "#logo", "label": "Logo", "text": "Drag and drop or click to upload", "files": 0},
                    {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "files": 0, "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )
            self.state = {"logo": {"files": 0, "zone": "Drag and drop or click to upload", "src": ""}, "shots": {"files": 0, "zone": "Screenshots (0/5)", "src": ""}}

        def fill(self, selector: str, value: str) -> None:
            order.append(("fill", selector))
            self.fills.append((selector, value))
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = value

        def set_input_files(self, selector: str, path: str) -> None:
            order.append(("upload", selector))
            if selector == "#logo":
                self.state["logo"] = {"files": 1, "zone": "Logo", "src": "https://cdn.example/logo.png"}
            if selector == "#shots":
                self.state["shots"] = {"files": 0, "zone": "Screenshots (1/5)", "src": ""}
            for field in self._fields:
                if field.get("selector") == selector:
                    field["files"] = 1
                    if selector == "#shots":
                        field["nearby"] = "Screenshots (1/5)"

        def upload_state(self, selector: str) -> dict:
            key = "logo" if selector == "#logo" else "shots"
            return dict(self.state[key])

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#continue":
                self._text = "Thanks, you are submitted"

    page = Draft()
    intake = dict(INTAKE)
    intake["one_line"] = "T" * 70
    intake["description_long"] = "L" * 180
    intake["logo_url"] = str(logo)
    intake["screenshot_urls"] = [str(shot)]
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=proof).run_one(
        _directory(),
        intake,
    )
    assert ("fill", "#description") in order
    assert ("upload", "#logo") in order
    assert ("upload", "#shots") in order
    assert order.index(("fill", "#description")) < order.index(("upload", "#logo"))
    assert order.index(("upload", "#logo")) < order.index(("upload", "#shots"))
    assert log["status"] != "blocked"
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[0]["phase"] == "scan"
    assert any(row["phase"] == "form-ready" for row in rows)
    upload = next(row for row in rows if row["action"] == "set_input_files")
    assert upload["file"]
    assert "counter_before" in upload and "elapsed" in upload and upload["selector"]


def test_two_stalled_uploads_stop_and_a_repeated_upload_is_still_a_loop(tmp_path: Path):
    from PIL import Image

    shot = tmp_path / "shot.png"
    Image.new("RGB", (2, 2), "white").save(shot)

    class Frozen(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Screenshots (0/5)",
                [{"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "files": 0, "required": True}],
            )
            self.uploads: list[str] = []

        def set_input_files(self, selector: str, path: str) -> None:
            self.uploads.append(Path(path).name)

        def upload_state(self, selector: str) -> dict:
            return {"files": 0, "zone": "Screenshots (0/5)", "src": ""}

    frozen = Frozen()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(shot)]
    stalled = DirectoryRunner(frozen, CaptureModel([{"action": "stop", "reason": "no"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert len(frozen.uploads) == 2
    assert stalled["status"] == "blocked"
    assert stalled["reason"].startswith("upload not accepted: Screenshots")
    assert "upload stalled:" in stalled["reason"]
    assert "counter 0->0" in stalled["reason"]

    class Moving(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4",
                [
                    {"tag": "textarea", "selector": "#description", "label": "Description", "nearby": "0/120 min", "value": "", "required": True},
                    {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "files": 0, "required": True},
                ],
            )
            self.count = 0

        def set_input_files(self, selector: str, path: str) -> None:
            self.count += 1

        def upload_state(self, selector: str) -> dict:
            return {"files": 0, "zone": f"Screenshots ({self.count}/5)", "src": ""}

    moving = Moving()
    intake["description_long"] = "L" * 180
    model = CaptureModel(
        [
            {"action": "upload", "selector": "#shots"},
            {"action": "upload", "selector": "#shots"},
            {"action": "upload", "selector": "#shots"},
            {"action": "stop", "reason": "again"},
        ]
    )
    looped = DirectoryRunner(moving, model, allow_domains={"example-dir.com"}, max_steps=25).run_one(_directory(), intake)
    assert looped["status"] == "blocked"
    assert looped["reason"].startswith("repeat loop")
    assert "upload" in looped["reason"]
    assert len(model.sent) <= 3


def _fast_clock(page: TextPage):
    page.now = 0

    def wait_seconds(seconds: float) -> None:
        page.now += float(seconds)

    page.wait_seconds = wait_seconds
    return lambda: page.now


def test_shell_waits_reloads_then_signs_in_before_upload(tmp_path: Path):
    from PIL import Image

    assert session_state([], "home", "https://example-dir.com/login") == "redirected to login"
    assert session_state(
        [{"tag": "button", "text": "?", "label": "Avatar", "avatar": True, "in_header": True}],
        "Avatar ?",
        "https://example-dir.com/submit",
    ) == "avatar placeholder"
    assert form_step_ready([{"tag": "input", "type": "file", "selector": "#s", "label": "Screenshots"}], "Screenshots (0/5)") is True
    assert form_is_shell([{"tag": "input", "type": "file", "selector": "#s", "label": "Logo", "busy": True}], "Step 1 of 4 Loading") is True
    assert form_step_ready([{"tag": "input", "type": "file", "selector": "#s", "label": "Logo", "busy": True}], "Step 1 of 4 Loading") is False

    logo = tmp_path / "logo.png"
    Image.new("RGB", (2, 2), "red").save(logo)
    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "example-dir.com", "listings@northwind.example", "stored-secret", confirmed=True)

    class Shell(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 1 of 4\nAvatar ?", [])
            self.phase = "shell"
            self.reloads = 0
            self.uploads: list[tuple[str, str]] = []
            self.signed_in = False

        def content(self) -> str:
            if self.phase == "login":
                return "Sign in"
            if self.phase == "ready":
                return "Step 1 of 4\nTagline"
            return "Step 1 of 4\nAvatar ?"

        def fields(self) -> list[dict]:
            if self.phase == "login":
                return [
                    {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
                    {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
                    {"tag": "button", "type": "submit", "selector": "#signin", "text": "Sign in", "label": "Sign in"},
                ]
            if self.phase == "ready":
                return [
                    {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "value": "T" * 70, "required": True},
                    {"tag": "input", "type": "file", "selector": "#logo", "label": "Logo", "nearby": "Logo (0/1)", "files": 0, "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "text": "Continue", "label": "Continue"},
                ]
            return [
                {"tag": "button", "type": "button", "selector": "#avatar", "text": "?", "label": "Avatar", "in_header": True, "avatar": True},
                {"tag": "input", "type": "file", "selector": "#logo", "label": "Logo", "nearby": "Logo (0/1)", "files": 0, "busy": True},
                {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "files": 0, "busy": True},
                {"tag": "button", "type": "button", "selector": "#next", "text": "Continue", "label": "Continue", "disabled": True},
            ]

        def reload(self) -> None:
            self.reloads += 1

        def goto(self, url: str) -> None:
            self.url = url
            if "login" in url:
                self.phase = "login"
            elif self.signed_in:
                self.phase = "ready"

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#signin":
                self.signed_in = True
                self.url = "https://example-dir.com/submit"
                self.phase = "ready"

        def set_input_files(self, selector: str, path: str) -> None:
            self.uploads.append((self.phase, selector))

        def upload_state(self, selector: str) -> dict:
            zone = "Logo (0/1)" if selector == "#logo" else "Screenshots (0/5)"
            return {"files": 0, "zone": zone, "src": "", "names": []}

    page = Shell()
    intake = dict(INTAKE)
    intake["one_line"] = "T" * 70
    intake["logo_url"] = str(logo)
    runner = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "the form looks done to me"}]),
        allow_domains={"example-dir.com"},
        credentials_path=secret,
    )
    runner.clock = _fast_clock(page)
    log = runner.run_one(_directory(), intake)
    assert page.reloads == 2
    assert "#signin" in page.clicks
    assert page.uploads
    assert {phase for phase, _selector in page.uploads} == {"ready"}
    assert len(page.uploads) == 2
    assert log["status"] == "blocked"
    assert "upload stalled:" in log["reason"]
    assert "counter 0->0" in log["reason"]
    assert log["status"] != "unverified"


def test_unrendered_form_is_blocked_with_the_session_state():
    class Shell(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 1 of 4 Loading skeleton", [])
            self.reloads = 0

        def content(self) -> str:
            return "Step 1 of 4 Loading skeleton"

        def fields(self) -> list[dict]:
            return [
                {"tag": "input", "type": "file", "selector": "#logo", "label": "Logo", "nearby": "Logo (0/1)", "files": 0, "busy": True},
                {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "files": 0, "busy": True},
            ]

        def reload(self) -> None:
            self.reloads += 1

        def set_input_files(self, selector: str, path: str) -> None:
            raise AssertionError("upload before the form was ready")

    page = Shell()
    model = CaptureModel([{"action": "stop", "reason": "I think this submitted"}])
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"})
    runner.clock = _fast_clock(page)
    log = runner.run_one(_directory(), INTAKE)
    assert page.reloads == 2
    assert log["status"] == "blocked"
    assert log["reason"].startswith("form did not render after 2 reloads")
    assert "session: loaded" in log["reason"]
    assert log["status"] != "unverified"
    assert model.sent == []


def test_signed_out_shell_blocks_when_saved_login_fails(tmp_path: Path):
    secret = tmp_path / "credentials.jsonl"
    write_credential(secret, "example-dir.com", "listings@northwind.example", "stored-secret", confirmed=True)

    class Shell(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 1 of 4 Loading", [])
            self.reloads = 0

        def content(self) -> str:
            if "login" in self.url:
                return "Sign in"
            return "Step 1 of 4 Loading"

        def fields(self) -> list[dict]:
            if "login" in self.url:
                return [{"tag": "p", "type": "button", "selector": "#note", "text": "Sign in", "label": "Sign in"}]
            return [
                {"tag": "a", "selector": "#signin-link", "text": "Sign in", "label": "Sign in", "href": "/login"},
                {"tag": "input", "type": "file", "selector": "#logo", "label": "Logo", "files": 0, "busy": True},
            ]

        def reload(self) -> None:
            self.reloads += 1

    page = Shell()
    runner = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "guess"}]),
        allow_domains={"example-dir.com"},
        credentials_path=secret,
    )
    runner.clock = _fast_clock(page)
    log = runner.run_one(_directory(), INTAKE)
    assert page.reloads == 2
    assert log["status"] == "blocked"
    assert log["reason"].startswith("saved credential was not submitted")
    assert "unverified" not in log["status"]


def test_five_idle_reads_reload_instead_of_asking_again(tmp_path: Path):
    class Quiet(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Product name",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "button", "type": "button", "selector": "#boost", "text": "Featured boost", "label": "Featured boost"},
                ],
            )
            self.reloads = 0

        def reload(self) -> None:
            self.reloads += 1

    page = Quiet()
    clicks = [{"action": "click", "selector": "#boost"} for _ in range(12)]
    clicks.append({"action": "stop", "reason": "still here"})
    model = CaptureModel(clicks)
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, proof_dir=tmp_path)
    log = runner.run_one(_directory(), INTAKE)
    assert page.reloads == 2
    assert log["status"] == "blocked"
    assert log["reason"].startswith("idle: no change after 2 reloads")
    assert "session:" in log["reason"]
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    phases = {row["phase"] for row in rows}
    assert "form-ready" in phases
    assert "idle" in phases
    assert "reload" in phases
    assert "session" in phases


def test_await_upload_polls_a_live_page_until_the_counter_moves():
    class Live(TextPage):
        _page = object()

        def __init__(self) -> None:
            super().__init__("Screenshots (0/5)", [])
            self.now = 0.0
            self.polls = 0

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def upload_state(self, selector: str) -> dict:
            self.polls += 1
            if self.now >= 15:
                return {"files": 1, "zone": "Screenshots (1/5)", "src": ""}
            return {"files": 1, "zone": "Screenshots (0/5)", "src": ""}

    page = Live()
    runner = DirectoryRunner(page, CaptureModel([]), allow_domains={"example-dir.com"})
    runner.clock = lambda: page.now
    runner._started = 0
    field = {"tag": "input", "type": "file", "label": "Screenshots", "selector": "#shots", "nearby": "Screenshots (0/5)"}
    after = runner._await_upload(field, "#shots", {"files": 1, "zone": "Screenshots (0/5)", "src": ""})
    assert page.now >= 15
    assert page.polls > 2
    assert "1/5" in str(after.get("zone"))


def test_screenshots_use_one_call_when_multiple_and_a_fresh_input_otherwise(tmp_path: Path):
    from PIL import Image

    first = tmp_path / "hero-desktop.png"
    second = tmp_path / "hero-phone.png"
    Image.new("RGB", (2, 2), "red").save(first)
    Image.new("RGB", (2, 2), "blue").save(second)

    class Multi(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Screenshots",
                [{"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "multiple": True, "files": 0}],
            )
            self.calls: list[tuple[str, list[str]]] = []

        def set_input_files(self, selector: str, path) -> None:
            paths = path if isinstance(path, list) else [path]
            self.calls.append((selector, list(paths)))
            self._fields[0]["nearby"] = "Screenshots (2/5)"

        def upload_state(self, selector: str) -> dict:
            zone = "Screenshots (2/5)" if self.calls else "Screenshots (0/5)"
            return {"files": 2 if self.calls else 0, "zone": zone, "src": ""}

    multi = Multi()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = [str(first), str(second)]
    DirectoryRunner(multi, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert len(multi.calls) == 1
    assert len(multi.calls[0][1]) == 2

    class Single(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Screenshots",
                [{"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "multiple": False, "files": 0}],
            )
            self.markers = ["[data-dsk-file=\"1\"]", "[data-dsk-file=\"2\"]"]
            self.used: list[str] = []

        def locate_file_input(self, selector: str) -> str:
            if not self.markers:
                return "[data-dsk-file=\"2\"]"
            return self.markers.pop(0)

        def set_input_files(self, selector: str, path: str) -> None:
            self.used.append(selector)
            self._fields[0]["nearby"] = f"Screenshots ({len(self.used)}/5)"

        def upload_state(self, selector: str) -> dict:
            count = len(self.used)
            return {"files": count, "zone": f"Screenshots ({count}/5)", "src": ""}

    single = Single()
    DirectoryRunner(single, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert single.used == ['[data-dsk-file="1"]', '[data-dsk-file="2"]']


def test_optional_step_clicks_continue_and_saves_step_proof(tmp_path: Path):
    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 2 of 4 Classification and Discovery",
                [
                    {"tag": "input", "type": "text", "selector": "#uses", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""},
                    {"tag": "input", "type": "text", "selector": "#audience", "label": "Target audience", "nearby": "Target audience (0/3)", "value": ""},
                    {"tag": "input", "type": "radio", "selector": "#free", "label": "Pricing Free", "text": "Free", "checked": True},
                    {"tag": "input", "type": "text", "selector": "#platforms", "label": "Platforms", "nearby": "Platforms (0/5)", "value": ""},
                    {"tag": "input", "type": "text", "selector": "#alts", "label": "Alternatives", "nearby": "Alternatives (0/5)", "value": ""},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )

        def screenshot(self, path: str, full_page: bool = True) -> None:
            Path(path).write_bytes(b"png")

    page = Step()
    model = CaptureModel([{"action": "stop", "reason": "still here"} for _ in range(12)])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, proof_dir=tmp_path).run_one(_directory(), INTAKE)
    assert page.clicks == ["#continue"]
    assert len(model.sent) <= 3
    assert (tmp_path / "step-2.png").is_file()
    assert "Step 2 of 4" in (tmp_path / "step-2.txt").read_text(encoding="utf-8")
    assert log["status"] != "blocked"


def test_three_quiet_reads_block_when_a_required_field_stays_empty():
    class Stuck(TextPage):
        def fields(self) -> list[dict]:
            return [
                {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "", "required": True},
                {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
            ]

        def fill(self, selector: str, value: str) -> None:
            self.fills.append((selector, value))

    page = Stuck("Step 2 of 4", [])
    model = CaptureModel([{"action": "stop", "reason": "loop"}])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert log["status"] == "blocked"
    assert log["reason"].startswith("missing: Product name")
    assert model.sent == []
    assert page.clicks == []


def test_checklist_tick_counts_as_an_upload_and_a_later_step_drops_the_stall_note():
    runner = DirectoryRunner(TextPage("Step 2 of 4 Classification", []), CaptureModel([]), allow_domains={"example-dir.com"})
    field = {"tag": "input", "type": "file", "label": "Screenshots", "selector": "#shots"}
    before = {"zone": "Screenshots (0/5)", "ticks": 0, "thumbs": 0, "previews": 0, "src": ""}
    after = {"zone": "Screenshots (0/5)", "ticks": 1, "thumbs": 0, "previews": 0, "src": ""}
    assert runner._upload_moved(field, before, after) is True
    runner._extra_notes = ["upload stalled: hero-desktop.png counter 0->0"]
    runner._last_visible = "Step 2 of 4 Classification"
    runner._fields = []
    reason = runner._reason_from_end_state("upload stalled: hero-desktop.png counter 0->0")
    assert "upload stalled" not in reason


def test_story_step_uses_intake_and_launch_week_picks_the_earliest_free_option():
    assert is_deal_skipped()
    story = TextPage(
        "Step 3 of 4 Story, links and FAQ",
        [
            {"tag": "textarea", "type": "textarea", "selector": "#note", "label": "Maker note", "value": ""},
            {"tag": "input", "type": "text", "selector": "#deal", "label": "Launch deal", "value": ""},
            {"tag": "input", "type": "text", "selector": "#x", "label": "X", "value": ""},
            {"tag": "textarea", "type": "textarea", "selector": "#faq", "label": "FAQ", "value": ""},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
        ],
    )
    intake = dict(INTAKE)
    intake["maker_note"] = "Built for small teams."
    intake["social"] = {"x": "https://x.com/northwind"}
    intake["faq"] = "We reply within a day."
    DirectoryRunner(story, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert ("#note", "Built for small teams.") in story.fills
    assert ("#x", "https://x.com/northwind") in story.fills
    assert ("#faq", "We reply within a day.") in story.fills
    assert all(selector != "#deal" for selector, _value in story.fills)
    assert "#continue" in story.clicks

    weeks = [
        {"tag": "button", "type": "button", "selector": "#mar", "label": "Week of Mar 20", "text": "Week of Mar 20"},
        {"tag": "button", "type": "button", "selector": "#jan", "label": "Week of Jan 6", "text": "Week of Jan 6"},
        {"tag": "button", "type": "button", "selector": "#paid", "label": "Featured week of Jan 2", "text": "Featured week of Jan 2"},
    ]
    assert earliest_free_launch_week(weeks, "Step 4 of 4 Launch schedule") == "#jan"
    paid_weeks = [
        {"tag": "button", "type": "button", "selector": "#a", "label": "Featured week of Jan 2", "text": "Featured week of Jan 2"},
        {"tag": "button", "type": "button", "selector": "#b", "label": "Premium week of Feb 1", "text": "Premium week of Feb 1"},
    ]
    assert earliest_free_launch_week(paid_weeks, "Launch schedule") == "paid only"
    page = TextPage("Step 4 of 4 Launch schedule", weeks + [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"}])
    DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert page.clicks[0] == "#jan"
    only_paid = TextPage("Step 4 of 4 Launch schedule", paid_weeks)
    log = DirectoryRunner(only_paid, CaptureModel([{"action": "stop", "reason": "pay"}]), allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert log["status"] == "needs-human"
    assert log["reason"] == "paid only"


def is_deal_skipped() -> bool:
    from completion import value_for_field

    assert value_for_field({"tag": "input", "type": "text", "label": "Launch deal", "value": ""}, INTAKE) == ""
    assert empty_required_names(
        [{"tag": "input", "type": "text", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""}],
        INTAKE,
        "Step 2 of 4",
    ) == []
    assert step_is_complete(
        [
            {"tag": "input", "type": "text", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""},
            {"tag": "button", "type": "button", "label": "Continue", "text": "Continue"},
        ],
        INTAKE,
        "Step 2 of 4",
    )
    return True


def test_step_two_optional_chips_click_free_then_continue(tmp_path: Path):
    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 2 of 4 Classification and Discovery",
                [
                    {"tag": "input", "type": "text", "selector": "#uses", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""},
                    {"tag": "input", "type": "text", "selector": "#audience", "label": "Target audience", "nearby": "Target audience (0/3)", "value": ""},
                    {"tag": "input", "type": "radio", "selector": "#free", "label": "Free", "text": "Free", "checked": False},
                    {"tag": "input", "type": "radio", "selector": "#freemium", "label": "Freemium", "text": "Freemium", "checked": False},
                    {"tag": "input", "type": "radio", "selector": "#sub", "label": "Subscription", "text": "Subscription", "checked": False},
                    {"tag": "input", "type": "radio", "selector": "#once", "label": "One-time", "text": "One-time", "checked": False},
                    {"tag": "input", "type": "radio", "selector": "#paid", "label": "Paid", "text": "Paid", "checked": False},
                    {"tag": "input", "type": "text", "selector": "#platforms", "label": "Platforms", "nearby": "Platforms (0/5)", "value": ""},
                    {"tag": "input", "type": "text", "selector": "#alts", "label": "Alternatives", "nearby": "Alternatives (0/5)", "value": ""},
                    {
                        "tag": "button",
                        "type": "button",
                        "selector": "#continue",
                        "label": "Continue",
                        "text": "Continue",
                        "opacity": "0",
                        "aria_hidden": True,
                    },
                ],
            )

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#free":
                for field in self._fields:
                    if field.get("selector") == "#free":
                        field["checked"] = True
            if selector == "#continue":
                self._text = "Step 3 of 4 Story, links and FAQ"

        def screenshot(self, path: str, full_page: bool = True) -> None:
            Path(path).write_bytes(b"png")

    page = Step()
    intake = dict(INTAKE)
    intake["pricing_summary"] = "Free"
    model = CaptureModel([{"action": "stop", "reason": "idle"} for _ in range(30)])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, proof_dir=tmp_path).run_one(_directory(), intake)
    assert page.clicks[:2] == ["#free", "#continue"]
    assert "#paid" not in page.clicks
    assert "#freemium" not in page.clicks
    assert "step cap reached" not in log["reason"]
    assert len(model.sent) < 10
    assert (tmp_path / "step-2.png").is_file()


def test_faded_continue_button_is_still_listed(tmp_path: Path):
    page_path = tmp_path / "fade.html"
    page_path.write_text(
        """<!DOCTYPE html><html><body>
        <main style="opacity:0.2">
          <button id="go" style="opacity:0" aria-hidden="true">Continue</button>
          <input id="name" value="Northwind Notes">
        </main>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(page_path.as_uri())
        found = page.fields()
        browser.close()
    assert any(item.get("selector") == "#go" for item in found)


def test_transition_wait_stops_when_the_panel_is_opaque():
    class Fading(TextPage):
        _page = object()

        def __init__(self) -> None:
            super().__init__("Step 2 of 4", [])
            self.now = 0.0

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def panel_settled(self) -> bool:
            return self.now >= 1

    page = Fading()
    runner = DirectoryRunner(page, CaptureModel([]), allow_domains={"example-dir.com"})
    runner.clock = lambda: page.now
    runner._wait_for_transition()
    assert 1 <= page.now < 3


def test_ten_reads_on_one_step_block_with_the_step_name():
    class Loop(TextPage):
        def fields(self) -> list[dict]:
            return [
                {"tag": "input", "type": "text", "selector": "#serial", "label": "Serial number", "value": "", "required": True},
                {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
            ]

    page = Loop("Step 2 of 4 Classification", [])
    model = CaptureModel([{"action": "fill", "selector": "#serial", "value": "not-from-intake"} for _ in range(30)])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 2:")
    assert "Serial number" in log["reason"] or "Continue not clicked" in log["reason"]
    assert len(model.sent) <= 10


def test_launch_week_picks_the_earliest_free_date_and_skips_standard():
    fields = [
        {"tag": "button", "type": "button", "selector": "#std", "label": "Standard", "text": "Standard $4.50 one-time"},
        {"tag": "button", "type": "button", "selector": "#jan", "label": "Free", "text": "Free week of January 2028"},
        {"tag": "button", "type": "button", "selector": "#dec", "label": "Free", "text": "Free week of December 2027"},
    ]
    visible = "Step 4 of 4 Launch schedule. Free launches are booked through December 2027. Standard is $4.50 one-time."
    assert earliest_free_launch_week(fields, visible) == "#dec"
    page = TextPage(visible, fields)
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"})
    log = runner.run_one(_directory(), INTAKE)
    assert page.clicks[0] == "#dec"
    assert "#std" not in page.clicks
    assert "December 2027" in (getattr(runner, "_launch_choice", "") or log["reason"])


def test_stale_continue_marker_uses_the_visible_button_and_skips_checked_free():
    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 2 of 4")
            self.phase = "step2"
            self.reloads = 0
            self.role_clicks: list[str] = []

        def content(self) -> str:
            if self.phase == "step2":
                return "Step 2 of 4 Classification and Discovery"
            return "Step 3 of 4 Story"

        def fields(self) -> list[dict]:
            if self.phase != "step2":
                return [{"tag": "input", "type": "text", "selector": "#note", "label": "Note", "value": "kept"}]
            return [
                {"tag": "input", "type": "text", "selector": "#uses", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""},
                {"tag": "input", "type": "text", "selector": "#audience", "label": "Target audience", "nearby": "Target audience (0/3)", "value": ""},
                {"tag": "input", "type": "radio", "selector": '[data-dsk="12"]', "label": "Free", "text": "Free", "checked": False},
                {"tag": "input", "type": "text", "selector": "#platforms", "label": "Platforms", "nearby": "Platforms (0/5)", "value": ""},
                {"tag": "input", "type": "text", "selector": "#alts", "label": "Alternatives", "nearby": "Alternatives (0/5)", "value": ""},
                {"tag": "button", "type": "button", "selector": '[data-dsk="30"]', "label": "Continue", "text": "Continue"},
            ]

        def checked_state(self, selector: str):
            self.checked_reads.append(selector) if hasattr(self, "checked_reads") else None
            return True if "12" in selector else None

        def click_named(self, name: str) -> bool:
            self.role_clicks.append(name)
            if name.lower() == "continue":
                self.phase = "step3"
                return True
            return False

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            raise TimeoutError("Timeout 8000ms exceeded")

        def reload(self) -> None:
            self.reloads += 1
            self.phase = "step1"

    page = Step()
    page.checked_reads = []
    intake = dict(INTAKE)
    intake["pricing_summary"] = "Free"
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "idle"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), intake
    )
    assert page.role_clicks == ["continue"]
    assert page.clicks == []
    assert page.reloads == 0
    assert page.phase == "step3"
    assert "TimeoutError" not in log["reason"]
    assert "data-dsk" not in log["reason"]


def test_continue_click_failure_names_the_step_and_does_not_reload():
    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 2 of 4",
                [
                    {"tag": "input", "type": "text", "selector": "#uses", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""},
                    {"tag": "input", "type": "radio", "selector": '[data-dsk="12"]', "label": "Free", "text": "Free", "checked": True},
                    {"tag": "button", "type": "button", "selector": '[data-dsk="30"]', "label": "Continue", "text": "Continue"},
                ],
            )
            self.reloads = 0
            self.role_clicks: list[str] = []

        def click_named(self, name: str) -> bool:
            self.role_clicks.append(name)
            return False

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            raise TimeoutError("Timeout 8000ms exceeded.\nCall log:\nwaiting for locator(\"[data-dsk=30]\")")

        def reload(self) -> None:
            self.reloads += 1

    page = Step()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "idle"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 2: Continue could not be clicked")
    assert "TimeoutError" not in log["reason"]
    assert "data-dsk" not in log["reason"]
    assert page.clicks == []
    assert page.role_clicks == ["continue", "continue"]
    assert page.reloads == 0


def test_failed_click_on_an_earlier_step_clicks_continue_through_it():
    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 2 of 4")
            self.phase = "step2"
            self.reloads = 0
            self.role_clicks: list[str] = []

        def content(self) -> str:
            return {"step2": "Step 2 of 4 Classification", "step1": "Step 1 of 4 Details", "step3": "Step 3 of 4 Story"}[self.phase]

        def fields(self) -> list[dict]:
            if self.phase == "step1":
                return [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ]
            if self.phase == "step3":
                return [{"tag": "input", "type": "text", "selector": "#note", "label": "Note", "value": "kept"}]
            return [
                {"tag": "input", "type": "text", "selector": "#uses", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""},
                {"tag": "input", "type": "radio", "selector": "#free", "label": "Free", "text": "Free", "checked": True},
                {"tag": "button", "type": "button", "selector": '[data-dsk="30"]', "label": "Continue", "text": "Continue"},
            ]

        def click_named(self, name: str) -> bool:
            self.role_clicks.append(name)
            if self.phase == "step2":
                self.phase = "step1"
                raise TimeoutError("Timeout 8000ms exceeded")
            if self.phase == "step1" and name.lower() == "continue":
                self.phase = "step3"
                return True
            return False

        def reload(self) -> None:
            self.reloads += 1
            self.phase = "step1"

    page = Step()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "idle"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert page.reloads == 0
    assert page.phase == "step3"
    assert page.role_clicks == ["continue", "continue"]
    assert log["status"] != "blocked"
    assert "TimeoutError" not in log["reason"]


def test_visible_continue_button_is_clicked_by_role(tmp_path: Path):
    page_path = tmp_path / "continue.html"
    page_path.write_text(
        """<!DOCTYPE html><html><body>
        <button id="stale" hidden>Continue</button>
        <button id="live">Continue</button>
        <input id="free" type="radio" aria-checked="true">
        <script>
          document.getElementById("live").addEventListener("click", () => {
            document.body.dataset.picked = "live";
          });
          document.getElementById("stale").addEventListener("click", () => {
            document.body.dataset.picked = "stale";
          });
        </script>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(page_path.as_uri())
        clicked = page.click_named("continue")
        picked = raw.evaluate("() => document.body.dataset.picked")
        checked = page.checked_state("#free")
        browser.close()
    assert clicked is True
    assert picked == "live"
    assert checked is True


def test_sidebar_and_next_hint_are_not_clicked_and_the_click_is_traced(tmp_path: Path):
    class Step(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#continue":
                self._text = "Step 3 of 4 Story, links and FAQ"

    page = Step(
        "Step 2 of 4 Classification and Discovery. Next: Story, links & FAQ",
        [
            {"tag": "a", "selector": "#edit", "label": "Completed edit", "text": "Completed edit", "in_sidebar": True},
            {"tag": "button", "type": "button", "selector": "#back", "label": "Back", "text": "Back"},
            {"tag": "button", "type": "button", "selector": "#hint", "label": "Next: Story, links & FAQ", "text": "Next: Story, links & FAQ"},
            {"tag": "button", "type": "button", "selector": "#prev", "label": "Previous", "text": "Previous", "in_stepper": True},
            {"tag": "input", "type": "text", "selector": "#uses", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
        ],
    )
    proof = tmp_path / "proof"
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "idle"}]), allow_domains={"example-dir.com"}, proof_dir=proof).run_one(
        _directory(), dict(INTAKE)
    )
    assert page.clicks == ["#continue"]
    assert log["status"] != "blocked"
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    click = next(row for row in rows if row.get("phase") == "click" and row.get("action") == "click")
    assert click["name"].lower() == "continue"
    assert click["tag"] == "button"
    assert "2" in click["step_before"]
    assert "3" in click["step_after"]


def test_pricing_select_and_combobox_already_free_are_left_alone():
    class Step(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#continue":
                self._text = "Step 3 of 4 Story"

    page = Step(
        "Step 2 of 4 Classification and Discovery",
        [
            {"tag": "select", "type": "select", "selector": "#price", "label": "Pricing", "value": "free", "text": "Free", "options": [{"label": "Free", "value": "free", "selected": True}, {"label": "Paid", "value": "paid"}]},
            {"tag": "div", "role": "combobox", "type": "combobox", "selector": "#plan", "label": "Pricing options", "value": "Free", "text": "Free"},
            {"tag": "button", "type": "button", "selector": "#free-btn", "label": "Free", "text": "Free"},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_form": True},
        ],
    )
    intake = dict(INTAKE)
    intake["pricing_summary"] = "Free"
    DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "idle"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert page.clicks == ["#continue"]


def test_regression_to_a_finished_step_does_not_upload_again(tmp_path: Path):
    from PIL import Image

    shots = []
    for name in ("a.png", "b.png", "c.png"):
        path = tmp_path / name
        Image.new("RGB", (2, 2), "blue").save(path)
        shots.append(str(path))

    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 2 of 4")
            self.phase = "step2"
            self.uploads: list[str] = []

        def content(self) -> str:
            return {"step2": "Step 2 of 4 Classification", "step1": "Step 1 of 4 Details", "step3": "Step 3 of 4 Story"}[self.phase]

        def fields(self) -> list[dict]:
            if self.phase == "step1":
                return [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "files": 0, "multiple": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ]
            if self.phase == "step3":
                return [{"tag": "input", "type": "text", "selector": "#note", "label": "Note", "value": "kept"}]
            return [
                {"tag": "a", "selector": "#edit", "label": "Completed edit", "text": "Completed edit", "in_sidebar": True},
                {"tag": "input", "type": "text", "selector": "#uses", "label": "Use cases", "nearby": "Use cases (0/3)", "value": ""},
                {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
            ]

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#edit":
                self.phase = "step1"
            elif selector == "#continue" and self.phase == "step2":
                self.phase = "step1"
            elif selector == "#continue" and self.phase == "step1":
                self.phase = "step3"

        def set_input_files(self, selector: str, files) -> None:
            self.uploads.append(selector)

        def upload_state(self, selector: str) -> dict:
            return {"zone": "Screenshots (0/5)", "files": 0, "names": []}

    page = Step()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = shots
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "idle"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert page.clicks == ["#continue", "#continue"]
    assert "#edit" not in page.clicks
    assert page.uploads == []
    assert page.phase == "step3"
    assert log["status"] != "blocked"


def test_screenshot_counter_at_target_skips_another_upload(tmp_path: Path):
    from PIL import Image

    shots = []
    for name in ("a.png", "b.png", "c.png"):
        path = tmp_path / name
        Image.new("RGB", (2, 2), "red").save(path)
        shots.append(str(path))

    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (3/5)", "files": 3, "multiple": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )
            self.uploads: list[str] = []

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#continue":
                self._text = "Step 2 of 4 Classification"

        def set_input_files(self, selector: str, files) -> None:
            self.uploads.append(selector)

        def upload_state(self, selector: str) -> dict:
            return {"zone": "Screenshots (3/5) a.png b.png c.png", "files": 3, "names": ["a.png", "b.png", "c.png"]}

        def input_multiple(self, selector: str) -> bool:
            return True

    page = Step()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = shots
    DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "idle"}]), allow_domains={"example-dir.com"}).run_one(_directory(), intake)
    assert page.uploads == []
    assert page.clicks == ["#continue"]


def test_upload_playwright_timeout_is_a_step_reason(tmp_path: Path):
    from PIL import Image

    shots = []
    for name in ("a.png", "b.png"):
        path = tmp_path / name
        Image.new("RGB", (2, 2), "green").save(path)
        shots.append(str(path))

    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 2 of 4 Classification",
                [
                    {"tag": "input", "type": "file", "selector": "#shots", "label": "Screenshots", "nearby": "Screenshots (0/5)", "files": 0, "multiple": True, "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )

        def set_input_files(self, selector: str, files) -> None:
            raise TimeoutError('Timeout 8000ms exceeded.\nCall log:\nwaiting for locator("[data-dsk=37]")')

        def upload_state(self, selector: str) -> dict:
            return {"zone": "Screenshots (0/5)", "files": 0}

        def input_multiple(self, selector: str) -> bool:
            return True

    page = Step()
    intake = dict(INTAKE)
    intake["screenshot_urls"] = shots
    proof = tmp_path / "proof"
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "idle"}]), allow_domains={"example-dir.com"}, proof_dir=proof).run_one(
        _directory(), intake
    )
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 2:")
    assert "Timeout" not in log["reason"]
    assert "data-dsk" not in log["reason"]
    assert "Call log" not in log["reason"]
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any("Timeout" in str(row.get("file") or "") for row in rows)


def test_form_continue_is_clicked_instead_of_the_sidebar_continue(tmp_path: Path):
    page_path = tmp_path / "wizard.html"
    page_path.write_text(
        """<!DOCTYPE html><html><body>
        <aside><button id="side" type="button">Continue</button><a id="edit">Completed edit</a></aside>
        <form>
          <select id="price"><option selected>Free</option><option>Paid</option></select>
          <button id="go" type="button">Continue</button>
        </form>
        <script>
          document.getElementById("go").addEventListener("click", () => { document.body.dataset.picked = "go"; });
          document.getElementById("side").addEventListener("click", () => { document.body.dataset.picked = "side"; });
        </script>
        </body></html>""",
        encoding="utf-8",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto(page_path.as_uri())
        found = {item.get("selector") for item in page.fields()}
        info = page.click_advance()
        picked = raw.evaluate("() => document.body.dataset.picked")
        browser.close()
    assert "#go" in found
    assert "#side" not in found
    assert "#edit" not in found
    assert info["name"] == "Continue"
    assert picked == "go"


def test_unmapped_faq_chip_is_not_clicked_and_step_three_proof_is_saved(tmp_path: Path):
    class Step(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)

        def screenshot(self, path: str, full_page: bool = True) -> None:
            Path(path).write_bytes(b"png")

    page = Step(
        "Step 3 of 4 Story, links and FAQ",
        [
            {"tag": "textarea", "selector": "#note", "label": "Maker note", "value": ""},
            {"tag": "button", "type": "button", "selector": "#chip", "label": "+ Is there a free plan or trial?", "text": "+ Is there a free plan or trial?"},
            {"tag": "button", "type": "button", "selector": "#add", "label": "Add question", "text": "Add question"},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
        ],
    )
    proof = tmp_path / "proof"
    model = CaptureModel([{"action": "click", "selector": "#chip"}, {"action": "stop", "reason": "done"}])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, proof_dir=proof).run_one(_directory(), dict(INTAKE))
    assert "#chip" not in page.clicks
    assert "#add" not in page.clicks
    assert "#continue" in page.clicks
    assert model.sent
    assert all("#chip" not in [item.get("selector") for item in sent["form_fields"]] for sent in model.sent)
    assert all("#add" not in [item.get("selector") for item in sent["form_fields"]] for sent in model.sent)
    assert (proof / "step-3-arrive.png").is_file()
    assert (proof / "step-3-arrive.txt").is_file()
    assert log["status"] != "blocked"


def test_faq_chip_that_sends_the_wizard_backward_is_blocked_and_not_clicked_again():
    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 3 of 4 Story, links and FAQ")
            self.phase = "step3"

        def content(self) -> str:
            if str(self._text).startswith("Thanks"):
                return self._text
            if self.phase == "step1":
                return "Step 1 of 4 Details"
            return "Step 3 of 4 Story, links and FAQ"

        def fields(self) -> list[dict]:
            if self.phase == "step1":
                return [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ]
            return [
                {"tag": "input", "type": "text", "selector": "#serial", "label": "Serial number", "value": "", "required": True},
                {"tag": "button", "type": "button", "selector": "#chip", "label": "+ Is there a free plan or trial?", "text": "+ Is there a free plan or trial?"},
                {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
            ]

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#chip":
                self.phase = "step1"
            elif selector == "#continue" and self.phase == "step1":
                self._text = "Thanks, you are submitted"

    page = Step()
    intake = dict(INTAKE)
    intake["faq"] = "Is there a free plan or trial?"
    model = CaptureModel(
        [
            {"action": "click", "selector": "#chip"},
            {"action": "click", "selector": "#chip"},
            {"action": "stop", "reason": "done"},
        ]
    )
    runner = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, proof_dir=None)
    log = runner.run_one(_directory(), intake)
    assert page.clicks == ["#chip", "#continue"]
    assert any(name.startswith("+ is there") for name in runner._click_blocklist)
    assert log["status"] == "submitted"


def test_step_label_settles_before_it_is_recorded_as_step_after():
    class Flicker(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Details",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )
            self.now = 0.0

        def content(self) -> str:
            if not self.clicks:
                return "Step 1 of 4 Details"
            if self.now < 0.3:
                return "Step 2 of 4 Classification"
            if self.now < 1.0:
                return "Step 1 of 4 Details"
            return "Step 2 of 4 Classification"

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)

    page = Flicker()
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"})
    runner.clock = lambda: page.now
    runner._last_visible = "Step 1 of 4 Details"
    runner._active_step = 1
    runner._selector_names = {"#continue": "Continue"}
    runner._fields = page.fields()
    runner._perform_click("#continue")
    assert page.clicks == ["#continue"]
    assert page.now >= 1.0


def test_advance_waits_for_a_settled_panel_then_retries_and_presses_enter(tmp_path: Path):
    class Slow(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 2 of 4 Classification",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
                ],
            )
            self.now = 0.0
            self.enters = 0
            self.reloads = 0
            self.heading = "Step 2 of 4"

        def content(self) -> str:
            return "Step 1 of 4 leftover " + self.heading

        def step_heading(self) -> str:
            return self.heading

        def advance_ready(self) -> bool:
            return self.now >= 2

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append((selector, round(self.now, 1)))

        def press_enter_advance(self) -> dict:
            self.enters += 1
            return {"role": "button", "name": "Continue", "tag": "button"}

        def reload(self) -> None:
            self.reloads += 1

        def screenshot(self, path: str, full_page: bool = True) -> None:
            Path(path).write_bytes(b"png")

    page = Slow()
    proof = tmp_path / "proof"
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=proof)
    runner.clock = lambda: page.now
    log = runner.run_one(_directory(), dict(INTAKE))
    assert page.clicks
    assert page.clicks[0][1] >= 2
    assert len(page.clicks) == 3
    assert page.enters == 1
    assert page.reloads == 0
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 2:")
    assert "clicked 4 times" in log["reason"]
    assert "page still on step 2" in log["reason"]
    times = [item[1] for item in page.clicks]
    assert times[1] - times[0] >= 3.4
    assert times[2] - times[1] >= 3.4
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    clicks = [row for row in rows if row.get("phase") == "click" and row.get("action") == "click"]
    assert [row.get("attempt") for row in clicks] == [1, 2, 3, 4]
    assert all(str(row.get("heading", "")).startswith("Step 2") for row in clicks)
    assert all(str(row.get("step_before", "")).startswith("Step 2") for row in clicks)
    assert any(row.get("phase") == "block" and row.get("file") == "stayed" for row in rows)


def test_repeat_continue_on_the_same_step_stops_at_two(tmp_path: Path):
    class Stuck(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Details",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
                ],
            )

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            for field in self._fields:
                if field.get("selector") == "#name":
                    field["value"] = str(field.get("value") or "") + "x"

    page = Stuck()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=tmp_path).run_one(
        _directory(), dict(INTAKE)
    )
    assert page.clicks == ["#continue", "#continue"]
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 1:")
    assert "clicked twice" in log["reason"]


def test_model_continue_uses_the_named_button_and_the_failure_names_step_three():
    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Story, links and FAQ",
                [
                    {"tag": "input", "type": "text", "selector": "#serial", "label": "Serial number", "value": "", "required": True},
                    {"tag": "button", "type": "button", "selector": '[data-dsk="35"]', "label": "Continue", "text": "Continue"},
                ],
            )
            self.role_clicks: list[str] = []

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            raise TimeoutError("Timeout 8000ms exceeded waiting for [data-dsk=35]")

        def click_named(self, name: str) -> bool:
            self.role_clicks.append(name)
            self._text = "Step 1 of 4 Details"
            raise TimeoutError("Timeout 8000ms exceeded waiting for [data-dsk=35]")

    page = Step()
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "click", "selector": '[data-dsk="35"]'}, {"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), dict(INTAKE))
    assert page.clicks == []
    assert page.role_clicks
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 3:")
    assert "data-dsk" not in log["reason"]
    assert "Timeout" not in log["reason"]


def test_required_tagline_is_filled_from_one_line_and_stays_in_the_form():
    long_line = "S" * 90
    sized = dict(INTAKE)
    sized["one_line"] = long_line
    for label in ("Tagline", "Short description", "One-liner", "Headline"):
        field = {
            "tag": "input",
            "type": "text",
            "label": label,
            "nearby": "0/80",
            "selector": "#tag",
            "value": "",
            "required": True,
        }
        assert value_for_field(field, sized) == "S" * 80
        assert is_suggestion_chip(field) is False
    page = TextPage(
        "Step 1 of 4 Details",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "", "required": True},
            {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "nearby": "0/80", "value": "", "required": True},
            {"tag": "button", "type": "button", "selector": "#chip", "label": "+ Is there a free plan or trial?", "text": "+ Is there a free plan or trial?"},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
        ],
    )
    kept = DirectoryRunner(page, CaptureModel([]), allow_domains={"example-dir.com"})._usable_fields(page.fields(), INTAKE)
    assert any(item.get("selector") == "#tagline" for item in kept)
    assert all(item.get("selector") != "#chip" for item in kept)
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert ("#tagline", INTAKE["one_line"]) in page.fills
    assert "#chip" not in page.clicks
    assert "missing: Tagline" not in log["reason"]
    assert not str(log["reason"]).startswith("step did not advance")


def test_arrival_proof_waits_until_the_form_is_rendered(tmp_path: Path):
    class Shell(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 1 of 4 loading skeleton")
            self.reads = 0

        def fields(self) -> list[dict]:
            self.reads += 1
            if self.reads < 3:
                return [{"tag": "a", "selector": "#ava", "text": "?", "label": "?", "avatar": True, "in_header": True}]
            self._text = "Step 1 of 4 Details"
            return [
                {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes", "required": True},
                {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "nearby": "0/80", "value": INTAKE["one_line"], "required": True},
                {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"},
            ]

        def screenshot(self, path: str, full_page: bool = True) -> None:
            Path(path).write_bytes(b"png")

    proof = tmp_path / "proof"
    page = Shell()
    DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=proof).run_one(
        _directory(), dict(INTAKE)
    )
    text = (proof / "step-1-arrive.txt").read_text(encoding="utf-8")
    assert "loading skeleton" not in text
    assert "Details" in text
    assert page.reads >= 3


def test_did_not_advance_reason_starts_with_the_step():
    page = TextPage("Step 1 of 4 Details", [])
    runner = DirectoryRunner(page, CaptureModel([]), allow_domains={"example-dir.com"})
    runner._last_visible = "Step 1 of 4 Details"
    runner._active_step = 1
    runner._validation = "341 characters"
    runner._missing = ["Tagline"]
    reason = runner._with_validation("")
    assert reason.startswith("step 1:")
    assert "step did not advance" in reason
    assert "Tagline" in reason


def test_continue_to_launch_schedule_advances_an_optional_step_and_records_arrival(tmp_path: Path):
    premium = {"tag": "button", "type": "button", "selector": "#upsell", "label": "Premium Launch, $19 once", "text": "Premium Launch, $19 once"}
    featured = {"tag": "button", "type": "button", "selector": "#featured", "label": "Featured $4.50", "text": "Upgrade to Featured $4.50"}
    pick = {"tag": "button", "type": "button", "selector": "#pick", "label": "NEXT: PICK YOUR LAUNCH PLAN", "text": "NEXT: PICK YOUR LAUNCH PLAN"}
    schedule = {
        "tag": "button",
        "type": "button",
        "selector": "#schedule",
        "label": "Continue to launch schedule",
        "text": "Continue to launch schedule",
        "in_footer": True,
    }
    assert advance_name(schedule) == "continue"
    assert advance_name(premium) == ""
    assert advance_name(featured) == ""
    assert advance_name(pick) == ""
    assert advance_name({"tag": "button", "type": "button", "text": "Submit"}) == "submit"
    assert advance_name({"tag": "button", "type": "submit", "text": "Submit for review"}) == "submit"
    assert advance_name({"tag": "button", "type": "submit", "text": "Submit for review — fast-track"}) == ""
    assert advance_name({"tag": "button", "type": "button", "text": "★ Recommend Temple Tools"}) == ""
    assert advance_name({"tag": "button", "type": "button", "text": "Upvote Temple Tools"}) == ""
    assert value_for_field(
        {"tag": "input", "type": "email", "label": "The weekly email", "name": "weekly", "value": ""},
        INTAKE,
    ) == ""
    assert value_for_field(
        {"tag": "input", "type": "email", "label": "Email", "name": "email", "in_footer": True, "value": ""},
        INTAKE,
    ) == ""
    assert value_for_field(
        {"tag": "input", "type": "email", "label": "Email", "name": "email", "value": ""},
        INTAKE,
    ) == INTAKE["contact_email"]
    assert launch_decision(
        [
            {"tag": "button", "type": "button", "selector": "#recommend", "text": "★ Recommend Temple Tools", "nearby": "Free to launch"},
            {"tag": "button", "type": "submit", "selector": "#send", "text": "Submit for review", "in_form": True},
        ],
        "Launch your app",
    ) == ""
    assert advance_name({"tag": "button", "type": "button", "text": "Schedule launch"}) == "schedule launch"

    class Story(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 leftover\nStep 3 of 4 Story, links & FAQ",
                [
                    {"tag": "textarea", "type": "textarea", "selector": "#note", "label": "Maker note", "nearby": "0/1000", "value": ""},
                    {"tag": "input", "type": "url", "selector": "#github", "label": "GitHub", "value": ""},
                    premium,
                    featured,
                    pick,
                    schedule,
                ],
            )

        def step_heading(self) -> str:
            return "Step 3 of 4"

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#schedule":
                self._text = "Thanks for submitting. Your listing was submitted."

        def screenshot(self, path: str, full_page: bool = True) -> None:
            Path(path).write_bytes(b"png")

    page = Story()
    proof = tmp_path / "proof"
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=proof).run_one(
        _directory(), dict(INTAKE)
    )
    assert page.clicks == ["#schedule"]
    assert (proof / "step-3-arrive.png").is_file()
    assert "Story" in (proof / "step-3-arrive.txt").read_text(encoding="utf-8")
    assert log["status"] == "submitted"
    assert "Thanks for submitting" in log["reason"]
    assert "optional fields empty" not in log["reason"]

    blank = TextPage(
        "Step 3 of 4 Story, links and FAQ",
        [{"tag": "textarea", "type": "textarea", "selector": "#note", "label": "Maker note", "value": ""}],
    )
    held = DirectoryRunner(
        blank,
        CaptureModel([{"action": "fill", "selector": "#note", "value": f"kept {index}"} for index in range(12)]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), dict(INTAKE))
    assert held["status"] == "blocked"
    assert held["reason"].startswith("step 3:")
    assert "advance button not found" in held["reason"]


def test_priced_launch_plans_are_not_selected_and_a_later_free_week_is(tmp_path: Path):
    weeks = [
        {"tag": "button", "type": "button", "selector": "#feat", "label": "Featured $4.50 week of Jan 6, 2026", "text": "Featured $4.50 week of Jan 6, 2026"},
        {"tag": "button", "type": "button", "selector": "#prem", "label": "Premium $19 week of Feb 1, 2026", "text": "Premium $19 week of Feb 1, 2026"},
        {"tag": "button", "type": "button", "selector": "#dec", "label": "Free week of December 2027", "text": "Community Free week of December 2027"},
    ]
    assert earliest_free_launch_week(weeks, "Step 4 of 4 Launch schedule") == "#dec"
    plans = [
        {"tag": "button", "type": "button", "selector": "#pay", "label": "Premium Launch, $19 once", "text": "Premium Launch, $19 once"},
        {"tag": "button", "type": "button", "selector": "#community", "label": "Community", "text": "Community"},
    ]
    assert launch_decision(plans, "Step 4 of 4 Launch schedule") == "#community"
    page = TextPage(
        "Step 4 of 4 Launch schedule Featured $4.50 Premium Launch, $19 once",
        weeks[:2] + [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"}],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "pay"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert page.clicks == []
    assert log["status"] == "needs-human"
    assert log["reason"] == "step 4: needs human, no free launch option"


def test_step_signals_outvote_a_stale_step_one_label():
    decision = majority_step(
        {
            "panel_step": "Step 2 of 4",
            "panel_heading": "Classification & Discovery",
            "progress": "50%",
            "sidebar_current": "Product info",
        },
        cached=1,
    )
    assert decision["step"] == 2
    assert decision["mismatch"] is True
    assert decision["votes"]["panel_step"] == 2
    assert decision["votes"]["sidebar"] == 1
    assert majority_step({"panel_heading": "Launch schedule", "progress": "100%"}, 0)["step"] == 4
    assert majority_step({}, 1)["step"] == 0


def test_fresh_continue_ignores_the_step_one_marker_and_resets_the_count(tmp_path: Path):
    class Step(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Product info",
                [
                    {"tag": "button", "type": "button", "selector": '[data-dsk="24"]', "label": "Continue", "text": "Continue", "in_footer": True},
                    {"tag": "button", "type": "button", "selector": "#back", "label": "Back", "text": "Back"},
                ],
            )
            self.now = 0.0
            self.phase = 1
            self.url = "https://example-dir.com/submit#step-1"
            self.advance_calls: list[float] = []
            self.skipped_clicks: list[dict] = []

        def content(self) -> str:
            if self.phase == 1:
                return "Step 1 of 4 Product info"
            return "Step 1 of 4 sidebar Product info\nStep 2 of 4 Classification & Discovery"

        def step_signals(self) -> dict:
            if self.phase == 1:
                return {
                    "panel_step": "Step 1 of 4",
                    "panel_heading": "Product info",
                    "progress": "25%",
                    "sidebar_current": "Product info",
                }
            return {
                "panel_step": "Step 2 of 4",
                "panel_heading": "Classification & Discovery",
                "progress": "50%",
                "sidebar_current": "Classification & Discovery",
            }

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            self.phase = 1
            self.url = "https://example-dir.com/submit#step-1"

        def click_advance(self) -> dict:
            self.advance_calls.append(self.now)
            if not self.skipped_clicks:
                self.skipped_clicks.append({"name": "Back", "live_name": "Back", "selector": "role=button[name=Back]"})
            self.phase = 2
            self.url = "https://example-dir.com/submit#step-2"
            return {
                "role": "button",
                "name": "Continue",
                "tag": "button",
                "live_name": "Continue",
                "inner_text": "Continue",
                "box": "12,640,160,40",
                "selector": "role=button[name=Continue]",
            }

        def screenshot(self, path: str, full_page: bool = True) -> None:
            Path(path).write_bytes(b"png")

    page = Step()
    proof = tmp_path / "proof"
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=proof)
    runner.clock = lambda: page.now
    log = runner.run_one(_directory(), dict(INTAKE))
    assert page.clicks == []
    assert page.phase == 2
    assert (proof / "step-2-arrive.txt").is_file()
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    clicks = [row for row in rows if row.get("phase") == "click" and row.get("action") == "click"]
    assert clicks
    assert all("data-dsk" not in str(row.get("selector") or "") for row in clicks)
    assert all(row.get("live_name") == "Continue" for row in clicks)
    assert any(row.get("box") == "12,640,160,40" for row in clicks)
    assert any(row.get("panel_heading") == "Classification & Discovery" for row in clicks)
    assert any(row.get("phase") == "click" and row.get("action") == "skipped" and row.get("live_name") == "Back" for row in rows)
    assert not any(row.get("phase") == "step" and row.get("action") == "mismatch" for row in rows)
    assert any(row.get("phase") == "nav" for row in rows)
    attempts = [row.get("attempt") for row in clicks if row.get("attempt")]
    assert attempts[:4] == [1, 2, 3, 4]
    assert "page still on step 1" not in log["reason"]
    assert log["reason"].startswith("step 2:")


def test_network_rows_keep_the_host_and_path():
    row = public_network_event("POST", "https://api.example.com/draft?token=secret", 500, "Failed to fetch cookie=session")
    assert row["method"] == "POST"
    assert row["host"] == "api.example.com"
    assert row["path"] == "/draft"
    assert row["status"] == 500
    packed = json.dumps(row)
    assert "secret" not in packed
    assert "session" not in packed
    assert site_error_line("Step 3 of 4\nFailed to fetch") == "Failed to fetch"
    assert is_network_error("Something went wrong")
    assert mismatch_should_log(3, 2, {"panel_step": 2}) is True
    assert mismatch_should_log(1, 2, {"panel_step": 2, "panel_heading": 2}) is False
    assert mismatch_should_log(2, 2, {"panel_step": 2, "panel_heading": 2, "sidebar": 1, "progress": 1}) is True


def test_mismatch_rows_are_backward_or_a_split(tmp_path: Path):
    page = TextPage("Step 2 of 4 Classification and Discovery", [])
    signals = {"value": {"panel_step": "Step 2 of 4", "panel_heading": "Classification & Discovery", "progress": "50%", "sidebar_current": "Classification & Discovery"}}

    def step_signals() -> dict:
        return signals["value"]

    page.step_signals = step_signals
    runner = DirectoryRunner(page, CaptureModel([]), allow_domains={"example-dir.com"}, proof_dir=tmp_path / "proof")
    runner._started = runner.clock()
    runner._resolve_step(page.content())
    signals["value"] = {"panel_step": "Step 3 of 4", "panel_heading": "Story, links & FAQ", "progress": "75%", "sidebar_current": "Story, links & FAQ"}
    runner._resolve_step(page.content())
    signals["value"] = {"panel_step": "Step 2 of 4", "panel_heading": "Classification & Discovery", "progress": "50%", "sidebar_current": "Classification & Discovery"}
    runner._resolve_step(page.content())
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    mismatches = [row for row in rows if row.get("phase") == "step" and row.get("action") == "mismatch"]
    assert len(mismatches) == 1
    assert mismatches[0]["file"] == "2"


def test_loading_advance_waits_before_the_next_click():
    class Loading(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 2 of 4 Classification and Discovery",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True}],
            )
            self.now = 0.0
            self.loading_until = 0.0
            self.calls: list[float] = []

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def advance_loading(self) -> bool:
            return self.now < self.loading_until

        def click_advance(self) -> dict:
            self.calls.append(self.now)
            self.loading_until = self.now + 4
            return {"role": "button", "name": "Continue", "tag": "button", "live_name": "Continue", "inner_text": "Loading", "selector": "role=button[name=Continue]"}

    page = Loading()
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"})
    runner.clock = lambda: page.now
    log = runner.run_one(_directory(), dict(INTAKE))
    assert len(page.calls) == 4
    assert page.calls[1] - page.calls[0] >= 4
    assert page.calls[1] - page.calls[0] < 20
    assert "clicked 4 times" in log["reason"]
    assert log["reason"].startswith("step 2:")


def test_fetch_failure_waits_reloads_and_names_the_request(tmp_path: Path):
    class Fetch(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Story, links & FAQ\nFailed to fetch",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue to launch schedule", "text": "Continue to launch schedule", "in_footer": True}],
            )
            self.now = 0.0
            self.phase = 3
            self.reloaded = False
            self.reloads = 0
            self.calls: list[float] = []
            self.url = "https://example-dir.com/submit#step-3"
            self.network_events = [
                {
                    "method": "POST",
                    "url": "https://api.example.com/draft?token=secret",
                    "status": 500,
                    "failure": "Failed to fetch",
                    "headers": {"cookie": "session=abc"},
                    "body": "secret-body",
                }
            ]

        def content(self) -> str:
            titles = {1: "Product info", 2: "Classification & Discovery", 3: "Story, links & FAQ"}
            banner = "\nFailed to fetch" if self.phase == 3 else ""
            return f"Step {self.phase} of 4 {titles[self.phase]}{banner}"

        def step_signals(self) -> dict:
            titles = {1: "Product info", 2: "Classification & Discovery", 3: "Story, links & FAQ"}
            return {
                "panel_step": f"Step {self.phase} of 4",
                "panel_heading": titles[self.phase],
                "progress": {1: "25%", 2: "50%", 3: "75%"}[self.phase],
                "sidebar_current": titles[self.phase],
            }

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def reload(self) -> None:
            self.reloads += 1
            self.reloaded = True
            self.phase = 1
            self.url = "https://example-dir.com/submit#step-1"

        def click_advance(self) -> dict:
            self.calls.append(round(self.now, 1))
            if self.reloaded and self.phase < 3:
                self.phase += 1
                self.url = f"https://example-dir.com/submit#step-{self.phase}"
            return {
                "role": "button",
                "name": "Continue to launch schedule",
                "tag": "button",
                "live_name": "Continue to launch schedule",
                "inner_text": "Continue to launch schedule",
                "selector": "role=button[name=Continue to launch schedule]",
            }

        def fill(self, selector: str, value: str) -> None:
            self.fills.append((selector, value))

    page = Fetch()
    proof = tmp_path / "proof"
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=proof)
    runner.clock = lambda: page.now
    log = runner.run_one(_directory(), dict(INTAKE))
    assert page.reloads == 1
    assert page.fills == []
    assert page.calls[1] - page.calls[0] >= 20
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 3: site error Failed to fetch")
    assert "api.example.com/draft" in log["reason"]
    assert "500" in log["reason"]
    trace = (tmp_path / "trace.jsonl").read_text(encoding="utf-8")
    assert "secret" not in trace
    assert "session" not in trace
    assert "secret-body" not in trace
    rows = [json.loads(line) for line in trace.splitlines() if line.strip()]
    assert any(row.get("phase") == "network" and row.get("host") == "api.example.com" and row.get("path") == "/draft" and row.get("status") == 500 for row in rows)


def test_clicked_four_times_includes_the_visible_error():
    class Banner(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 2 of 4 Classification and Discovery",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True}],
            )

        def visible_error(self) -> str:
            return "Email is invalid"

        def advance_ready(self) -> bool:
            return True

        def click_advance(self) -> dict:
            return {"role": "button", "name": "Continue", "tag": "button", "live_name": "Continue", "inner_text": "Continue", "selector": "role=button[name=Continue]"}

    page = Banner()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(_directory(), dict(INTAKE))
    assert log["status"] == "blocked"
    assert "clicked 4 times" in log["reason"]
    assert "Email is invalid" in log["reason"]
    assert log["reason"].startswith("step 2:")


def test_upload_buffer_is_what_the_browser_receives_and_the_temp_file_lasts_the_run(tmp_path: Path):
    from PIL import Image

    logo = tmp_path / "logo.png"
    Image.new("RGB", (2, 2), "red").save(logo)

    class Sink:
        def __init__(self) -> None:
            self.files = None

        def on(self, *_args, **_kwargs) -> None:
            return None

        def set_input_files(self, selector: str, files, timeout: int = 0) -> None:
            self.files = files

    sink = Sink()
    browser = PlaywrightPage(sink)
    browser.set_input_files("#logo", str(logo))
    assert sink.files["name"] == "logo.png"
    assert sink.files["mimeType"] == "image/png"
    assert sink.files["buffer"].startswith(b"\x89PNG")
    payload = upload_payload(logo)
    assert payload["buffer"] == sink.files["buffer"]

    class Hold(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Logo",
                [{"tag": "input", "type": "file", "selector": "#logo", "label": "Logo", "required": True, "files": 0}],
            )
            self.held: list[Path] = []
            self.state = {"files": 0, "zone": "Logo (0/1)", "names": [], "filename": ""}

        def set_input_files(self, selector: str, path: str) -> None:
            file = Path(path)
            assert file.is_file()
            self.held.append(file)
            self.state = {"files": 1, "zone": "Logo (1/1)", "names": ["logo.png"], "filename": "logo.png"}

        def upload_state(self, selector: str) -> dict:
            return dict(self.state)

    page = Hold()
    intake = dict(INTAKE)
    intake["logo_url"] = str(logo)
    DirectoryRunner(
        page,
        CaptureModel([{"action": "upload", "selector": "#logo"}, {"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), intake)
    assert page.held
    assert all(not file.exists() for file in page.held)


def test_aborted_upload_request_uses_the_site_error_retry(tmp_path: Path):
    class Abort(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Story, links & FAQ",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue to launch schedule", "text": "Continue to launch schedule", "in_footer": True}],
            )
            self.now = 0.0
            self.phase = 3
            self.reloaded = False
            self.reloads = 0
            self.calls: list[float] = []
            self.url = "https://www.founder.best/submit#step-3"
            self.network_events: list[dict] = []

        def content(self) -> str:
            titles = {1: "Product info", 2: "Classification & Discovery", 3: "Story, links & FAQ"}
            return f"Step {self.phase} of 4 {titles[self.phase]}"

        def step_signals(self) -> dict:
            titles = {1: "Product info", 2: "Classification & Discovery", 3: "Story, links & FAQ"}
            return {
                "panel_step": f"Step {self.phase} of 4",
                "panel_heading": titles[self.phase],
                "progress": {1: "25%", 2: "50%", 3: "75%"}[self.phase],
                "sidebar_current": titles[self.phase],
            }

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def reload(self) -> None:
            self.reloads += 1
            self.reloaded = True
            self.phase = 1

        def click_advance(self) -> dict:
            self.calls.append(self.now)
            self.network_events.append(
                {
                    "method": "POST",
                    "host": "www.founder.best",
                    "path": "/api/upload",
                    "status": "",
                    "failure": "net::ERR_FAILED",
                }
            )
            if self.reloaded and self.phase < 3:
                self.phase += 1
            return {
                "role": "button",
                "name": "Continue to launch schedule",
                "tag": "button",
                "live_name": "Continue to launch schedule",
                "inner_text": "Continue to launch schedule",
                "selector": "role=button[name=Continue to launch schedule]",
            }

    page = Abort()
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=tmp_path / "proof")
    runner.clock = lambda: page.now
    runner.timeout_seconds = 8
    log = runner.run_one(_directory(), dict(INTAKE))
    assert page.reloads == 1
    assert page.calls[1] - page.calls[0] >= 20
    assert runner.timeout_seconds >= 20
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 3: site error")
    assert "/api/upload" in log["reason"]
    assert "net::ERR_FAILED" in log["reason"]
    assert "clicked 4 times" not in log["reason"]


def test_save_request_in_flight_is_not_counted_as_another_click():
    class Saving(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 2 of 4 Classification and Discovery",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True}],
            )
            self.now = 0.0
            self.busy_until = 0.0
            self.calls: list[float] = []

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def save_in_flight(self) -> bool:
            return self.now < self.busy_until

        def click_advance(self) -> dict:
            self.calls.append(self.now)
            self.busy_until = self.now + 4
            return {"role": "button", "name": "Continue", "tag": "button", "live_name": "Continue", "inner_text": "Continue", "selector": "role=button[name=Continue]"}

    page = Saving()
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"})
    runner.clock = lambda: page.now
    log = runner.run_one(_directory(), dict(INTAKE))
    assert len(page.calls) == 4
    assert page.calls[1] - page.calls[0] >= 4
    assert "clicked 4 times" in log["reason"]


def test_same_site_post_is_recorded_and_a_get_is_not():
    page = "https://www.founder.best/submit"
    assert should_record_response("POST", "https://www.founder.best/api/upload?token=secret", 200, page) is True
    assert should_record_response("PUT", "https://www.founder.best/api/draft", 204, page) is True
    assert should_record_response("GET", "https://www.founder.best/logo.png", 200, page) is False
    assert should_record_response("POST", "https://analytics.example/collect", 200, page) is False
    assert should_record_response("GET", "https://www.founder.best/missing", 404, page) is True
    row = public_network_event("POST", "https://www.founder.best/api/upload?token=secret", 200, "")
    assert row["path"] == "/api/upload"
    assert "secret" not in json.dumps(row)


def test_loading_overlay_is_not_a_failed_click(tmp_path: Path):
    class Saving(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Story, links & FAQ",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue to launch schedule", "text": "Continue to launch schedule", "in_footer": True}],
            )
            self.now = 0.0
            self.calls: list[float] = []

        def content(self) -> str:
            if self.now >= 6:
                return "Step 4 of 4 Launch schedule\nThanks, you are submitted"
            return "Step 3 of 4 Story, links & FAQ"

        def step_signals(self) -> dict:
            if self.now >= 6:
                return {"panel_step": "Step 4 of 4", "panel_heading": "Launch schedule", "progress": "100%", "sidebar_current": "Launch schedule"}
            return {"panel_step": "Step 3 of 4", "panel_heading": "Story, links & FAQ", "progress": "75%", "sidebar_current": "Story, links & FAQ"}

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def save_in_progress(self) -> bool:
            return self.now < 6

        def click_advance(self) -> dict:
            self.calls.append(self.now)
            return {
                "role": "button",
                "name": "Continue to launch schedule",
                "tag": "button",
                "live_name": "Continue to launch schedule",
                "inner_text": "Continue to launch schedule",
                "selector": "role=button[name=Continue to launch schedule]",
            }

        def fields(self) -> list[dict]:
            if self.now >= 6:
                return [{"tag": "input", "type": "text", "selector": "#done", "label": "Note", "value": "kept"}]
            return list(self._fields)

    page = Saving()
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=tmp_path / "proof")
    runner.clock = lambda: page.now
    log = runner.run_one(_directory(), dict(INTAKE))
    assert page.calls == [page.calls[0]]
    assert page.now >= 6
    assert "could not be clicked" not in log["reason"]
    assert log["status"] == "submitted"


def test_unlabeled_loading_button_waits_and_then_blocks_if_the_save_stays(tmp_path: Path):
    class Overlay(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Story, links & FAQ",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue to launch schedule", "text": "Continue to launch schedule", "in_footer": True}],
            )
            self.now = 0.0
            self.calls = 0
            self.url = "https://www.founder.best/submit"

        def advance_ready(self) -> bool:
            return self.calls == 0

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def save_in_progress(self) -> bool:
            return self.calls > 0

        def click_advance(self) -> dict | None:
            self.calls += 1
            if self.calls > 1:
                return None
            return {
                "role": "button",
                "name": "Continue to launch schedule",
                "tag": "button",
                "live_name": "Continue to launch schedule",
                "inner_text": "",
                "selector": "role=button[name=Continue to launch schedule]",
            }

    page = Overlay()
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"})
    runner.clock = lambda: page.now
    runner.timeout_seconds = 10
    log = runner.run_one(_directory(), dict(INTAKE))
    assert page.calls == 1
    assert runner.timeout_seconds >= 90
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 3: save still in progress after 90 s, page on step 3")
    assert "could not be clicked" not in log["reason"]


def test_click_exception_still_runs_the_save_wait(tmp_path: Path):
    class Boom(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Story, links & FAQ",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue to launch schedule", "text": "Continue to launch schedule", "in_footer": True}],
            )
            self.now = 0.0
            self.calls = 0

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def save_signals(self) -> list[str]:
            return ["spinner-class", "button-unlabeled", "progressbar"]

        def click_advance(self) -> dict:
            self.calls += 1
            raise TimeoutError("Timeout 8000ms exceeded.\nCall log:\nwaiting for locator")

    page = Boom()
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, proof_dir=tmp_path / "proof")
    runner.clock = lambda: page.now
    runner.timeout_seconds = 12
    log = runner.run_one(_directory(), dict(INTAKE))
    assert page.calls == 1
    assert runner.timeout_seconds >= 90
    assert log["reason"].startswith("step 3: save still in progress after 90 s, page on step 3")
    assert "could not be clicked" not in log["reason"]
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    checks = [row for row in rows if row.get("phase") == "save" and row.get("action") == "check"]
    waits = [row for row in rows if row.get("phase") == "save-wait"]
    assert checks and "spinner-class" in checks[0]["file"] and checks[0]["can_wait"] == "yes"
    assert waits and waits[-1]["action"] == "timeout" and waits[-1]["file"] == "90"


def test_idle_save_wait_is_named_in_the_block_reason():
    class Idle(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Story, links & FAQ",
                [{"tag": "button", "type": "button", "selector": "#continue", "label": "Continue to launch schedule", "text": "Continue to launch schedule", "in_footer": True}],
            )
            self.now = 0.0
            self.calls = 0

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)

        def save_signals(self) -> list[str]:
            return []

        def click_advance(self) -> dict:
            self.calls += 1
            raise TimeoutError("Timeout 8000ms exceeded.\nCall log:\nwaiting for locator")

    page = Idle()
    runner = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"})
    runner.clock = lambda: page.now
    log = runner.run_one(_directory(), dict(INTAKE))
    assert page.calls == 1
    assert log["reason"].startswith("step 3: Continue clicked, save-wait returned idle after")
    assert "page on step 3" in log["reason"]
    assert "could not be clicked" not in log["reason"]


def test_pending_same_site_post_is_logged_at_block(tmp_path: Path):
    page = TextPage("Step 1 of 4 Details", [{"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": ""}])
    page._pending_writes = {
        1: {"method": "POST", "host": "www.founder.best", "path": "/api/upload", "started": time.time() - 2},
    }
    runner = DirectoryRunner(page, CaptureModel([]), allow_domains={"example-dir.com"}, proof_dir=tmp_path / "proof")
    runner._started = runner.clock()
    runner._log_pending_writes()
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    pending = next(row for row in rows if row.get("phase") == "network" and row.get("action") == "pending")
    assert pending["method"] == "POST"
    assert pending["host"] == "www.founder.best"
    assert pending["path"] == "/api/upload"
    assert "token" not in json.dumps(pending)


def test_taken_slug_helpers_keep_the_existing_slug():
    line = "Product page URL slug northwindnotes: This slug is already taken by another product"
    assert taken_conflict_line(line).startswith("Product page URL")
    assert taken_conflict_line("This product name already exists").startswith("This product name")
    checker = "Free tools\nSlug checker\nThis slug is already taken by another product"
    assert conflict_slug(checker, []) == ""
    assert conflict_slug(line, []) == ""
    assert (
        conflict_slug(
            checker,
            [
                {"tag": "input", "type": "text", "label": "Product page URL", "value": "northwindnotes"},
                {"tag": "a", "label": "Slug checker", "text": "Slug checker", "value": "Slug checker"},
            ],
        )
        == "northwindnotes"
    )
    assert slug_source([{"tag": "input", "type": "text", "label": "Product page URL", "value": "northwindnotes"}], "Other") == ("northwindnotes", "field")
    assert slug_source([{"tag": "input", "type": "text", "label": "Product page URL", "value": ""}], "Northwind Notes") == ("northwindnotes", "intake")
    assert slug_from_product_name("Northwind Notes!") == "northwindnotes"
    assert resume_landed(
        "https://www.founder.best/products/northwindnotes",
        "https://www.founder.best/submit/schedule?id=1e1660d8-b385-4770-b97c-574e9dd86149",
    )
    assert resume_landed("https://www.founder.best/products/northwindnotes", "https://www.founder.best/products/northwindnotes") is False
    assert schedule_form_ready([], "Loading skeleton") is False
    assert schedule_form_ready([], "Step 4 of 4 Launch schedule") is True
    assert product_page_status("Product not found", "Northwind Notes") == "missing"
    assert product_page_status("Northwind Notes - Launch pending: setup is unfinished.", "Northwind Notes") == "draft"
    assert product_page_url("https://www.founder.best/submit", "northwindnotes") == "https://www.founder.best/products/northwindnotes"
    draft = "Northwind Notes - Launch pending: This product listing hasn't finished launch setup on Founder.best."
    assert draft_ownership(draft) == "draft"
    assert draft_ownership("Acme Notes is a live public listing with a homepage and pricing.") == "other"
    assert resume_selector(
        [
            {"selector": "#pay", "text": "Premium Launch, $19 once"},
            {"selector": "#edit", "text": "Edit"},
            {"selector": "#complete", "text": "Complete launch"},
        ]
    ) == "#complete"
    assert "Tagline is required" in validation_line("Step 1 of 4\nTagline is required")


def test_our_draft_slug_is_resumed_instead_of_a_new_product():
    class Draft(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Product info\nProduct page URL slug northwindnotes: This slug is already taken by another product",
                [
                    {"tag": "input", "type": "text", "selector": "#slug", "label": "Product page URL slug", "value": "northwindnotes"},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
                ],
            )
            self.phase = "form"

        def advance_ready(self) -> bool:
            return self.phase == "form"

        def goto(self, url: str) -> None:
            self.url = url
            if "/products/" not in url:
                return
            self.phase = "product"
            self._text = "Northwind Notes - Launch pending: This product listing hasn't finished launch setup on Founder.best."
            self._fields = [
                {"tag": "a", "type": "button", "selector": "#premium", "label": "Premium Launch, $19 once", "text": "Premium $19"},
                {"tag": "button", "type": "button", "selector": "#complete", "label": "Complete launch", "text": "Complete launch"},
            ]

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#complete":
                self.phase = "schedule"
                self._text = "Step 4 of 4 Launch schedule"
                self._fields = [
                    {"tag": "button", "type": "button", "selector": "#free", "label": "Community", "text": "Free week of December 2027"},
                    {"tag": "button", "type": "button", "selector": "#paid", "label": "Featured $4.50", "text": "Featured $4.50 week of January 2026"},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
                ]
            elif selector == "#continue" and self.phase == "schedule":
                self.phase = "done"
                self._text = "Step 5 of 5 Done\nThanks, you are submitted"
                self._fields = []

    page = Draft()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE, product_name="Northwind Notes")
    )
    assert page.url.endswith("/products/northwindnotes") or any(item == "#complete" for item in page.clicks)
    assert "https://example-dir.com/products/northwindnotes" == page.url or page.url.endswith("/products/northwindnotes")
    assert "#complete" in page.clicks
    assert "#premium" not in page.clicks
    assert "#paid" not in page.clicks
    assert "#free" in page.clicks
    assert all(value == "northwindnotes" for selector, value in page.fills if selector == "#slug")
    assert log["status"] == "submitted"
    assert "Thanks, you are submitted" in log["reason"]


def test_missing_resume_control_and_someone_elses_slug_are_named():
    class Owned(TextPage):
        def __init__(self, body: str, extra: list | None = None) -> None:
            super().__init__(
                "Step 1 of 4 Product info\nProduct page URL slug northwindnotes: This slug is already taken by another product",
                [
                    {"tag": "input", "type": "text", "selector": "#slug", "label": "Product page URL slug", "value": "northwindnotes"},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
                ],
            )
            self.body = body
            self.extra = extra or []

        def advance_ready(self) -> bool:
            return "Step 1" in self._text

        def goto(self, url: str) -> None:
            self.url = url
            if "/products/" not in url:
                return
            self._text = self.body
            self._fields = list(self.extra)

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)

    ours = Owned("Northwind Notes - Launch pending: This product listing hasn't finished launch setup on Founder.best.")
    ours_log = DirectoryRunner(ours, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE, product_name="Northwind Notes")
    )
    assert ours_log["status"] == "blocked"
    assert ours_log["reason"].startswith("step 1: slug northwindnotes belongs to our existing draft, resume control not found, needs human")
    assert "already taken" in ours_log["reason"]

    other = Owned(
        "Northwind Notes is a live public listing with a homepage and a paid plan.",
        [{"tag": "a", "type": "button", "selector": "#edit", "label": "Edit", "text": "Edit"}],
    )
    other_log = DirectoryRunner(other, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE, product_name="Northwind Notes")
    )
    assert other_log["reason"].startswith("step 1: slug northwindnotes belongs to another product")
    assert "already taken" in other_log["reason"]
    assert "#edit" not in other.clicks


def test_slug_checker_link_opens_the_field_value(tmp_path: Path):
    class Checker(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Product info\nThis slug is already taken by another product\nFree tools\nSlug checker",
                [
                    {"tag": "input", "type": "text", "selector": "#slug", "label": "Product page URL", "name": "slug", "value": "northwindnotes"},
                    {"tag": "a", "selector": "#checker", "label": "Slug checker", "text": "Slug checker", "value": "checker"},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
                ],
            )
            self.phase = "form"
            self.opened: list[str] = []

        def advance_ready(self) -> bool:
            return self.phase == "form"

        def goto(self, url: str) -> None:
            self.url = url
            if "/products/" not in url:
                return
            self.opened.append(url)
            self.phase = "product"
            self._text = "Northwind Notes - Launch pending: This product listing hasn't finished launch setup on Founder.best."
            self._fields = [
                {"tag": "button", "type": "button", "selector": "#complete", "label": "Complete launch", "text": "Complete launch"},
            ]

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#complete":
                self.phase = "schedule"
                self._text = "Step 4 of 4 Launch schedule"
                self._fields = [
                    {"tag": "button", "type": "button", "selector": "#free", "label": "Community", "text": "Free week of December 2027"},
                    {"tag": "button", "type": "button", "selector": "#paid", "label": "Featured $4.50", "text": "Featured $4.50"},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
                ]
            elif selector == "#continue" and self.phase == "schedule":
                self.phase = "done"
                self._text = "Step 5 of 5 Done\nThanks, you are submitted"
                self._fields = []

    page = Checker()
    DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path / "proof",
    ).run_one(_directory(), dict(INTAKE, product_name="Northwind Notes"))
    assert page.opened == ["https://example-dir.com/products/northwindnotes"]
    assert "#checker" not in page.clicks
    assert "#complete" in page.clicks
    assert "#free" in page.clicks
    assert "#paid" not in page.clicks
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    slug_row = next(row for row in rows if row.get("phase") == "resume" and row.get("action") == "slug")
    assert slug_row["selector"] == "northwindnotes"
    assert slug_row["file"] == "field"


def test_empty_slug_uses_the_product_name_and_a_missing_page_is_named(tmp_path: Path):
    class Missing(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Product info\nThis slug is already taken by another product\nFree tools\nSlug checker",
                [
                    {"tag": "input", "type": "text", "selector": "#slug", "label": "Slug", "name": "listing_slug", "value": ""},
                    {"tag": "a", "selector": "#checker", "label": "Slug checker", "text": "Slug checker", "value": "checker"},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
                ],
            )

        def advance_ready(self) -> bool:
            return "Step 1" in self._text

        def goto(self, url: str) -> None:
            self.url = url
            if "/products/" not in url:
                return
            self._text = "Product not found"
            self._fields = []

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)

    page = Missing()
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path / "proof",
    ).run_one(_directory(), dict(INTAKE, product_name="Northwind Notes"))
    assert page.url == "https://example-dir.com/products/northwindnotes"
    assert "checker" not in page.url
    assert log["reason"].startswith("step 1: could not open existing product northwindnotes")
    assert "belongs to another product" not in log["reason"]
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    slug_row = next(row for row in rows if row.get("phase") == "resume" and row.get("action") == "slug")
    assert slug_row["file"] == "intake"
    assert slug_row["selector"] == "northwindnotes"


def _schedule_fields() -> list[dict]:
    return [
        {"tag": "button", "type": "button", "selector": "#free", "label": "Community", "text": "Free week of December 2027"},
        {"tag": "button", "type": "button", "selector": "#featured", "label": "Featured $4.50", "text": "Featured $4.50 week of January 2026"},
        {"tag": "button", "type": "button", "selector": "#premium", "label": "Premium $19", "text": "Premium $19"},
        {"tag": "button", "type": "button", "selector": "#checkout", "label": "Checkout", "text": "Checkout"},
        {"tag": "button", "type": "button", "selector": "#schedule", "label": "Schedule launch", "text": "Schedule launch", "in_footer": True},
    ]


class _ScheduleRedirect(TextPage):
    def __init__(self, after: str) -> None:
        super().__init__(
            "Step 1 of 4 Product info\nThis slug is already taken by another product\nFree tools\nSlug checker",
            [
                {"tag": "input", "type": "text", "selector": "#slug", "label": "Product page URL", "name": "slug", "value": "northwindnotes"},
                {"tag": "a", "selector": "#checker", "label": "Slug checker", "text": "Slug checker", "value": "checker"},
                {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
            ],
        )
        self.after = after
        self.phase = "form"
        self.reloads = 0

    def advance_ready(self) -> bool:
        return self.phase == "form"

    def goto(self, url: str) -> None:
        self.url = url
        if "/products/" not in url:
            return
        self.url = "https://example-dir.com/submit/schedule?id=1e1660d8-b385-4770-b97c-574e9dd86149"
        self.phase = "skeleton"
        self._text = "Loading skeleton"
        self._fields = []

    def reload(self) -> None:
        self.reloads += 1
        self.phase = "schedule"
        self._text = "Step 4 of 4 Launch schedule\nSidebar steps 1-3 completed"
        self._fields = _schedule_fields()

    def click(self, selector: str, force: bool = False) -> None:
        self.clicks.append(selector)
        if selector == "#free":
            for field in self._fields:
                if field.get("selector") == "#free":
                    field["checked"] = True
        elif selector == "#schedule" and self.after == "thanks":
            self.phase = "done"
            self._text = "Step 5 of 5 Done\nThanks, you are submitted"
            self._fields = []
        elif selector == "#schedule" and self.after == "checkout":
            self.phase = "checkout"
            self.url = "https://example-dir.com/checkout"
            self._text = "Checkout"
            self._fields = []


def test_schedule_redirect_resumes_the_draft_and_picks_the_free_week(tmp_path: Path):
    page = _ScheduleRedirect("thanks")
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path / "proof",
    ).run_one(_directory(), dict(INTAKE, product_name="Northwind Notes"))
    assert page.url.startswith("https://example-dir.com/submit/schedule?id=")
    assert page.reloads == 1
    assert "#free" in page.clicks
    assert "#featured" not in page.clicks
    assert "#premium" not in page.clicks
    assert "#checkout" not in page.clicks
    assert "#schedule" in page.clicks
    assert log["status"] == "submitted"
    assert "Thanks, you are submitted" in log["reason"]
    assert "already taken" not in log["reason"]
    assert "step 1:" not in log["reason"]
    proof = (tmp_path / "proof" / "step-4-arrive.txt").read_text(encoding="utf-8")
    assert "Launch schedule" in proof
    assert "already taken" not in proof


def test_checkout_after_schedule_resume_needs_a_person(tmp_path: Path):
    page = _ScheduleRedirect("checkout")
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path / "proof",
    ).run_one(_directory(), dict(INTAKE, product_name="Northwind Notes"))
    assert log["status"] == "needs-human"
    assert log["reason"] == "step 4: needs human, paid option required"
    assert "already taken" not in log["reason"]
    assert "step 1:" not in log["reason"]
    assert "#free" in page.clicks
    assert "#featured" not in page.clicks
    assert "#premium" not in page.clicks
    assert "#checkout" not in page.clicks


def test_two_hop_redirect_reaches_the_schedule_before_it_is_called_missing(tmp_path: Path):
    class Clock:
        def __init__(self) -> None:
            self.now = 0.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()

    class Hops(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4 Product info\nThis slug is already taken by another product\nFree tools\nSlug checker",
                [
                    {"tag": "input", "type": "text", "selector": "#slug", "label": "Product page URL", "name": "slug", "value": "northwindnotes"},
                    {"tag": "a", "selector": "#checker", "label": "Slug checker", "text": "Slug checker", "value": "checker"},
                    {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
                ],
            )
            self.phase = "form"
            self.hops = 0
            self.reloads = 0

        def advance_ready(self) -> bool:
            return self.phase not in {"redirect", "skeleton"}

        def goto(self, url: str) -> None:
            self.url = url
            if "/products/" not in url:
                return
            self.phase = "redirect"
            self._text = "Loading skeleton"
            self._fields = [{"tag": "a", "selector": "#avatar", "text": "?", "avatar": True, "in_header": True}]

        def wait_seconds(self, seconds: float) -> None:
            clock.now += float(seconds)
            if self.phase != "redirect":
                return
            self.hops += 1
            if self.hops == 1:
                self.url = "https://example-dir.com/submit"
            elif self.hops >= 2:
                self.url = "https://example-dir.com/submit/schedule?id=1e1660d8-b385-4770-b97c-574e9dd86149"
                self._text = "Loading skeleton\nStep 4 of 4"
                self.phase = "skeleton"

        def reload(self) -> None:
            self.reloads += 1
            self.phase = "schedule"
            self._text = "Step 4 of 4 Launch schedule\nSidebar steps 1-3 completed"
            self._fields = _schedule_fields()

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#free":
                for field in self._fields:
                    if field.get("selector") == "#free":
                        field["checked"] = True
            elif selector == "#schedule":
                self.phase = "done"
                self._text = "Step 5 of 5 Done\nThanks, you are submitted"
                self._fields = []

    page = Hops()
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        proof_dir=tmp_path / "proof",
        clock=clock,
        timeout_seconds=300,
    ).run_one(_directory(), dict(INTAKE, product_name="Northwind Notes"))
    rows = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    urls = [row["selector"] for row in rows if row.get("phase") == "resume" and row.get("action") == "url"]
    assert urls[0].endswith("/products/northwindnotes")
    assert urls[1].rstrip("/").endswith("/submit")
    assert urls[2] == "https://example-dir.com/submit/schedule?id=1e1660d8-b385-4770-b97c-574e9dd86149"
    landed = next(row for row in rows if row.get("phase") == "resume" and row.get("action") == "landed")
    assert landed["selector"] == urls[2]
    assert float(landed["file"]) > 0
    assert page.reloads == 1
    assert "#free" in page.clicks
    assert "#featured" not in page.clicks
    assert "#premium" not in page.clicks
    assert "#checkout" not in page.clicks
    assert log["status"] == "submitted"
    assert "Thanks, you are submitted" in log["reason"]
    assert "already taken" not in log["reason"]
    assert "could not open" not in log["reason"]
    assert "step 1:" not in log["reason"]


FOUNDER_SCHEDULE = """Step 4 of 4 Launch schedule
Next free week: none open
Every free week through Dec 20, 2027 is booked
765 of 765 free slots booked across 51 weeks"""


def _founder_fields() -> list[dict]:
    return [
        {"tag": "button", "type": "button", "selector": "#featured", "label": "Featured Launch $4.50", "text": "Featured Launch $4.50", "checked": True},
        {"tag": "button", "type": "button", "selector": "#premium", "label": "Premium Launch $19", "text": "Premium Launch $19"},
        {"tag": "button", "type": "button", "selector": "#pay", "label": "Pay $4.50 & go live", "text": "Pay $4.50 & go live", "in_footer": True},
    ]


def test_booked_free_weeks_skip_without_paying_or_touching_the_draft():
    reason = free_closed_reason(FOUNDER_SCHEDULE, _founder_fields())
    assert reason.startswith("no free launch week open")
    assert "Next free week: none open" in reason

    class Schedule(TextPage):
        def goto(self, url: str) -> None:
            self.url = "https://www.founder.best/submit/schedule?id=1e1660d8-b385-4770-b97c-574e9dd86149"

    page = Schedule(FOUNDER_SCHEDULE, _founder_fields())
    log = DirectoryRunner(page, CaptureModel([{"action": "click", "selector": "#pay", "reason": "go live"}]), allow_domains={"founder.best", "example-dir.com"}).run_one(
        _directory(domain="founder.best", submit_url="https://www.founder.best/submit"), dict(INTAKE)
    )
    assert log["status"] == "skipped-not-free"
    assert "no free launch week open" in log["reason"]
    assert "Next free week: none open" in log["reason"]
    assert "draft saved, not launched" in log["reason"]
    assert page.clicks == []
    assert page.fills == []


def test_closed_free_queue_stops_before_the_wizard_is_filled():
    page = TextPage(
        "Step 1 of 4 Product info\nNext free week: none open\nEvery free week through Dec 20, 2027 is booked",
        [{"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "", "required": True}],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "fill", "selector": "#name", "value": "Northwind Notes"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert log["status"] == "skipped-not-free"
    assert "no free launch week open" in log["reason"]
    assert page.fills == []
    assert page.clicks == []


def test_later_step_replaces_an_earlier_could_not_open_reason():
    page = TextPage(FOUNDER_SCHEDULE, _founder_fields())
    page.url = "https://www.founder.best/submit/schedule?id=1e1660d8-b385-4770-b97c-574e9dd86149"
    runner = DirectoryRunner(page, CaptureModel([]), allow_domains={"founder.best"})
    runner._active_step = 1
    reason = runner._align_step_reason("step 1: could not open existing product northwindnotes. This slug is already taken by another product")
    assert reason.startswith("step 4:")
    assert "could not open existing product" not in reason
    assert "Next free week: none open" in reason


def test_attempt_budget_skips_after_three_unverified_runs(tmp_path: Path):
    path = tmp_path / "attempts.jsonl"
    for _ in range(ATTEMPT_BUDGET):
        append_attempt(path, {"domain": "example-dir.com", "status": "blocked", "reason": "step 4", "version": RUNNER_BEHAVIOR_VERSION})
    assert attempt_limit_reached(read_attempt_rows(path), "example-dir.com")

    class Counting(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 1 of 4 Product info", [{"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "Northwind Notes"}])
            self.visits: list[str] = []

        def goto(self, url: str) -> None:
            self.visits.append(url)
            self.url = url

    page = Counting()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, attempts_path=path).run_one(
        _directory(), dict(INTAKE)
    )
    assert log["status"] == "skipped"
    assert log["reason"] == "too many attempts"
    assert page.visits == []
    assert sum(1 for _ in path.read_text(encoding="utf-8").splitlines() if _.strip()) == ATTEMPT_BUDGET

    old = tmp_path / "old.jsonl"
    for _ in range(ATTEMPT_BUDGET):
        append_attempt(old, {"domain": "example-dir.com", "status": "blocked", "reason": "old", "version": "previous"})
    assert attempt_limit_reached(read_attempt_rows(old), "example-dir.com") is False

    fresh = tmp_path / "fresh.jsonl"
    for _ in range(ATTEMPT_BUDGET):
        append_attempt(fresh, {"domain": "example-dir.com", "status": "blocked", "reason": "old", "version": "previous"})
    append_attempt(fresh, {"domain": "example-dir.com", "status": "submitted", "reason": "success message", "version": RUNNER_BEHAVIOR_VERSION})
    assert attempt_limit_reached(read_attempt_rows(fresh), "example-dir.com") is False
    other = Counting()
    opened = DirectoryRunner(
        other, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, attempts_path=fresh
    ).run_one(_directory(), INTAKE)
    assert opened["reason"] != "too many attempts"
    assert other.visits


def test_attempt_history_is_shared_by_sibling_run_folders(tmp_path: Path):
    root = tmp_path / "runs"
    folders = [root / name for name in ("northwindnotes30", "northwindnotes31", "northwindnotes32", "northwindnotes33")]
    for folder in folders:
        folder.mkdir(parents=True)
    shared, legacy = attempts_paths(folders[0])
    assert shared == root / "attempts.jsonl"
    assert legacy == folders[0] / "attempts.jsonl"
    assert attempts_paths(Path("northwindnotes46"))[0] == Path("northwindnotes46") / "attempts.jsonl"

    class Once(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 2 Details",
                [{"tag": "input", "type": "text", "selector": "#features", "label": "Key features", "value": "", "required": True}],
            )
            self.visits: list[str] = []

        def goto(self, url: str) -> None:
            self.visits.append(url)
            self.url = url

    for folder in folders[:3]:
        write_path, old_path = attempts_paths(folder)
        page = Once()
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "fill", "selector": "#features", "value": "invented"}]),
            allow_domains={"example-dir.com"},
            attempts_path=write_path,
            attempts_legacy_path=old_path,
        ).run_one(_directory(), dict(INTAKE))
        assert log["status"] == "needs richer intake"
        assert page.visits

    write_path, old_path = attempts_paths(folders[3])
    skipped = Once()
    log = DirectoryRunner(
        skipped,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        attempts_path=write_path,
        attempts_legacy_path=old_path,
    ).run_one(_directory(), dict(INTAKE))
    assert log["status"] == "skipped"
    assert log["reason"] == "too many attempts"
    assert skipped.visits == []
    assert attempt_limit_reached(
        read_attempt_rows(shared),
        "example-dir.com",
        product="northwind notes",
    )


def test_required_category_chip_is_picked_before_continue():
    intake = dict(INTAKE)
    intake["allowed_categories_for_listing"] = ["saas"]

    class Chips(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#saas":
                for field in self._fields:
                    if field.get("selector") == "#saas":
                        field["checked"] = True
                self._text = "Step 1 of 2 Category: SaaS"
            elif selector == "#continue":
                self._text = "Step 2 of 2 Done\nThanks, you are submitted"
                self._fields = []

    page = Chips(
        "Step 1 of 2\nPick a category to continue",
        [
            {"tag": "button", "type": "button", "selector": "#saas", "label": "SaaS", "text": "SaaS", "chip": True},
            {"tag": "button", "type": "button", "selector": "#ai", "label": "AI", "text": "AI", "chip": True},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
        ],
    )
    assert required_category_selector(page.fields(), page.content(), intake) == "#saas"
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), intake
    )
    assert page.clicks[0] == "#saas"
    assert "#ai" not in page.clicks
    assert "#continue" in page.clicks
    assert "Pick a category" not in log["reason"]


def test_required_fields_without_intake_values_need_a_richer_intake():
    page = TextPage(
        "Step 3 of 4 Details",
        [
            {"tag": "textarea", "type": "textarea", "selector": "#features", "label": "Key features", "value": "", "required": True},
            {"tag": "textarea", "type": "textarea", "selector": "#uses", "label": "Use cases", "value": "", "required": True},
            {"tag": "input", "type": "text", "selector": "#tags", "label": "Tags", "value": "", "required": True},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
        ],
    )
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "fill", "selector": "#features", "value": "invented feature"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), dict(INTAKE))
    assert log["status"] == "needs richer intake"
    assert "Key features" in log["reason"]
    assert "Use cases" in log["reason"]
    assert "Tags" in log["reason"]
    assert page.fills == []
    assert "repeat loop" not in log["reason"]


def test_filled_url_clicks_next_when_the_arrow_is_not_ready():
    class Site(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Website\nStep 1 of 3",
                [
                    {"tag": "input", "type": "url", "selector": "#url", "label": "", "value": ""},
                    {"tag": "button", "type": "button", "selector": "#next", "label": "Next", "text": "Next", "in_footer": True},
                ],
            )
            self.skipped: list[str] = []

        def advance_ready(self) -> bool:
            return False

        def click_advance(self) -> dict:
            self.skipped.append("not ready")
            return {"skipped": True, "name": "Next", "live_name": "Next", "selector": "#next"}

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#next":
                self._text = "Step 2 of 3 Details\nThanks, you are submitted"
                self._fields = []

    page = Site()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert ("#url", "https://northwind.example") in page.fills
    assert page.skipped
    assert "#next" in page.clicks
    assert log["status"] == "submitted"


def test_unsupported_choices_stay_unticked_and_a_plain_sum_is_answered():
    assert plain_sum_answer("WHAT IS 4 + 8") == "12"
    assert plain_sum_answer("Select all images with a bus. What is 4 + 8") == ""
    intake = dict(INTAKE)
    intake["platforms"] = ["web"]
    intake["pricing_summary"] = "free"
    intake["allowed_categories_for_listing"] = ["saas"]
    page = TextPage(
        "Step 2 of 3 Details\nWHAT IS 4 + 8",
        [
            {"tag": "input", "type": "checkbox", "selector": "#web", "label": "web", "nearby": "Platforms", "checked": False},
            {"tag": "input", "type": "checkbox", "selector": "#ios", "label": "ios", "nearby": "Platforms", "checked": False},
            {"tag": "input", "type": "checkbox", "selector": "#android", "label": "android", "nearby": "Platforms", "checked": False},
            {"tag": "input", "type": "radio", "selector": "#freemium", "label": "Freemium", "nearby": "Pricing", "checked": False},
            {"tag": "button", "type": "button", "selector": "#productivity", "label": "Productivity", "nearby": "Category", "chip": True},
            {"tag": "input", "type": "text", "selector": "#sum", "label": "WHAT IS 4 + 8", "value": ""},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
        ],
    )
    log = DirectoryRunner(
        page,
        CaptureModel(
            [
                {"action": "click", "selector": "#web"},
                {"action": "click", "selector": "#ios"},
                {"action": "click", "selector": "#android"},
                {"action": "click", "selector": "#freemium"},
                {"action": "click", "selector": "#productivity"},
                {"action": "stop", "reason": "done"},
            ]
        ),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), intake)
    assert ("#sum", "12") in page.fills
    assert "#web" in page.clicks
    assert "#ios" not in page.clicks
    assert "#android" not in page.clicks
    assert "#freemium" not in page.clicks
    assert "#productivity" not in page.clicks
    assert "needs richer intake" not in log["status"]


def test_span_category_chips_from_both_pages_are_clicked(tmp_path: Path):
    intake = dict(INTAKE)
    intake["allowed_categories_for_listing"] = ["saas"]
    fixtures = ("junkstartups-category.html", "scrappy-category.html")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for name in fixtures:
            raw = browser.new_page()
            page = PlaywrightPage(raw)
            proof = tmp_path / name
            log = DirectoryRunner(
                page,
                CaptureModel([{"action": "stop", "reason": "done"}]),
                allow_domains=set(),
                proof_dir=proof,
            ).run_one(
                {
                    "name": name,
                    "domain": "example.test",
                    "submit_url": (FIXTURES / name).as_uri(),
                    "free_path": "yes",
                },
                intake,
            )
            picked = raw.locator(".chip", has_text="SaaS").get_attribute("data-picked")
            badge = raw.locator("#badge")
            badge_checked = badge.is_checked() if badge.count() else False
            raw.close()
            rows = [json.loads(line) for line in (proof / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
            assert any(row.get("phase") == "click" and row.get("action") == "category" and "SaaS" in json.dumps(row) for row in rows)
            assert picked == "1"
            assert badge_checked is False
            assert "badge required" not in (log.get("reason") or "")
        browser.close()


def test_stuck_category_step_names_the_cause_before_the_timeout():
    class Stuck(TextPage):
        def advance_ready(self) -> bool:
            return True

    page = Stuck(
        "Step 3 of 4 Details\nCategory required",
        [
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
            {"tag": "input", "type": "checkbox", "selector": "#badge", "label": "Free badge", "text": "Free badge"},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "click", "selector": "#badge"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 3: Category required and not selected")
    assert "#badge" not in page.clicks
    assert page.clicks.count("#continue") < 4
    timed = DirectoryRunner(Stuck("Step 3 of 4 Details\nCategory required", []), CaptureModel([]), allow_domains={"example-dir.com"})
    timed._last_visible = "Step 3 of 4 Details\nCategory required"
    expired = timed._timeout({"directory": "scrappy"})
    assert expired["status"] == "timeout"
    assert expired["reason"].startswith("step 3: Category required and not selected")
    assert "directory exceeded" not in expired["reason"]

    required = TextPage("You must display our badge to list for free.", [{"tag": "input", "type": "text", "selector": "#name", "label": "Name", "value": ""}])
    skipped = DirectoryRunner(required, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert skipped["status"] == "skipped"
    assert skipped["reason"].startswith("badge required:")
    assert "must display our badge" in skipped["reason"]


def test_junk_description_uses_the_short_text_that_fits():
    junk = "/assets/index-CT-fptJC.js"
    short = "Northwind Notes stores shared notes."
    long = "L" * 800
    field = {
        "tag": "textarea",
        "label": "Description",
        "nearby": "0/350",
        "maxlength": "350",
        "selector": "#description",
        "value": junk,
    }
    intake = dict(INTAKE)
    intake["description_short"] = short
    intake["description_long"] = long
    assert description_is_junk(junk)
    assert description_for_field(field, intake) == short
    assert value_for_field(field, intake) == short
    assert "description_long" not in missing_intake_keys([field], intake)
    page = TextPage("Step 2 of 3 Details", [field, {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue"}])
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), intake
    )
    assert ("#description", short) in page.fills
    assert log["status"] != "needs richer intake"


def test_blank_listing_fields_are_filled_and_a_required_sum_opens_its_section():
    class Form(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#more":
                for field in self._fields:
                    field["collapsed"] = False
                    field["hidden"] = False

    page = Form(
        "Ignlab Launch\nAdd more details\nWHAT IS 6 + 8",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "Tool name", "value": "", "required": True},
            {"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "value": "", "required": True},
            {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "value": "", "required": True},
            {"tag": "textarea", "selector": "#description", "label": "Description", "value": "A tool for founders."},
            {"tag": "select", "selector": "#category", "label": "Category", "value": "Productivity", "required": True, "options": [{"label": "Productivity", "value": "Productivity"}]},
            {"tag": "input", "type": "radio", "selector": "#freemium", "label": "Freemium", "nearby": "Pricing", "checked": True},
            {"tag": "input", "type": "checkbox", "selector": "#ios", "label": "ios", "nearby": "Platforms", "checked": True},
            {"tag": "input", "type": "text", "selector": "#sum", "label": "WHAT IS 6 + 8", "value": "", "required": True, "collapsed": True},
            {"tag": "button", "type": "button", "selector": "#more", "label": "Add more details", "text": "Add more details"},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
        ],
    )
    intake = dict(INTAKE)
    intake.pop("platforms", None)
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "click", "selector": "#ios"}, {"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), intake)
    assert ("#name", "Northwind Notes") in page.fills
    assert ("#url", "https://northwind.example") in page.fills
    assert ("#tagline", INTAKE["one_line"]) in page.fills
    assert ("#sum", "14") in page.fills
    assert "#more" in page.clicks
    assert "#ios" not in page.clicks
    assert "missing categories" not in log["reason"]
    assert "Productivity" in log["reason"]

    class Quiet(TextPage):
        pass

    optional = Quiet(
        "Add more details\nWHAT IS 6 + 8",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "Tool name", "value": "Northwind Notes"},
            {"tag": "input", "type": "text", "selector": "#sum", "label": "WHAT IS 6 + 8", "value": "", "collapsed": True},
            {"tag": "button", "type": "button", "selector": "#more", "label": "Add more details", "text": "Add more details"},
        ],
    )
    DirectoryRunner(optional, CaptureModel([{"action": "click", "selector": "#more"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), intake
    )
    assert "#more" not in optional.clicks


def test_live_category_markup_is_selected(tmp_path: Path):
    intake = dict(INTAKE)
    intake["allowed_categories_for_listing"] = ["saas"]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "scrappy-live-category.html").as_uri())
        scanned = page.fields()
        names = [(field.get("chip"), (field.get("text") or field.get("accessible_name") or "").strip()) for field in scanned]
        assert any(chip and text == "SaaS" for chip, text in names)
        assert not any(chip and text == "Category *" for chip, text in names)
        assert not any(field.get("type") == "checkbox" and field.get("value") == "saas" for field in scanned)
        proof = tmp_path / "scrappy"
        DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=proof,
        ).run_one(
            {"name": "Scrappy", "domain": "scrappy.test", "submit_url": (FIXTURES / "scrappy-live-category.html").as_uri(), "free_path": "yes"},
            intake,
        )
        assert raw.locator("input[value='saas']").is_checked()
        rows = [json.loads(line) for line in (proof / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        assert any(row.get("phase") == "click" and row.get("action") == "category" and "SaaS" in json.dumps(row) for row in rows)
        raw.close()

        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "junkstartups-live-category.html").as_uri())
        before = page.fields()
        assert not any((field.get("text") or "") == "SaaS" for field in before)
        assert any(field.get("chip") and "Developer Tools" in (field.get("text") or "") for field in before)
        assert any("Show all" in (field.get("text") or "") for field in before)
        proof = tmp_path / "junk"
        DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=proof,
        ).run_one(
            {"name": "Junk", "domain": "junk.test", "submit_url": (FIXTURES / "junkstartups-live-category.html").as_uri(), "free_path": "yes"},
            intake,
        )
        pressed = raw.locator("button", has_text="SaaS").get_attribute("aria-pressed")
        assert pressed == "true"
        rows = [json.loads(line) for line in (proof / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        assert any(row.get("action") == "show-all" for row in rows)
        assert any(row.get("action") == "category" and "SaaS" in json.dumps(row) for row in rows)
        raw.close()

        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "ignlab-live-form.html").as_uri())
        ign = page.fields()
        chip_text = " ".join((field.get("text") or "") for field in ign if field.get("chip"))
        assert "TOOL NAME" not in chip_text
        assert "WEBSITE URL" not in chip_text
        assert "WHAT IS 6 + 8" not in chip_text
        proof = tmp_path / "ignlab"
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=proof,
        ).run_one(
            {"name": "Ignlab", "domain": "ignlab.test", "submit_url": (FIXTURES / "ignlab-live-form.html").as_uri(), "free_path": "yes"},
            intake,
        )
        assert raw.locator("input[name='name']").input_value() == "Northwind Notes"
        assert raw.locator("input[name='url']").input_value() == "https://northwind.example"
        assert raw.locator("input[name='tagline']").input_value() == INTAKE["one_line"]
        assert raw.locator("input[name='math_answer']").input_value() == "14"
        assert raw.locator("input[value='ios']").is_checked() is False
        assert raw.locator("details").evaluate("el => el.open") is False
        assert "missing categories" not in (log.get("reason") or "")
        assert "Productivity" in (log.get("reason") or "")
        raw.close()

        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "add-page-description.html").as_uri())
        described = next(field for field in page.fields() if field.get("tag") == "textarea")
        raw.close()
        browser.close()
    short = "s" * 126
    long = "L" * 341
    sized = dict(INTAKE)
    sized["description_short"] = short
    sized["description_long"] = long
    assert required_min_length(described) == 0
    assert field_max_length(described) == 350
    assert description_for_field(described, sized) == long
    assert value_for_field(described, sized) == long
    assert "description_long" not in missing_intake_keys([described], sized)


def test_category_star_and_math_answer_follow_the_live_form():
    class Stuck(TextPage):
        def advance_ready(self) -> bool:
            return True

    stuck = Stuck(
        "Step 3 of 4 Details\nCategory *",
        [
            {"tag": "label", "selector": "#heading", "label": "Category *", "text": "Category *"},
            {"tag": "label", "selector": "#market", "label": "Marketplace", "text": "Marketplace", "chip": True},
            {"tag": "button", "type": "button", "selector": "#continue", "label": "Continue", "text": "Continue", "in_footer": True},
        ],
    )
    intake = dict(INTAKE)
    intake["allowed_categories_for_listing"] = ["saas"]
    log = DirectoryRunner(stuck, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), intake
    )
    assert log["reason"].startswith("step 3: Category required and not selected")
    assert stuck.clicks.count("#continue") < 4

    class Form(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Submit\nWHAT IS 6 + 8\nAdd more details",
                [
                    {"tag": "input", "type": "text", "name": "name", "selector": "input[name=name]", "label": "TOOL NAME", "value": "", "required": True},
                    {"tag": "input", "type": "url", "name": "url", "selector": "input[name=url]", "label": "WEBSITE URL", "value": "", "required": True},
                    {"tag": "input", "type": "text", "name": "tagline", "selector": "input[name=tagline]", "label": "TAGLINE", "value": "", "required": True},
                    {"tag": "input", "type": "text", "name": "math_answer", "selector": "input[name=math_answer]", "label": "", "value": ""},
                    {"tag": "input", "type": "text", "name": "extra", "selector": "#extra", "label": "", "value": ""},
                    {
                        "tag": "select",
                        "name": "category",
                        "selector": "#category",
                        "label": "Category",
                        "value": "Productivity",
                        "required": True,
                        "options": [
                            {"label": "Productivity", "value": "Productivity"},
                            {"label": "Developer Tools", "value": "Developer Tools"},
                            {"label": "AI", "value": "AI"},
                        ],
                    },
                    {"tag": "input", "type": "checkbox", "selector": "#ios", "label": "ios", "nearby": "Platforms", "collapsed": True},
                    {"tag": "button", "type": "button", "selector": "#more", "label": "Add more details", "text": "Add more details"},
                ],
            )
            self.picks: list[tuple[str, str]] = []

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = choice

    blank = Form()
    fields = blank.fields()
    assert sum_field_selector(fields, blank.content()) == "input[name=math_answer]"
    blocked = DirectoryRunner(blank, CaptureModel([{"action": "click", "selector": "#ios"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), intake
    )
    assert ("input[name=name]", "Northwind Notes") in blank.fills
    assert ("input[name=url]", "https://northwind.example") in blank.fills
    assert ("input[name=tagline]", INTAKE["one_line"]) in blank.fills
    assert ("input[name=math_answer]", "14") in blank.fills
    assert "#more" not in blank.clicks
    assert "#ios" not in blank.clicks
    assert blank.picks == []
    assert "missing categories" not in blocked["reason"]
    assert "Productivity" in blocked["reason"]

    matched = Form()
    chosen = dict(intake)
    chosen["tags"] = ["AI"]
    DirectoryRunner(matched, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), chosen
    )
    assert ("#category", "AI") in matched.picks
    assert "#more" not in matched.clicks


def test_live_step_controls_from_the_retest(tmp_path: Path):
    sentence = "Compare resale ticket prices across major ticket sites, fees included"
    intake = dict(INTAKE)
    intake["one_line"] = sentence
    intake["tags"] = ["tickets"]
    intake["allowed_categories_for_listing"] = ["saas"]
    tagline = {
        "tag": "input",
        "type": "text",
        "selector": "#tagline",
        "label": "Tagline",
        "accessible_name": sentence,
        "value": sentence,
    }
    show = {"tag": "button", "type": "button", "selector": "#show", "text": "Show all (12 more)", "label": "Show all (12 more)"}
    chip = {"tag": "button", "type": "button", "selector": "#ai", "text": "AI / ML", "label": "AI / ML", "chip": True}
    visible = "Step 1 of 2\nPick a category to continue"
    assert required_category_selector([tagline, chip, show], visible, intake) == ""
    assert category_reveal_selector([tagline, chip, show], visible, intake) == "#show"
    shots = {
        "tag": "input",
        "type": "url",
        "name": "screenshot_urls",
        "selector": "#shots",
        "label": "screenshot_urls",
        "hidden": True,
        "collapsed": True,
        "value": "",
    }
    assert value_for_field(shots, intake) == ""

    class Boom(TextPage):
        def fill(self, selector: str, value: str) -> None:
            if selector == "#shots":
                raise TimeoutError("locator.fill: Timeout 8000ms exceeded")
            self.fills.append((selector, value))
            for field in self._fields:
                if field.get("selector") == selector:
                    field["value"] = value

    hidden = Boom(
        "Submit\nWHAT IS 6 + 8?\nAdd more details",
        [
            shots,
            {"tag": "input", "type": "text", "name": "math_answer", "selector": "#math", "label": "", "value": ""},
            {"tag": "input", "type": "text", "name": "name", "selector": "#name", "label": "Tool name", "value": "", "required": True},
            {"tag": "input", "type": "url", "name": "url", "selector": "#url", "label": "Website URL", "value": "", "required": True},
            {"tag": "input", "type": "text", "name": "tagline", "selector": "#tag", "label": "Tagline", "value": "", "required": True},
            {
                "tag": "select",
                "name": "category",
                "selector": "#category",
                "label": "Category",
                "value": "Productivity",
                "required": True,
                "options": [{"label": "Productivity", "value": "Productivity"}, {"label": "AI", "value": "AI"}],
            },
            {"tag": "input", "type": "checkbox", "selector": "#ios", "label": "ios", "nearby": "Platforms", "collapsed": True, "hidden": True},
            {"tag": "button", "type": "button", "selector": "#more", "label": "Add more details", "text": "Add more details"},
        ],
    )
    blocked = DirectoryRunner(hidden, CaptureModel([{"action": "click", "selector": "#ios"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert ("#math", "14") in hidden.fills
    assert "#shots" not in [item[0] for item in hidden.fills]
    assert "#more" not in hidden.clicks
    assert "#ios" not in hidden.clicks
    assert "missing categories" not in blocked["reason"]
    assert "Productivity" in blocked["reason"]

    class Later(TextPage):
        def advance_ready(self) -> bool:
            return True

        def click_advance(self) -> None:
            return None

    later = Later(
        "Step 2 of 3 Details",
        [
            {"tag": "textarea", "selector": "#description", "label": "Description", "value": "Northwind Notes stores shared notes."},
            {"tag": "input", "type": "text", "selector": "#keywords", "label": "Keywords", "value": ""},
            {"tag": "button", "type": "button", "selector": "#next", "label": "Next", "text": "Next", "in_footer": True},
        ],
    )
    missed = DirectoryRunner(later, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert missed["reason"].startswith("step 2:")
    assert "advance button was not clicked" in missed["reason"]

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "junk-tagline-show-all.html").as_uri())
        proof = tmp_path / "junk"
        DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=proof).run_one(
            {"name": "Junk", "domain": "junk.test", "submit_url": (FIXTURES / "junk-tagline-show-all.html").as_uri(), "free_path": "yes"},
            intake,
        )
        assert raw.locator("#saas").get_attribute("aria-pressed") == "true"
        rows = [json.loads(line) for line in (proof / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        assert any(row.get("action") == "show-all" for row in rows)
        assert any(row.get("action") == "category" and "SaaS" in json.dumps(row) for row in rows)
        assert not any(row.get("action") == "category" and row.get("selector") == "#tagline" for row in rows)
        raw.close()

        raw = browser.new_page()
        page = PlaywrightPage(raw)
        DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / "fetch").run_one(
            {"name": "Scrappy", "domain": "scrappy.test", "submit_url": (FIXTURES / "scrappy-fetch-details.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("#fetch").get_attribute("data-clicked") == "1"
        assert raw.locator("#continue").get_attribute("data-clicked") is None
        raw.close()

        raw = browser.new_page()
        page = PlaywrightPage(raw)
        DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / "skip").run_one(
            {"name": "Scrappy", "domain": "scrappy.test", "submit_url": (FIXTURES / "scrappy-skip-by-hand.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("#skip").get_attribute("data-clicked") == "1"
        raw.close()

        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "value-buttons.html").as_uri())
        named = {field.get("selector"): field.get("accessible_name") for field in page.fields()}
        assert named.get("#next") == "Next"
        assert named.get("#go") == "Continue"
        assert named.get("#send") == "Submit"
        assert named.get("#tagline") != "Compare resale ticket prices across major ticket sites, fees included"
        raw.close()

        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "add-page-later-next.html").as_uri())
        listing = page.fields()
        assert any(field.get("selector") == "#next" and field.get("accessible_name") == "Next" for field in listing)
        DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / "next").run_one(
            {"name": "Add page", "domain": "add.test", "submit_url": (FIXTURES / "add-page-later-next.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("#next").get_attribute("data-clicked") == "1"
        assert raw.locator("#keywords").input_value() == ""
        raw.close()

        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / "ign").run_one(
            {"name": "Ignlab", "domain": "ign.test", "submit_url": (FIXTURES / "ignlab-hidden-sum.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("input[name='math_answer']").input_value() == "14"
        assert raw.locator("input[name='screenshot_urls']").input_value() == ""
        assert raw.locator("details").evaluate("el => el.open") is False
        assert raw.locator("input[value='ios']").is_checked() is False
        assert (log.get("reason") or "").startswith("category Productivity is not in the intake")
        assert "idle:" not in (log.get("reason") or "")
        assert raw.locator("#places").get_attribute("data-clicked") is None
        raw.close()
        browser.close()


def test_subcategory_is_chosen_after_the_category_reload_and_ads_are_not_site_errors(tmp_path: Path):
    class Form(TextPage):
        def __init__(self, options: list[str]) -> None:
            self.options = options
            self.phase = 1
            self.picks: list[tuple[str, str]] = []
            self.order: list[tuple[str, str]] = []
            self.reloads = 0
            super().__init__("Step 3 of 4 Category", self._view())

        def _view(self) -> list[dict]:
            if self.phase == 1:
                sub = {"tag": "select", "selector": "#f_PodkatId", "name": "f_PodkatId", "label": "Subcategory", "disabled": True, "options": []}
            elif self.phase == 2:
                sub = {
                    "tag": "select",
                    "selector": "#f_PodkatId",
                    "name": "f_PodkatId",
                    "label": "Subcategory",
                    "disabled": False,
                    "value": "",
                    "options": [{"label": item, "value": item} for item in self.options],
                }
            else:
                sub = {
                    "tag": "select",
                    "selector": "#f_PodkatId",
                    "name": "f_PodkatId",
                    "label": "Subcategory",
                    "value": self.picks[-1][1] if self.picks else "",
                    "options": [{"label": item, "value": item} for item in self.options],
                }
            chip = [{"tag": "span", "selector": "#chip", "text": self.picks[-1][1], "chip": True}] if self.phase == 3 else []
            return [
                {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports" if self.phase > 1 else "", "options": [{"label": "Sports", "value": "Sports"}, {"label": "Cooking", "value": "Cooking"}]},
                sub,
                *chip,
                {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
            ]

        def fields(self) -> list[dict]:
            return self._fields

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            self.order.append(("select", selector))
            if selector == "#f_KatId":
                self.phase = 2
                self.url = "https://example-dir.com/siteadd?kat=sports"
                self._text = "Step 3 of 4 Category\nYour site will be added to: No subcategory chosen yet"
            elif selector == "#f_PodkatId":
                self.phase = 3
                self.url = "https://example-dir.com/siteadd?sub=tickets"
                self._text = "Step 3 of 4 Category\nYour site will be added to: Events tickets"
            self._fields = self._view()

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            self.order.append(("click", selector))
            if selector == "#finish":
                self._text = "Thanks, you are submitted"

        def reload(self) -> None:
            self.reloads += 1

    intake = dict(INTAKE)
    intake["tags"] = ["tickets", "events", "sports"]
    page = Form(["Events", "Events tickets"])
    DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), intake
    )
    assert page.picks[0] == ("#f_KatId", "Sports")
    assert ("#f_PodkatId", "Events tickets") in page.picks
    assert ("select", "#f_PodkatId") in page.order
    assert ("click", "#finish") in page.order
    assert page.order.index(("select", "#f_PodkatId")) < page.order.index(("click", "#finish"))

    missed = Form(["Cooking", "Gardening"])
    log = DirectoryRunner(missed, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), intake
    )
    assert log["reason"] == "step 3: no subcategory matches the intake"
    assert "#finish" not in missed.clicks

    class Ads(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Category\nPlease go back and choose at least one subcategory.",
                [{"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True}],
            )
            self.reloads = 0
            self.network_events = [
                {"method": "GET", "url": "https://pagead2.googlesyndication.com/pagead/js/ads", "status": 0, "failure": "net::ERR_BLOCKED_BY_CLIENT"},
                {"method": "GET", "url": "https://spotxchange.com/ads", "status": 403, "failure": "blocked"},
                {"method": "GET", "url": "https://fundingchoicesmessages.google.com/i", "status": 0, "failure": "failed"},
            ]

        def advance_ready(self) -> bool:
            return True

        def click_advance(self) -> dict:
            self.clicks.append("advance")
            self.url = "https://example-dir.com/siteadd/end_0_0.php"
            self._text = "Please go back and choose at least one subcategory."
            return {"role": "button", "name": "Finish", "tag": "button", "live_name": "Finish", "inner_text": "Finish", "selector": "role=button[name=Finish]"}

        def reload(self) -> None:
            self.reloads += 1

    ads = Ads()
    ad_log = DirectoryRunner(ads, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert ads.reloads == 0
    assert "site error" not in ad_log["reason"]
    assert ad_log["reason"].startswith("step 3:")
    assert "subcategory" in ad_log["reason"]


def test_no_subcategory_text_is_not_a_chip_and_a_reload_is_reread():
    visible = "Step 3 of 4 Category\nYour site will be added to: No subcategory chosen yet"
    select = {
        "tag": "select",
        "selector": "#f_PodkatId",
        "name": "f_PodkatId",
        "label": "Subcategory",
        "disabled": False,
        "options": [{"label": "Events", "value": "Events"}, {"label": "Events tickets", "value": "Events tickets"}],
    }
    intake = {"tags": ["tickets", "events", "sports"]}
    assert subcategory_chip_present([select], visible) is False
    assert subcategory_hold([select], intake, visible) == "wait"
    link = {
        "tag": "a",
        "selector": "#places",
        "href": "https://example.com/places",
        "text": "See free places to launch your product",
        "in_form": False,
    }
    queue = {"tag": "button", "type": "button", "selector": "#queue", "text": "Queue", "label": "Queue", "in_form": False}
    assert launch_decision([link], "Launching elsewhere too? See free places to launch your product") == ""
    assert launch_decision([link, queue], "Launch schedule") == "#queue"

    class Reload(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Category\nYour site will be added to: No subcategory chosen yet",
                [
                    {
                        "tag": "select",
                        "selector": "#f_KatId",
                        "name": "f_KatId",
                        "label": "Category",
                        "value": "",
                        "options": [{"label": "Sports", "value": "Sports"}],
                    },
                    {
                        "tag": "select",
                        "selector": "#f_PodkatId",
                        "name": "f_PodkatId",
                        "label": "Subcategory",
                        "disabled": True,
                        "options": [],
                    },
                    {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish"},
                ],
            )
            self.blow = False
            self.waited = 0

        def fields(self) -> list[dict]:
            if self.blow:
                self.blow = False
                raise RuntimeError("Execution context was destroyed, most likely because of a navigation")
            return self._fields

        def wait_seconds(self, seconds: float) -> None:
            self.waited += 1

        def select_option(self, selector: str, choice: str) -> None:
            self.picks = getattr(self, "picks", [])
            self.picks.append((selector, choice))
            self.blow = True
            if selector == "#f_KatId":
                self._fields = [
                    {
                        "tag": "select",
                        "selector": "#f_KatId",
                        "name": "f_KatId",
                        "label": "Category",
                        "value": "Sports",
                        "options": [{"label": "Sports", "value": "Sports"}],
                    },
                    {
                        "tag": "select",
                        "selector": "#f_PodkatId",
                        "name": "f_PodkatId",
                        "label": "Subcategory",
                        "disabled": False,
                        "value": "",
                        "options": [
                            {"label": "Events", "value": "Events"},
                            {"label": "Events tickets", "value": "Events tickets"},
                        ],
                    },
                    {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish"},
                ]
            elif selector == "#f_PodkatId":
                self._text = "Step 3 of 4 Category\nYour site will be added to: Events tickets"
                self._fields = [
                    *self._fields[:-1],
                    {"tag": "span", "selector": "#chip", "text": choice, "chip": True},
                    self._fields[-1],
                ]

    page = Reload()
    DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}}
    )
    assert page.waited >= 1
    assert ("#f_PodkatId", "Events tickets") in page.picks


def test_slow_category_reload_checks_subcategory_before_finish(tmp_path: Path):
    class Slow(TextPage):
        def __init__(self, delay: float, options: list[str]) -> None:
            self.delay = delay
            self.options = options
            self.now = 0.0
            self.due: float | None = None
            self.phase = 1
            self.picks: list[tuple[str, str]] = []
            self.early = 0
            super().__init__("Step 3 of 4 Category", self._view())

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)
            self._release()

        def advance_ready(self) -> bool:
            return True

        def _view(self) -> list[dict]:
            if self.phase == 1:
                sub = {"tag": "select", "selector": "#f_PodkatId", "name": "f_PodkatId", "label": "Subcategory", "disabled": True, "options": []}
            elif self.phase == 2:
                sub = {
                    "tag": "select",
                    "selector": "#f_PodkatId",
                    "name": "f_PodkatId",
                    "label": "Subcategory",
                    "disabled": False,
                    "value": "",
                    "options": [{"label": item, "value": item} for item in self.options],
                }
            else:
                sub = {
                    "tag": "select",
                    "selector": "#f_PodkatId",
                    "name": "f_PodkatId",
                    "label": "Subcategory",
                    "value": "Events tickets",
                    "options": [{"label": item, "value": item} for item in self.options],
                }
            chip = [{"tag": "span", "selector": "#chip", "text": "Events tickets", "chip": True}] if self.phase == 3 else []
            return [
                {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports" if self.phase > 1 else "", "options": [{"label": "Sports", "value": "Sports"}]},
                sub,
                *chip,
                {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
            ]

        def fields(self) -> list[dict]:
            self._release()
            return self._fields

        def _release(self) -> None:
            if self.due is None or self.now < self.due:
                return
            self.due = None
            self.phase = 2
            self.url = "https://example-dir.com/siteadd?kat=sports"
            self._text = "Step 3 of 4 Category\nYour site will be added to: No subcategory chosen yet"
            self._fields = self._view()

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            if selector == "#f_KatId":
                self.due = self.now + self.delay
                self._text = "Step 3 of 4 Category\nYour site will be added to: No subcategory chosen yet"
                self._fields = [
                    {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": choice, "options": [{"label": "Sports", "value": "Sports"}]},
                    {"tag": "select", "selector": "#f_PodkatId", "name": "f_PodkatId", "label": "Subcategory", "disabled": True, "options": []},
                    {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
                ]
                return
            self.phase = 3
            self._text = "Step 3 of 4 Category\nYour site will be added to: Events tickets"
            self._fields = self._view()

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#finish" and self.phase < 3:
                self.early += 1
            if selector == "#finish":
                self._text = "Step 4 of 4 Done\nThanks, you are submitted"

    intake = dict(INTAKE)
    intake["tags"] = ["tickets", "events", "sports"]
    for delay in (0.3, 1.5):
        matched = Slow(delay, ["Events", "Events tickets"])
        proof = tmp_path / f"match-{delay}"
        DirectoryRunner(
            matched,
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains={"example-dir.com"},
            proof_dir=proof,
            clock=lambda page=matched: page.now,
            timeout_seconds=300,
        ).run_one(_directory(), intake)
        assert matched.picks[0] == ("#f_KatId", "Sports")
        assert ("#f_PodkatId", "Events tickets") in matched.picks
        assert matched.early == 0
        assert "#chip" not in matched.clicks
        rows = [json.loads(line) for line in (proof / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        assert any(row.get("action") == "subcategory" and row.get("file") == "Events tickets" for row in rows)

        missed = Slow(delay, ["Cooking", "Gardening"])
        log = DirectoryRunner(
            missed,
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains={"example-dir.com"},
            clock=lambda page=missed: page.now,
            timeout_seconds=300,
        ).run_one(_directory(), intake)
        assert log["reason"] == "step 3: no subcategory matches the intake"
        assert missed.early == 0
        assert "#finish" not in missed.clicks


def test_numeric_option_value_is_not_clicked_as_a_chip():
    select = {
        "tag": "select",
        "selector": "#f_PodkatId",
        "name": "f_PodkatId",
        "label": "Subcategory",
        "value": "32",
        "options": [
            {"label": "Events", "value": "31"},
            {"label": "Events tickets", "value": "32", "selected": True},
        ],
    }
    chip = {"tag": "span", "selector": "#chip", "text": "Events tickets", "chip": True}
    visible = "Step 3 of 4 Category\nYour site will be added to: Events tickets"
    assert selected_option_label(select) == "Events tickets"
    assert required_category_selector([select, chip], visible, {"tags": ["tickets", "events", "sports"]}) == ""

    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                visible,
                [
                    {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports", "options": [{"label": "Sports", "value": "Sports"}]},
                    dict(select),
                    dict(chip),
                    {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
                ],
            )

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#finish":
                self._text = "Step 4 of 4 Done\nThanks, you are submitted"

    page = Page()
    DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}}
    )
    assert "#chip" not in page.clicks
    assert "#finish" in page.clicks


def test_destroyed_context_on_the_field_read_is_retried():
    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Category\nYour site will be added to: No subcategory chosen yet",
                [
                    {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "", "options": [{"label": "Sports", "value": "Sports"}]},
                    {"tag": "select", "selector": "#f_PodkatId", "name": "f_PodkatId", "label": "Subcategory", "disabled": True, "options": []},
                    {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
                ],
            )
            self.now = 0.0
            self.due: float | None = None
            self.raised = False
            self.waited = 0
            self.picks: list[tuple[str, str]] = []

        def wait_seconds(self, seconds: float) -> None:
            self.waited += 1
            self.now += float(seconds)
            self._release()

        def fields(self) -> list[dict]:
            if self.due is not None and self.now < self.due and not self.raised:
                self.raised = True
                raise RuntimeError("Execution context was destroyed, most likely because of a navigation")
            self._release()
            return self._fields

        def _release(self) -> None:
            if self.due is None or self.now < self.due:
                return
            self.due = None
            self._text = "Step 3 of 4 Category\nYour site will be added to: No subcategory chosen yet"
            self._fields = [
                {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports", "options": [{"label": "Sports", "value": "Sports"}]},
                {
                    "tag": "select",
                    "selector": "#f_PodkatId",
                    "name": "f_PodkatId",
                    "label": "Subcategory",
                    "disabled": False,
                    "value": "",
                    "options": [
                        {"label": "Events", "value": "31"},
                        {"label": "Events tickets", "value": "32"},
                    ],
                },
                {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
            ]

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            if selector == "#f_KatId":
                self.due = self.now + 0.05
                self._fields = [
                    {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports", "options": [{"label": "Sports", "value": "Sports"}]},
                    {"tag": "select", "selector": "#f_PodkatId", "name": "f_PodkatId", "label": "Subcategory", "disabled": True, "options": []},
                    {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
                ]
                return
            self._text = "Step 3 of 4 Category\nYour site will be added to: Events tickets"
            self._fields = [
                *self._fields[:-1],
                {"tag": "span", "selector": "#chip", "text": choice, "chip": True, "value": ""},
                {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
            ]

    page = Page()
    DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        clock=lambda current=page: current.now,
        timeout_seconds=300,
    ).run_one(_directory(), {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}})
    assert page.raised is True
    assert page.waited >= 1
    assert ("#f_PodkatId", "Events tickets") in page.picks


def test_subcategory_reload_is_read_again_before_finish(tmp_path: Path):
    class Page(TextPage):
        def __init__(self, delay: float) -> None:
            self.delay = delay
            self.now = 0.0
            self.list_due: float | None = None
            self.chip_due: float | None = None
            self.phase = 1
            self.picks: list[tuple[str, str]] = []
            self.early = 0
            super().__init__("Step 3 of 4 Category", self._view())

        def wait_seconds(self, seconds: float) -> None:
            self.now += float(seconds)
            self._release()

        def advance_ready(self) -> bool:
            return True

        def fields(self) -> list[dict]:
            self._release()
            return self._fields

        def _options(self) -> list[dict]:
            return [
                {"label": "Events", "value": "31"},
                {"label": "Events tickets", "value": "32"},
            ]

        def _view(self) -> list[dict]:
            if self.phase == 1:
                sub = {"tag": "select", "selector": "#f_PodkatId", "name": "f_PodkatId", "label": "Subcategory", "disabled": True, "options": []}
                chip: list[dict] = []
                button = [{"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True}]
            elif self.phase == 2:
                sub = {"tag": "select", "selector": "#f_PodkatId", "name": "f_PodkatId", "label": "Subcategory", "disabled": False, "value": "", "options": self._options()}
                chip = []
                button = [{"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True}]
            else:
                sub = {
                    "tag": "select",
                    "selector": "#f_PodkatId",
                    "name": "f_PodkatId",
                    "label": "Subcategory",
                    "value": "32",
                    "options": [{**item, "selected": item["value"] == "32"} for item in self._options()],
                }
                chip = [{"tag": "span", "selector": "#chip", "text": "Events tickets", "chip": True}]
                button = [{"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True}]
            return [
                {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports" if self.phase > 1 else "", "options": [{"label": "Sports", "value": "Sports"}]},
                sub,
                *chip,
                *button,
            ]

        def _release(self) -> None:
            if self.list_due is not None and self.now >= self.list_due:
                self.list_due = None
                self.phase = 2
                self._text = "Step 3 of 4 Category\nYour site will be added to: No subcategory chosen yet"
                self._fields = self._view()
            if self.chip_due is not None and self.now >= self.chip_due:
                self.chip_due = None
                self.phase = 3
                self._text = "Step 3 of 4 Category\nYour site will be added to: Events tickets"
                self._fields = self._view()

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            if selector == "#f_KatId":
                self.list_due = self.now + self.delay
                self._fields = [
                    {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports", "options": [{"label": "Sports", "value": "Sports"}]},
                    {"tag": "select", "selector": "#f_PodkatId", "name": "f_PodkatId", "label": "Subcategory", "disabled": True, "options": []},
                    {"tag": "button", "type": "button", "selector": "#finish", "label": "Finish", "text": "Finish", "in_footer": True},
                ]
                return
            self.chip_due = self.now + self.delay
            self._text = "Step 3 of 4 Category"
            self._fields = [
                {"tag": "select", "selector": "#f_KatId", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports", "options": [{"label": "Sports", "value": "Sports"}]},
                {
                    "tag": "select",
                    "selector": "#f_PodkatId",
                    "name": "f_PodkatId",
                    "label": "Subcategory",
                    "value": "32",
                    "options": [{**item, "selected": item["value"] == "32"} for item in self._options()],
                },
            ]

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#finish" and self.phase < 3:
                self.early += 1
            if selector == "#finish":
                self._text = "Step 4 of 4 Done\nThanks, you are submitted"

    intake = {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}}
    for delay in (0.3, 1.5):
        page = Page(delay)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains={"example-dir.com"},
            clock=lambda current=page: current.now,
            timeout_seconds=300,
        ).run_one(_directory(), intake)
        assert ("#f_PodkatId", "Events tickets") in page.picks
        assert page.early == 0
        assert "#chip" not in page.clicks
        assert "#finish" in page.clicks
        assert "advance button not found" not in (log.get("reason") or "")


def test_ignlab_same_page_reread_does_not_reload():
    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Launching elsewhere too? See free places to launch your product\nWHAT IS 6 + 8",
                [
                    {"tag": "a", "selector": "#places", "href": "https://example.com/places", "text": "See free places to launch your product", "in_form": False},
                    {"tag": "input", "type": "text", "selector": "#name", "label": "Tool name", "name": "name", "value": "", "required": True, "in_form": True},
                    {"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "name": "url", "value": "", "required": True, "in_form": True},
                    {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "name": "tagline", "value": "", "required": True, "in_form": True},
                    {
                        "tag": "select",
                        "selector": "#category",
                        "label": "Category",
                        "name": "category",
                        "value": "Productivity",
                        "required": True,
                        "in_form": True,
                        "options": [{"label": "Productivity", "value": "Productivity"}],
                    },
                    {"tag": "input", "type": "text", "selector": "#math", "name": "math_answer", "label": "", "value": "", "in_form": True},
                    {"tag": "input", "type": "url", "name": "screenshot_urls", "selector": "#shots", "label": "screenshot_urls", "hidden": True, "collapsed": True, "in_form": True},
                    {"tag": "button", "type": "button", "selector": "#more", "label": "Add more details", "text": "Add more details", "in_form": True},
                ],
            )
            self.reloads = 0

        def reload(self) -> None:
            self.reloads += 1
            for field in self._fields:
                if str(field.get("tag") or "") == "input":
                    field["value"] = ""

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)

    page = Page()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert page.reloads == 0
    assert ("#name", "Northwind Notes") in page.fills
    assert ("#math", "14") in page.fills
    assert "#shots" not in [item[0] for item in page.fills]
    assert "#places" not in page.clicks
    assert "#more" not in page.clicks
    assert log["reason"] == "category Productivity is not in the intake"
    assert "idle:" not in log["reason"]


def test_ignlab_fills_and_reports_the_selected_category():
    class Page(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)

    page = Page(
        "Launching elsewhere too? See free places to launch your product\nWHAT IS 6 + 8",
        [
            {"tag": "a", "selector": "#places", "href": "https://example.com/places", "text": "See free places to launch your product", "in_form": False, "in_header": False},
            {"tag": "input", "type": "text", "selector": "#name", "label": "Tool name", "name": "name", "value": "", "required": True, "in_form": True},
            {"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "name": "url", "value": "", "required": True, "in_form": True},
            {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "name": "tagline", "value": "", "required": True, "in_form": True},
            {
                "tag": "select",
                "selector": "#category",
                "label": "Category",
                "name": "category",
                "value": "Productivity",
                "required": True,
                "in_form": True,
                "options": [{"label": "Productivity", "value": "Productivity"}],
            },
            {"tag": "input", "type": "text", "selector": "#math", "name": "math_answer", "label": "", "value": "", "in_form": True},
            {"tag": "input", "type": "url", "name": "screenshot_urls", "selector": "#shots", "label": "screenshot_urls", "hidden": True, "collapsed": True, "in_form": True},
            {"tag": "button", "type": "button", "selector": "#more", "label": "Add more details", "text": "Add more details", "in_form": True},
            {"tag": "button", "type": "button", "selector": "#queue", "label": "Queue", "text": "Queue", "in_form": False},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert ("#name", "Northwind Notes") in page.fills
    assert ("#math", "14") in page.fills
    assert "#shots" not in [item[0] for item in page.fills]
    assert "#places" not in page.clicks
    assert "#more" not in page.clicks
    assert "#queue" in page.clicks
    assert log["reason"] == "category Productivity is not in the intake"


def test_turnstile_on_create_account_needs_a_person(tmp_path: Path):
    page = TextPage(
        "Step 2 of 3 Claim your listing\nVerify you are human\ncf-turnstile\nhttps://challenges.cloudflare.com/cdn-cgi/challenge-platform",
        [
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
            {"tag": "input", "type": "password", "selector": "#password", "label": "Password", "value": ""},
            {"tag": "input", "type": "checkbox", "selector": "#news", "label": "Email me product news", "text": "Email me product news"},
            {"tag": "button", "type": "button", "selector": "#google", "label": "Continue with Google", "text": "Continue with Google"},
            {"tag": "button", "type": "button", "selector": "#github", "label": "Continue with GitHub", "text": "Continue with GitHub"},
            {"tag": "button", "type": "button", "selector": "#create", "label": "Create account", "text": "Create account", "disabled": True},
        ],
    )
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "click", "selector": "#google"}, {"action": "click", "selector": "#news"}, {"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
        state_dir=tmp_path,
        signup_override="email",
    ).run_one(_directory(), dict(INTAKE))
    assert log["status"] == "needs-human"
    assert "Cloudflare Turnstile on Create account" in log["reason"]
    assert log["reason"].startswith("step 2:")
    assert page.fills == []
    assert "#news" not in page.clicks
    assert "#google" not in page.clicks
    assert "#github" not in page.clicks
    saved = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    create = next(field for field in saved["fields"] if field["selector"] == "#create")
    assert create["disabled"] is True
    assert create["label"] == "Create account"
    assert create["type"] == "button"


def test_continue_outside_the_form_is_clicked_and_sign_in_is_not(tmp_path: Path):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / "ainave").run_one(
            {"name": "Ainave", "domain": "ainave.test", "submit_url": (FIXTURES / "ainave-continue.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("#continue").get_attribute("data-clicked") == "1"
        raw.close()
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / "appboard").run_one(
            {"name": "Appboard", "domain": "appboard.test", "submit_url": (FIXTURES / "appboard-submit.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("#send").get_attribute("data-clicked") == "1"
        assert raw.locator("#x").get_attribute("data-clicked") is None
        raw.close()
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        apprater_log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / "apprater").run_one(
            {"name": "AppRater", "domain": "apprater.test", "submit_url": (FIXTURES / "apprater-submit.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("#send").get_attribute("data-clicks") == "1"
        assert raw.locator("#recommend").get_attribute("data-clicked") is None
        assert raw.locator("#upvote").get_attribute("data-clicked") is None
        assert raw.locator("#hero-mail").input_value() == ""
        assert raw.locator("#foot-mail").input_value() == ""
        assert raw.locator("#contact").input_value() == INTAKE["contact_email"]
        assert "sign-in wall" not in (apprater_log.get("reason") or "")
        raw.close()
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        weekly_log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / "weekly").run_one(
            {"name": "AppRater", "domain": "apprater.test", "submit_url": (FIXTURES / "apprater-weekly.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("#send").get_attribute("data-clicks") == "1"
        assert raw.locator("#paid").get_attribute("data-clicked") is None
        assert raw.locator("#recommend").get_attribute("data-clicked") is None
        assert raw.locator("#upvote").get_attribute("data-clicked") is None
        assert raw.locator("#hero-signup").get_attribute("data-clicked") is None
        assert raw.locator("#foot-signup").get_attribute("data-clicked") is None
        assert raw.locator("#hero-mail").input_value() == ""
        assert raw.locator("#foot-mail").input_value() == ""
        weekly_reason = weekly_log.get("reason") or ""
        assert "missing: The weekly email" not in weekly_reason
        assert "missing: THE WEEKLY EMAIL" not in weekly_reason
        assert "repeat loop" not in weekly_reason
        raw.close()
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        mozolist_log = DirectoryRunner(page, CaptureModel([{"action": "click", "selector": "#google"}, {"action": "stop", "reason": "done"}]), allow_domains=set()).run_one(
            {"name": "Mozolist", "domain": "mozolist.test", "submit_url": (FIXTURES / "mozolist-signin.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert raw.locator("#email").input_value() == INTAKE["contact_email"]
        assert raw.locator("#magic").get_attribute("data-clicked") == "1"
        assert raw.locator("#google").get_attribute("data-clicked") is None
        assert mozolist_log["status"] == "needs-human"
        assert "magic link" in (mozolist_log.get("reason") or "")
        raw.close()
        browser.close()


def test_live_apprater_dropdown_chooses_web_before_submit(tmp_path: Path):
    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    intake["tags"] = ["saas"]
    intake["logo_url"] = "https://northwindnotes.example/logo.png"
    intake["description_long"] = "A seating chart for groups."
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for name in ("apprater-platforms.html", "apprater-platforms-caret.html"):
            raw = browser.new_page()
            page = PlaywrightPage(raw)
            log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains=set(), proof_dir=tmp_path / name).run_one(
                {"name": "AppRater", "domain": "apprater.test", "submit_url": (FIXTURES / name).as_uri(), "free_path": "yes"},
                intake,
            )
            assert raw.locator("#platforms").get_attribute("data-opened") == "1"
            assert raw.locator("#platforms").inner_text().strip() == "Web"
            assert raw.locator("#archive-web").get_attribute("data-clicked") is None
            assert raw.locator("#opt-ios").get_attribute("data-clicked") is None
            assert raw.locator("#opt-android").get_attribute("data-clicked") is None
            assert raw.locator("#send").get_attribute("data-clicks") == "1"
            assert raw.locator("#image").input_value() == ""
            assert raw.locator("#tags").input_value() == ""
            assert raw.locator("#name").input_value() == "Northwind Notes"
            assert raw.locator("#description").input_value() == "A seating chart for groups."
            assert raw.locator("#done").inner_text() == "Your app has been submitted for review"
            assert log["status"] == "submitted"
            assert "post-submit page unreadable" not in (log.get("reason") or "")
            assert "Choose at least one platform" not in (log.get("reason") or "")
            raw.close()
        browser.close()


def test_details_platforms_checks_web_and_skips_the_archive(tmp_path: Path):
    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    intake["description_long"] = "A seating chart for groups."
    intake["tags"] = ["saas"]
    intake["logo_url"] = "https://northwindnotes.example/logo.png"
    base = (FIXTURES / "apprater-platforms-details.html").as_uri()

    def run(raw, model, query: str = ""):
        page = PlaywrightPage(raw)
        return DirectoryRunner(
            page,
            model,
            allow_domains=set(),
            proof_dir=tmp_path / (query or "plain"),
        ).run_one(
            {"name": "AppRater", "domain": "apprater.test", "submit_url": base + query, "free_path": "yes"},
            intake,
        )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for model in (
            CaptureModel([{"action": "stop", "reason": "done"}]),
            CaptureModel([{"action": "click", "selector": "#send"}, {"action": "stop", "reason": "done"}]),
        ):
            raw = browser.new_page()
            log = run(raw, model)
            assert raw.locator("#platforms-details").get_attribute("data-opened") == "1"
            assert raw.locator("#box-web").is_checked()
            assert raw.locator("#archive-web").get_attribute("data-clicked") is None
            assert raw.locator("#archive-search").input_value() == ""
            assert raw.locator("#opt-ios").get_attribute("data-clicked") is None
            assert raw.locator("#send").get_attribute("data-clicks") == "1"
            assert raw.locator("#image").input_value() == ""
            assert raw.locator("#tags").input_value() == ""
            assert log["status"] == "submitted"
            raw.close()
        for query in ("?sticky=1", "?keepface=1"):
            raw = browser.new_page()
            sticky = run(raw, CaptureModel([{"action": "stop", "reason": "done"}]), query)
            assert raw.locator("#box-web").is_checked()
            assert raw.locator("#platform-face").inner_text() == "Select platforms"
            assert raw.locator("#archive-web").get_attribute("data-clicked") is None
            assert raw.locator("#archive-search").input_value() == ""
            assert raw.locator("#send").get_attribute("data-clicks") == "1"
            assert sticky["status"] == "submitted"
            raw.close()
        for query in ("?noweb=1", "?disabled=1"):
            raw = browser.new_page()
            blocked = run(raw, CaptureModel([{"action": "click", "selector": "#send"}, {"action": "stop", "reason": "done"}]), query)
            assert raw.locator("#send").get_attribute("data-clicks") is None
            assert raw.locator("#archive-web").get_attribute("data-clicked") is None
            assert "missing: Platforms" in (blocked.get("reason") or "")
            raw.close()
        browser.close()


def test_stop_does_not_submit_while_another_required_field_is_empty(tmp_path: Path):
    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    intake["description_long"] = "A seating chart for groups."
    base = (FIXTURES / "apprater-platforms-details.html").as_uri()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for query, empty_id in (("?referral=1", "#referral"), ("?formsearch=1", "#form-search")):
            raw = browser.new_page()
            page = PlaywrightPage(raw)
            DirectoryRunner(
                page,
                CaptureModel([{"action": "stop", "reason": "done"}]),
                allow_domains=set(),
                proof_dir=tmp_path / query,
            ).run_one(
                {"name": "AppRater", "domain": "apprater.test", "submit_url": base + query, "free_path": "yes"},
                intake,
            )
            assert raw.locator("#box-web").is_checked()
            assert raw.locator("#archive-web").get_attribute("data-clicked") is None
            assert raw.locator("#archive-search").input_value() == ""
            assert raw.locator(empty_id).input_value() == ""
            assert raw.locator("#send").get_attribute("data-clicks") is None
            raw.close()
        browser.close()


def test_model_submit_click_waits_for_required_fields(tmp_path: Path):
    class FieldListSubmitModel:
        def __init__(self) -> None:
            self.sent: list[dict] = []
            self.choice = ""

        def complete(self, messages) -> dict:
            payload = json.loads(messages[1]["content"])
            self.sent.append(payload)
            if self.choice:
                return {"action": "stop", "reason": "done"}
            for field in payload.get("form_fields") or []:
                text = " ".join(str(field.get(key) or "") for key in ("text", "label", "accessible_name"))
                plain = " ".join(text.lower().split())
                kind = str(field.get("type") or "").lower()
                if kind == "submit" or plain == "submit" or plain.startswith("submit for review"):
                    self.choice = str(field.get("selector") or "")
                    return {"action": "click", "selector": self.choice, "reason": "send the form"}
            return {"action": "stop", "reason": "done"}

    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    intake["description_long"] = "A seating chart for groups."
    base = (FIXTURES / "apprater-platforms-details.html").as_uri()
    blocked = (
        ("?referral=1", "#referral", False),
        ("?referral=1&novalidate=1", "#referral", False),
        ("?referral=1&dsk=1", "#referral", True),
        ("?formsearch=1", "#form-search", False),
        ("?formsearch=1&novalidate=1", "#form-search", False),
        ("?formsearch=1&dsk=1", "#form-search", True),
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for query, empty_id, wants_dsk in blocked:
            raw = browser.new_page()
            model = FieldListSubmitModel()
            DirectoryRunner(PlaywrightPage(raw), model, allow_domains=set(), proof_dir=tmp_path / query).run_one(
                {"name": "AppRater", "domain": "apprater.test", "submit_url": base + query, "free_path": "yes"},
                intake,
            )
            assert model.choice
            assert "submit" not in model.choice.lower()
            if wants_dsk:
                assert "data-dsk" in model.choice
            else:
                assert model.choice == "#send"
            assert raw.locator("#box-web").is_checked()
            assert raw.locator("#archive-search").input_value() == ""
            assert raw.locator(empty_id).input_value() == ""
            assert raw.locator("[data-submit='send']").get_attribute("data-clicks") is None
            raw.close()
        for query in ("", "?dsk=1"):
            raw = browser.new_page()
            model = FieldListSubmitModel()
            log = DirectoryRunner(PlaywrightPage(raw), model, allow_domains=set(), proof_dir=tmp_path / (query or "plain")).run_one(
                {"name": "AppRater", "domain": "apprater.test", "submit_url": base + query, "free_path": "yes"},
                intake,
            )
            assert raw.locator("#box-web").is_checked()
            assert raw.locator("#archive-search").input_value() == ""
            assert raw.locator("[data-submit='send']").get_attribute("data-clicks") == "1"
            assert log["status"] == "submitted"
            raw.close()
        browser.close()


def test_free_submit_labels_wait_for_required_fields(tmp_path: Path):
    class ListedSubmitModel:
        def __init__(self) -> None:
            self.choice = ""

        def complete(self, messages) -> dict:
            payload = json.loads(messages[1]["content"])
            if self.choice:
                return {"action": "stop", "reason": "done"}
            for field in payload.get("form_fields") or []:
                plain = " ".join(str(field.get("text") or field.get("label") or "").lower().split())
                kind = str(field.get("type") or "").lower()
                tag = str(field.get("tag") or "").lower()
                if tag == "button" or kind in {"button", "submit"}:
                    if plain in {"submit free", "submit listing", "submit app", "send"}:
                        self.choice = str(field.get("selector") or "")
                        return {"action": "click", "selector": self.choice, "reason": "send the form"}
            return {"action": "stop", "reason": "done"}

    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    base = (FIXTURES / "submit-free-required.html").as_uri()
    labels = ("free", "listing", "app", "send")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for label in labels:
            for dsk in ("", "&dsk=1"):
                for novalidate in ("", "&novalidate=1"):
                    query = f"?label={label}{dsk}{novalidate}"
                    raw = browser.new_page()
                    model = ListedSubmitModel()
                    DirectoryRunner(PlaywrightPage(raw), model, allow_domains=set(), proof_dir=tmp_path / query).run_one(
                        {"name": "Example Dir", "domain": "example-dir.com", "submit_url": base + query, "free_path": "yes"},
                        intake,
                    )
                    assert model.choice
                    if dsk:
                        assert "data-dsk" in model.choice
                        assert "submit" not in model.choice.lower()
                    else:
                        assert model.choice == "#submit-free"
                    assert raw.locator("#referral").input_value() == ""
                    assert raw.locator("[data-submit='send']").get_attribute("data-clicks") is None
                    assert raw.locator("#thanks").is_hidden()
                    raw.close()
            raw = browser.new_page()
            query = f"?label={label}&filled=1"
            model = ListedSubmitModel()
            log = DirectoryRunner(PlaywrightPage(raw), model, allow_domains=set(), proof_dir=tmp_path / f"filled-{label}").run_one(
                {"name": "Example Dir", "domain": "example-dir.com", "submit_url": base + query, "free_path": "yes"},
                intake,
            )
            assert model.choice == "#submit-free"
            assert raw.locator("[data-submit='send']").get_attribute("data-clicks") == "1"
            assert raw.locator("#thanks").is_visible()
            assert log["status"] == "submitted"
            raw.close()
        browser.close()


def test_filled_send_without_an_id_clicks_once(tmp_path: Path):
    class RepeatSendModel:
        def __init__(self) -> None:
            self.choice = ""
            self.tries = 0

        def complete(self, messages) -> dict:
            payload = json.loads(messages[1]["content"])
            self.tries += 1
            if self.tries > 3:
                return {"action": "stop", "reason": "done"}
            for field in payload.get("form_fields") or []:
                plain = " ".join(str(field.get("text") or field.get("label") or "").lower().split())
                if plain == "send":
                    self.choice = str(field.get("selector") or "")
                    return {"action": "click", "selector": self.choice, "reason": "send the form"}
            return {"action": "stop", "reason": "done"}

    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    intake["product_name"] = "Northwind Notes"
    base = (FIXTURES / "submit-free-required.html").as_uri()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for query in ("?label=send&filled=1&dsk=1", "?label=send&filled=1&dsk=1&novalidate=1"):
            raw = browser.new_page()
            model = RepeatSendModel()
            log = DirectoryRunner(PlaywrightPage(raw), model, allow_domains=set(), proof_dir=tmp_path / query).run_one(
                {"name": "Example Dir", "domain": "example-dir.com", "submit_url": base + query, "free_path": "yes"},
                intake,
            )
            assert "data-dsk" in model.choice
            assert "submit" not in model.choice.lower()
            assert raw.locator("[data-submit='send']").get_attribute("data-clicks") == "1"
            assert raw.locator("#thanks").is_visible()
            assert log["status"] == "submitted"
            assert not str(log.get("reason") or "").startswith("repeat loop")
            raw.close()
        browser.close()


def test_unset_platforms_block_submit_without_a_website():
    class Page(TextPage):
        def click(self, selector: str) -> None:
            self.clicks.append(selector)

    page = Page(
        "Submit for review",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "name": "name", "value": "Northwind Notes", "required": True},
            {"tag": "button", "type": "button", "role": "combobox", "selector": "#platforms", "label": "Platforms", "text": "Select platforms", "value": "Select platforms"},
            {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
        ],
    )
    intake = dict(INTAKE)
    intake["website"] = ""
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "click", "selector": "#send"}, {"action": "click", "selector": "#send"}, {"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(name="AppRater", domain="apprater.net"), intake)
    assert page.clicks.count("#send") == 0
    assert "missing: Platforms" in (log.get("reason") or "")


def test_checked_web_counts_while_the_summary_says_select_platforms():
    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Select platforms",
                [
                    {"tag": "input", "type": "text", "selector": "#name", "label": "App name", "name": "name", "value": "Northwind Notes", "required": True},
                    {"tag": "input", "type": "url", "selector": "#website", "label": "Website URL", "name": "website", "value": "https://northwindnotes.example", "required": True},
                    {"tag": "summary", "type": "summary", "selector": "#platforms", "label": "Platforms", "text": "Select platforms", "value": "Select platforms", "required": True},
                    {"tag": "input", "type": "checkbox", "selector": "#box-web", "name": "platform", "label": "Web", "value": "Web", "checked": True},
                    {"tag": "input", "type": "search", "selector": "#archive-search", "label": "Search apps", "aria_label": "Search apps", "in_nav": True, "value": ""},
                    {"tag": "button", "type": "submit", "selector": "#send", "label": "Submit for review", "text": "Submit for review", "in_form": True},
                ],
            )
            self.opened: list[str] = []

        def choose_menu_option(self, selector: str, choice: str) -> str:
            self.opened.append(selector)
            return "missing"

        def click(self, selector: str) -> None:
            self.clicks.append(selector)
            if selector == "#send":
                self._text = "Your app has been submitted for review"

    intake = dict(INTAKE)
    intake["website"] = "https://northwindnotes.example"
    page = Page()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="AppRater", domain="apprater.net"), intake
    )
    assert page.opened == []
    assert page.clicks.count("#send") == 1
    assert all(selector != "#archive-search" for selector, _value in page.fills)
    assert log["status"] == "submitted"


def test_add_page_jump_ignores_the_ad_request_and_waits_for_a_subcategory(tmp_path: Path):
    assert proof_field_lines(
        [{"tag": "input", "type": "checkbox", "label": "Email me product news", "value": "on", "checked": False}],
        "",
    ) == ["Email me product news=unchecked"]

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        raw.goto((FIXTURES / "add-page-categories-jump.html").as_uri())
        assert page.advance_ready() is True
        raw.close()
        browser.close()

    class Replay(TextPage):
        def __init__(self) -> None:
            super().__init__("Step 1 of 4 Website", self._site())
            self.url = "https://www.add-page.com/siteadd/add_0_0.php"
            self.phase = "site"
            self.picks: list[tuple[str, str]] = []
            self.early = 0
            self.now = 0.0
            self.pauses: list[float] = []
            self.network_events = [
                {
                    "method": "GET",
                    "url": "https://www.google.com/ads/measurement/l",
                    "status": 0,
                    "failure": "net::ERR_BLOCKED_BY_ORB",
                }
            ]

        def _site(self) -> list[dict]:
            return [
                {"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "name": "url", "value": "", "required": True, "in_form": True},
                {"tag": "button", "type": "submit", "selector": "#next", "label": "Next", "text": "Next", "in_form": True},
            ]

        def _categories(self, *, ready: bool, chip: str = "") -> list[dict]:
            sub = {
                "tag": "select",
                "selector": "#pod",
                "name": "f_PodkatId",
                "label": "Subcategory",
                "disabled": not ready,
                "value": "32" if chip else "",
                "options": [] if not ready else [
                    {"label": "Events", "value": "31"},
                    {"label": "Events tickets", "value": "32", "selected": bool(chip)},
                ],
            }
            fields = [
                {"tag": "select", "selector": "#kat", "name": "f_KatId", "label": "Category", "required": True, "value": "Sports" if ready or chip else "", "options": [{"label": "Sports", "value": "Sports"}]},
                sub,
            ]
            if chip:
                fields.append({"tag": "span", "selector": "#chip", "text": chip, "chip": True})
            fields.append({"tag": "button", "type": "submit", "selector": "#finish", "label": "Finish", "text": "Finish", "in_form": True})
            return fields

        def advance_ready(self) -> bool:
            return True

        def wait_seconds(self, seconds: float) -> None:
            self.pauses.append(float(seconds))
            self.now += float(seconds)

        def click_advance(self) -> dict:
            self.clicks.append(self.phase)
            if self.phase == "site":
                self.phase = "categories"
                self.url = "https://www.add-page.com/siteadd/add_0_0.php?step=categories"
                self._text = "Step 3 of 4 Categories\nCategory\nSubcategory\nYour site will be added to: No subcategory chosen yet"
                self._fields = self._categories(ready=False)
                return {"role": "button", "name": "Next", "tag": "button", "live_name": "Next", "inner_text": "Next", "selector": "#next"}
            self.phase = "finish"
            if not any(field.get("chip") for field in self._fields):
                self.early += 1
                self.url = "https://www.add-page.com/siteadd/end_0_0.php"
                self._text = "Step 3 of 4 Categories\nThe site entry has not been added to any new subcategory."
            return {"role": "button", "name": "Finish", "tag": "button", "live_name": "Finish", "inner_text": "Finish", "selector": "#finish"}

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            if selector == "#kat":
                self._fields = self._categories(ready=True)
                return
            self._text = "Step 3 of 4 Categories\nYour site will be added to: Events tickets"
            self._fields = self._categories(ready=True, chip=choice)

    page = Replay()
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"add-page.com"},
        clock=lambda current=page: current.now,
        timeout_seconds=300,
        proof_dir=tmp_path / "add-page",
    ).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": "https://www.add-page.com/siteadd/add_0_0.php", "free_path": "yes"},
        {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}},
    )
    assert page.early == 0
    assert ("#pod", "Events tickets") in page.picks
    assert 20 not in page.pauses
    assert not str(log.get("reason") or "").startswith("step 1:")
    assert "advance button was not clicked" not in (log.get("reason") or "")


def test_categories_notice_reads_the_full_list_and_the_added_chip(tmp_path: Path):
    notice = (
        "Free. No account needed.\n1 Website\n2 Details\n3 Categories\n"
        "Site already exists in the directory. It is listed in: No subcategory yet."
    )
    account_at = notice.lower().find("account")
    already_at = notice.lower().find("already")
    assert already_at - (account_at + len("account")) == 47
    assert account_exists(notice) is False
    assert listed_subcategory(notice) == ""
    assert listed_subcategory("It is listed in: Events tickets.") == "Events tickets"
    assert subcategory_chip_present([], "Your site will be added to: No subcategory chosen yet") is False
    assert subcategory_chip_present([], "Your site will be added to: Sports and Events tickets") is True
    early = [f"Sport {index:02d}" for index in range(28)] + ["Animal Sports", "Entertainment"]
    labels = early + ["Events", "Events tickets", "Fishing"]
    select = {
        "tag": "select",
        "selector": "#pod",
        "name": "f_PodkatId",
        "label": "Subcategory",
        "options": [{"label": label, "value": str(index)} for index, label in enumerate(labels)],
    }
    intake = {"tags": ["tickets", "events", "sports"]}
    assert subcategory_match(select, intake) == "Events tickets"
    assert subcategory_match(select, {"tags": ["cooking"]}) == ""

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        options = "".join(f"<option value='{index}'>{label}</option>" for index, label in enumerate(labels))
        raw.set_content(f"<label for='f_PodkatId'>Subcategory</label><select id='f_PodkatId' name='f_PodkatId'>{options}</select>")
        page = PlaywrightPage(raw)
        scanned = next(field for field in page.fields() if field.get("name") == "f_PodkatId")
        scanned_labels = [str(opt.get("label") or "") for opt in scanned.get("options") or []]
        assert "Events tickets" in scanned_labels
        assert len(scanned_labels) == len(labels)
        raw.close()
        browser.close()

    class Replay(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Free. No account needed.\n1 Website\n2 Details\n3 Categories\nStep 1 of 4 Website",
                self._site(),
            )
            self.url = "https://www.add-page.com/siteadd/add_0_0.php"
            self.phase = "site"
            self.picks: list[tuple[str, str]] = []
            self.clicked: list[str] = []

        def _site(self) -> list[dict]:
            return [
                {"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "name": "url", "value": "", "required": True, "in_form": True},
                {"tag": "button", "type": "submit", "selector": "#next", "label": "Next", "text": "Next", "in_form": True},
            ]

        def _categories(self, *, ready: bool, chosen: str = "") -> list[dict]:
            sub = {
                "tag": "select",
                "selector": "#pod",
                "name": "f_PodkatId",
                "label": "Subcategory",
                "disabled": not ready,
                "value": "32" if chosen else "",
                "options": [] if not ready else [{"label": label, "value": str(index), "selected": label == chosen} for index, label in enumerate(labels)],
            }
            fields = [
                {
                    "tag": "select",
                    "selector": "#kat",
                    "name": "f_KatId",
                    "label": "Category",
                    "required": True,
                    "value": "Sports" if ready else "",
                    "options": [{"label": "Sports", "value": "Sports"}],
                },
                sub,
            ]
            if chosen:
                fields.append({"tag": "li", "selector": "#chosen", "text": chosen})
                fields.append({"tag": "button", "type": "button", "selector": "#remove", "label": "Remove", "text": "Remove"})
            fields.append({"tag": "button", "type": "submit", "selector": "#finish", "label": "Finish", "text": "Finish", "in_form": True})
            return fields

        def advance_ready(self) -> bool:
            return True

        def click_advance(self) -> dict:
            if self.phase == "site":
                self.phase = "categories"
                self.clicked.append("next")
                self._text = (
                    "Free. No account needed.\n1 Website\n2 Details\n3 Categories\n"
                    "Step 3 of 4 Categories\n"
                    "Site already exists in the directory. It is listed in: No subcategory yet.\n"
                    "Your site will be added to: No subcategory chosen yet"
                )
                self._fields = self._categories(ready=False)
                return {"role": "button", "name": "Next", "tag": "button", "live_name": "Next", "inner_text": "Next", "selector": "#next"}
            self.clicked.append("finish")
            self._text = "Step 4 of 4 Done"
            return {"role": "button", "name": "Finish", "tag": "button", "live_name": "Finish", "inner_text": "Finish", "selector": "#finish"}

        def click(self, selector: str, force: bool = False) -> None:
            self.clicked.append(selector)

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            if selector == "#kat":
                self._fields = self._categories(ready=True)
                return
            self._text = (
                "Free. No account needed.\n1 Website\n2 Details\n3 Categories\n"
                "Step 3 of 4 Categories\n"
                "Site already exists in the directory. It is listed in: No subcategory yet.\n"
                "Your site will be added to: Sports and Events tickets"
            )
            self._fields = self._categories(ready=True, chosen=choice)

    page = Replay()
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"add-page.com"},
        proof_dir=tmp_path / "listed",
    ).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": "https://www.add-page.com/siteadd/add_0_0.php", "free_path": "yes"},
        {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}},
    )
    assert ("#pod", "Events tickets") in page.picks
    assert "Animal Sports" not in [choice for _selector, choice in page.picks]
    assert "#remove" not in page.clicked
    assert "#chosen" not in page.clicked
    assert "login needed" not in (log.get("reason") or "")
    assert not str(log.get("reason") or "").startswith("step 3:")
    assert page.clicked.index("finish") > page.clicked.index("next")

    listed = TextPage(
        "Free. No account needed.\n1 Website\n2 Details\n3 Categories\n"
        "Step 3 of 4 Categories\nSite already exists in the directory. It is listed in: Events tickets.",
        [
            {"tag": "select", "selector": "#kat", "label": "Category", "value": "Sports", "options": [{"label": "Sports", "value": "Sports"}]},
            {"tag": "button", "type": "submit", "selector": "#finish", "label": "Finish", "text": "Finish"},
        ],
    )
    listed_log = DirectoryRunner(listed, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}}
    )
    assert listed_log["status"] == "blocked"
    assert listed_log["reason"] == "already listed in Events tickets"
    assert "#finish" not in listed.clicks


def test_added_confirmation_is_submitted_despite_the_english_sidebar(tmp_path: Path):
    sidebar = "BEFORE YOU SUBMIT\nSubmission is free\nThe site must be in English"
    added = "Your site has been added.\nIt is now listed in these subcategories: Sports › Events tickets."
    confirmation = f"{sidebar}\n{added}"
    assert validation_line(confirmation) == ""
    direct = TextPage(confirmation, [])
    direct.url = "https://www.add-page.com/siteadd/end_0_0.php"
    direct_log = DirectoryRunner(direct, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"add-page.com"}).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": "https://www.add-page.com/siteadd/end_0_0.php", "free_path": "yes"},
        dict(INTAKE),
    )
    assert direct_log["status"] == "submitted"
    assert "must be in English" not in (direct_log.get("reason") or "")
    crowded = (
        "BEFORE YOU SUBMIT The site must be in English? "
        "Your site has been added. It is now listed in these subcategories: Sports › Events tickets. "
        "Back to directory RECENTLY ADDED Why is this listed?"
    )
    assert "?" not in end_page_confirmation(crowded)
    crowded_page = TextPage(crowded, [])
    crowded_page.url = "https://www.add-page.com/siteadd/end_0_0.php"
    crowded_log = DirectoryRunner(
        crowded_page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"add-page.com"}
    ).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": "https://www.add-page.com/siteadd/end_0_0.php", "free_path": "yes"},
        dict(INTAKE),
    )
    assert crowded_log["status"] == "submitted"
    assert listed_in_these_subcategories("It is now listed in these subcategories: Sports › Events tickets.") == "Sports › Events tickets"
    for blank_name in ("-", "n/a", "none", "", "n/a ←", "—"):
        line = f"It is now listed in these subcategories: {blank_name}".rstrip()
        assert listed_in_these_subcategories(line) == ""
    northwindnotes = (
        "Add page BEFORE YOU SUBMIT Submission is free The site must be in English "
        "Your site has been added. It is now listed in these subcategories: n/a "
        "← Back to directory See your entry RECENTLY ADDED Why is this listed?"
    )
    assert listed_in_these_subcategories(end_page_confirmation(northwindnotes)) == ""
    northwindnotes_page = TextPage(northwindnotes, [])
    northwindnotes_page.url = "https://www.add-page.com/siteadd/end_0_0.php"
    northwindnotes_log = DirectoryRunner(
        northwindnotes_page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"add-page.com"}
    ).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": northwindnotes_page.url, "free_path": "yes"},
        dict(INTAKE),
    )
    assert northwindnotes_log["status"] != "submitted"
    named = " It is now listed in these subcategories: Sports › Events tickets. Back to directory RECENTLY ADDED Why?"
    for wording in (
        "Error: Your site has been added was not saved.",
        "Once approved, your site has been added to 500 directories.",
        "Review queue: your site has been added.",
        "Pending review. Your site has been added.",
        "Has your site been added? Your site has been added.",
        "Submission failed. Your site has been added.",
    ):
        false_page = TextPage(wording + named, [])
        false_page.url = "https://www.add-page.com/siteadd/end_0_0.php"
        false_log = DirectoryRunner(
            false_page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"add-page.com"}
        ).run_one(
            {"name": "Add page", "domain": "add-page.com", "submit_url": false_page.url, "free_path": "yes"},
            dict(INTAKE),
        )
        assert false_log["status"] != "submitted", wording
    assert listing_added("Your site will be added to 500 directories") is False
    assert listing_added("Your site has been added to the review queue") is False
    assert listing_added("It is now listed in these subcategories: none") is False
    assert listing_added("FAQ: what if your site has been added?") is False
    decoy = TextPage(
        "Your site has been added to the review queue.",
        [{"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "value": "", "required": True}],
    )
    decoy_log = DirectoryRunner(decoy, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert decoy_log["status"] != "submitted"
    assert listing_added("Your site has been added to our pending list and is not live yet.") is False
    assert listing_added("Once approved, your site has been added to 500 directories.") is False
    for url, text in (
        ("https://www.add-page.com/siteadd/end_0_0.php", "Your site has been added."),
        ("https://www.add-page.com/siteadd/end_0_0.php", "Your site has been added.\nIt is now listed in these subcategories:"),
        ("https://www.add-page.com/siteadd/end_0_0.php", "Your site has been added.\nIt is now listed in these subcategories: none"),
        (
            "https://www.add-page.com/siteadd/add_0_0.php?next=end_0_0.php",
            "Your site has been added.\nIt is now listed in these subcategories: Sports › Events tickets.",
        ),
    ):
        bare = TextPage(text, [])
        bare.url = url
        bare_log = DirectoryRunner(bare, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"add-page.com"}).run_one(
            {"name": "Add page", "domain": "add-page.com", "submit_url": url, "free_path": "yes"},
            dict(INTAKE),
        )
        assert bare_log["status"] != "submitted"
    reused = DirectoryRunner(decoy, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"})
    reused._finish_clicked = True
    reused._details_trips = 4
    reused_log = reused.run_one(_directory(), dict(INTAKE))
    assert reused_log["status"] != "submitted"
    assert reused._finish_clicked is False
    assert reused._details_trips == 0

    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 3 of 4 Categories\nYour site will be added to: Sports and Events tickets",
                [
                    {"tag": "select", "selector": "#kat", "label": "Category", "name": "f_KatId", "value": "Sports", "options": [{"label": "Sports", "value": "Sports"}]},
                    {
                        "tag": "select",
                        "selector": "#pod",
                        "label": "Subcategory",
                        "name": "f_PodkatId",
                        "value": "32",
                        "options": [{"label": "Events tickets", "value": "32", "selected": True}],
                    },
                    {"tag": "button", "type": "submit", "selector": "#finish", "label": "Finish", "text": "Finish"},
                ],
            )
            self.url = "https://www.add-page.com/siteadd/add_0_0.php?step=categories"

        def advance_ready(self) -> bool:
            return True

        def click_advance(self) -> dict:
            self.url = "https://www.add-page.com/siteadd/end_0_0.php"
            self._text = confirmation
            self._fields = []
            return {"role": "button", "name": "Finish", "tag": "button", "live_name": "Finish", "inner_text": "Finish", "selector": "#finish"}

    page = Page()
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"add-page.com"},
        proof_dir=tmp_path / "added",
    ).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": "https://www.add-page.com/siteadd/add_0_0.php?step=categories", "free_path": "yes"},
        {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}},
    )
    assert log["status"] == "submitted"
    assert "must be in English" not in (log.get("reason") or "")
    rows = [json.loads(line) for line in (tmp_path / "added" / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    finish = next(row for row in rows if row.get("phase") == "click" and row.get("action") == "click" and row.get("name") == "Finish")
    assert finish["url_before"].endswith("step=categories")
    assert "end_0_0.php" in finish["url_after"]


def test_skipped_details_replaces_the_script_path_description(tmp_path: Path):
    long = "L" * 341
    short = "s" * 80

    class Page(TextPage):
        def __init__(self, stored: str = "/assets/index-CT-fptJC.js") -> None:
            self.stored = stored
            super().__init__("Step 1 of 4 Website", self._site())
            self.url = "https://www.add-page.com/siteadd/add_0_0.php"
            self.phase = "site"
            self.picks: list[tuple[str, str]] = []

        def _site(self) -> list[dict]:
            return [
                {"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "name": "url", "value": "", "required": True},
                {"tag": "button", "type": "submit", "selector": "#next", "label": "Next", "text": "Next"},
            ]

        def _categories(self) -> list[dict]:
            return [
                {"tag": "button", "type": "button", "selector": "#back", "label": "← Back", "text": "← Back"},
                {"tag": "select", "selector": "#kat", "label": "Category", "name": "f_KatId", "required": True, "value": "", "options": [{"label": "Sports", "value": "Sports"}]},
                {"tag": "select", "selector": "#pod", "label": "Subcategory", "name": "f_PodkatId", "disabled": True, "options": []},
                {"tag": "button", "type": "submit", "selector": "#finish", "label": "Finish", "text": "Finish"},
            ]

        def _details(self) -> list[dict]:
            return [
                {
                    "tag": "textarea",
                    "selector": "#description",
                    "label": "Description (max. 350 characters)",
                    "name": "description",
                    "value": self.stored,
                    "maxlength": "350",
                },
                {"tag": "button", "type": "submit", "selector": "#next", "label": "Next", "text": "Next"},
            ]

        def advance_ready(self) -> bool:
            return True

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#back":
                self.phase = "details"
                self.url = "https://www.add-page.com/siteadd/add_0_0.php?step=details"
                self._text = "Step 2 of 4 Details"
                self._fields = self._details()

        def click_advance(self) -> dict:
            self.clicks.append(self.phase)
            if self.phase == "site":
                self.phase = "categories"
                self.url = "https://www.add-page.com/siteadd/add_0_0.php?step=categories"
                self._text = "Step 3 of 4 Categories\nYour site will be added to: No subcategory chosen yet"
                self._fields = self._categories()
                return {"role": "button", "name": "Next", "tag": "button", "live_name": "Next", "inner_text": "Next", "selector": "#next"}
            if self.phase == "details":
                self.phase = "categories"
                self.url = "https://www.add-page.com/siteadd/add_0_0.php?step=categories"
                self._text = "Step 3 of 4 Categories\nYour site will be added to: Sports and Events tickets"
                fields = self._categories()
                for field in fields:
                    if field.get("selector") == "#kat":
                        field["value"] = "Sports"
                    if field.get("selector") == "#pod":
                        field["disabled"] = False
                        field["value"] = "32"
                        field["options"] = [{"label": "Events tickets", "value": "32", "selected": True}]
                self._fields = fields
                return {"role": "button", "name": "Next", "tag": "button", "live_name": "Next", "inner_text": "Next", "selector": "#next"}
            self.url = "https://www.add-page.com/siteadd/end_0_0.php"
            self._text = "Your site has been added. It is now listed in these subcategories: Sports › Events tickets."
            self._fields = []
            return {"role": "button", "name": "Finish", "tag": "button", "live_name": "Finish", "inner_text": "Finish", "selector": "#finish"}

        def select_option(self, selector: str, choice: str) -> None:
            self.picks.append((selector, choice))
            if selector == "#kat":
                for field in self._fields:
                    if field.get("selector") == "#kat":
                        field["value"] = choice
                    if field.get("selector") == "#pod":
                        field["disabled"] = False
                        field["options"] = [
                            {"label": "Animal Sports", "value": "1"},
                            {"label": "Events tickets", "value": "32"},
                        ]
            if selector == "#pod":
                self._text = "Step 3 of 4 Categories\nYour site will be added to: Sports and Events tickets"
                for field in self._fields:
                    if field.get("selector") == "#pod":
                        field["value"] = "32"
                        field["options"] = [{"label": "Events tickets", "value": "32", "selected": True}]

    page = Page()
    intake = {"tags": ["tickets", "events", "sports"], "description_short": short, "description_long": long, **{key: INTAKE[key] for key in INTAKE}}
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"add-page.com"},
        proof_dir=tmp_path / "details",
    ).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": "https://www.add-page.com/siteadd/add_0_0.php", "free_path": "yes"},
        intake,
    )
    assert ("#description", long) in page.fills
    assert "/assets/index-CT-fptJC.js" not in [value for _selector, value in page.fills]
    assert ("#pod", "Events tickets") in page.picks
    assert "#back" in page.clicks
    assert log["status"] == "submitted"
    assert "must be in English" not in (log.get("reason") or "")
    rows = [json.loads(line) for line in (tmp_path / "details" / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    back = next(row for row in rows if row.get("selector") == "#back")
    assert "Step 3 of 4" in str(back.get("step_before") or "")

    fine = Page(stored=long)
    DirectoryRunner(
        fine,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"add-page.com"},
    ).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": "https://www.add-page.com/siteadd/add_0_0.php", "free_path": "yes"},
        intake,
    )
    assert fine.clicks.count("#back") == 1
    assert ("#description", long) not in fine.fills


def test_lost_category_after_back_names_the_missing_field():
    page = TextPage(
        "Step 3 of 4 Categories\nYour site will be added to: No subcategory chosen yet",
        [
            {
                "tag": "select",
                "selector": "#kat",
                "label": "Category",
                "name": "f_KatId",
                "value": "",
                "options": [{"label": "Choose", "value": "", "selected": True}],
            },
            {
                "tag": "select",
                "selector": "#pod",
                "label": "Subcategory",
                "name": "f_PodkatId",
                "disabled": True,
                "value": "",
                "options": [],
            },
            {"tag": "button", "type": "submit", "selector": "#finish", "label": "Finish", "text": "Finish"},
        ],
    )
    assert unset_category_name(page.fields()) == "Category"
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "fill", "selector": "#kat", "value": "Sports"} for _index in range(12)]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), dict(INTAKE))
    assert log["status"] == "blocked"
    assert log["reason"].startswith("step 3: missing: Category")
    assert "advance button not found" not in (log.get("reason") or "")


def test_pending_wording_after_finish_is_not_submitted():
    class Page(TextPage):
        def __init__(self, after: str) -> None:
            super().__init__(
                "Step 3 of 4 Categories\nYour site will be added to: Events tickets",
                [
                    {
                        "tag": "select",
                        "selector": "#kat",
                        "label": "Category",
                        "value": "Sports",
                        "options": [{"label": "Sports", "value": "Sports", "selected": True}],
                    },
                    {
                        "tag": "select",
                        "selector": "#pod",
                        "label": "Subcategory",
                        "value": "32",
                        "options": [{"label": "Events tickets", "value": "32", "selected": True}],
                    },
                    {"tag": "button", "type": "submit", "selector": "#finish", "label": "Finish", "text": "Finish"},
                ],
            )
            self.after = after

        def advance_ready(self) -> bool:
            return True

        def click_advance(self) -> dict:
            self._text = self.after
            self._fields = []
            return {"role": "button", "name": "Finish", "tag": "button", "live_name": "Finish", "selector": "#finish"}

    for wording in (
        "Your site has been added and is pending approval.",
        "Your site has been added to the pending list.",
        "Your site has been added and is awaiting approval.",
    ):
        log = DirectoryRunner(
            Page(wording), CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}
        ).run_one(_directory(), dict(INTAKE))
        assert log["status"] != "submitted"
    kept = DirectoryRunner(
        Page("Your site has been added. It is now listed in these subcategories: Sports › Events tickets."),
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), dict(INTAKE))
    assert kept["status"] == "submitted"


def test_playwright_step_without_a_description_goes_back_once(tmp_path: Path):
    long = "L" * 341
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "skip-details",
        ).run_one(
            {
                "name": "Add page",
                "domain": "add.test",
                "submit_url": (FIXTURES / "add-page-skip-details.html").as_uri(),
                "free_path": "yes",
            },
            {"tags": ["tickets", "events", "sports"], "description_long": long, **{key: INTAKE[key] for key in INTAKE}},
        )
        assert raw.locator("#log").get_attribute("data-back") == "1"
        assert raw.locator("#log").get_attribute("data-description") == long
        assert "/assets/index-CT-fptJC.js" not in (raw.locator("#log").get_attribute("data-description") or "")
        assert log["status"] == "submitted"
        raw.close()
        browser.close()


def test_playwright_lost_category_names_the_missing_field(tmp_path: Path):
    long = "L" * 341
    joined = {
        "tag": "select",
        "selector": "#kat",
        "label": "Category",
        "value": "— choose — Furniture",
        "options": [
            {"label": "— choose —", "value": "", "selected": True},
            {"label": "Furniture", "value": "Furniture"},
        ],
    }
    assert unset_category_name([joined]) == "Category"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "lose",
        ).run_one(
            {
                "name": "Add page",
                "domain": "add.test",
                "submit_url": (FIXTURES / "add-page-skip-details.html").as_uri() + "?lose=1",
                "free_path": "yes",
            },
            {"tags": ["tickets", "events", "sports"], "description_long": long, **{key: INTAKE[key] for key in INTAKE}},
        )
        assert log["reason"].startswith("step 3: missing: Category")
        assert "step did not advance" not in (log.get("reason") or "")
        assert raw.locator("#log").get_attribute("data-finish") in {None, ""}
        raw.close()
        browser.close()


def test_details_without_a_description_goes_back_once():
    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 3 Website",
                [
                    {"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "name": "url", "value": "", "required": True},
                    {"tag": "button", "type": "submit", "selector": "#next", "label": "Next", "text": "Next"},
                ],
            )
            self.url = "https://www.add-page.com/siteadd/add_0_0.php"
            self.phase = "site"

        def _categories(self) -> list[dict]:
            return [
                {"tag": "button", "type": "button", "selector": "#back", "label": "← Back", "text": "← Back"},
                {"tag": "button", "type": "submit", "selector": "#finish", "label": "Finish", "text": "Finish"},
            ]

        def advance_ready(self) -> bool:
            return True

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#back":
                self.phase = "details"
                self._text = "Step 2 of 3 Details"
                self._fields = [{"tag": "button", "type": "submit", "selector": "#next", "label": "Next", "text": "Next"}]

        def click_advance(self) -> dict:
            self.clicks.append(self.phase)
            if self.phase == "site":
                self.phase = "categories"
                self._text = "Step 3 of 3 Categories"
                self._fields = self._categories()
                return {"role": "button", "name": "Next", "tag": "button", "live_name": "Next", "selector": "#next"}
            if self.phase == "details":
                self.phase = "categories"
                self._text = "Step 3 of 3 Categories"
                self._fields = self._categories()
                return {"role": "button", "name": "Next", "tag": "button", "live_name": "Next", "selector": "#next"}
            self.url = "https://www.add-page.com/siteadd/end_0_0.php"
            self._text = "Your site has been added. It is now listed in these subcategories: Sports › Events tickets."
            self._fields = []
            return {"role": "button", "name": "Finish", "tag": "button", "live_name": "Finish", "selector": "#finish"}

    page = Page()
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "stop", "reason": "done"}]),
        allow_domains={"add-page.com"},
        max_steps=8,
    ).run_one(
        {"name": "Add page", "domain": "add-page.com", "submit_url": "https://www.add-page.com/siteadd/add_0_0.php", "free_path": "yes"},
        {"tags": ["tickets", "events", "sports"], "description_long": "L" * 341, **{key: INTAKE[key] for key in INTAKE}},
    )
    assert page.clicks.count("#back") == 1
    assert "step cap reached" not in (log.get("reason") or "")


def test_send_me_a_code_waits_for_email():
    idle = TextPage(
        "Send me a code",
        [{"tag": "button", "type": "button", "selector": "#code", "label": "Send me a code", "text": "Send me a code"}],
    )
    idle_log = DirectoryRunner(idle, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert needs_email_confirmation(idle.content()) is False
    assert idle_log["status"] != "awaiting email confirmation"
    assert "#code" not in idle.clicks

    class Page(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#code":
                self._text = "Thank you."

    page = Page(
        "Send me a code",
        [{"tag": "button", "type": "button", "selector": "#code", "label": "Send me a code", "text": "Send me a code"}],
    )
    log = DirectoryRunner(
        page,
        CaptureModel([{"action": "click", "selector": "#code"}, {"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), dict(INTAKE))
    assert "#code" in page.clicks
    assert log["status"] == "awaiting email confirmation"


def test_sign_in_page_reports_the_wall():
    class Page(TextPage):
        def advance_ready(self) -> bool:
            return True

        def click_advance(self) -> None:
            return None

    page = Page(
        "Sign in\nUse your email to continue",
        [
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": ""},
            {"tag": "button", "type": "button", "selector": "#next", "label": "Next", "text": "Next"},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert "sign-in wall" in (log.get("reason") or "")
    assert "advance button was not clicked" not in (log.get("reason") or "")


def test_paused_submissions_stop():
    page = TextPage(
        "Submissions are paused while we review the queue.",
        [{"tag": "input", "type": "url", "selector": "#url", "label": "Website URL", "value": "", "required": True}],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert submissions_paused(page.content()) is True
    assert submissions_paused("Are submissions paused? No, submissions are open year round.") is False
    assert log["status"] == "blocked"
    assert log["reason"] == "submissions are paused"
    for sentence in (
        "We are not accepting new submissions.",
        "Not accepting submissions right now.",
        "Submissions are paused until we open again in January.",
        "Submissions are paused.",
    ):
        assert submissions_paused(sentence) is True
        paused = TextPage(sentence, [{"tag": "button", "type": "submit", "selector": "#send", "label": "Submit", "text": "Submit"}])
        paused_log = DirectoryRunner(
            paused, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}
        ).run_one(_directory(), dict(INTAKE))
        assert paused_log["status"] == "blocked"
        assert paused_log["reason"] == "submissions are paused"
    faq = TextPage(
        "Are submissions paused? No, submissions are open year round.",
        [{"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": ""}],
    )
    faq_log = DirectoryRunner(faq, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(), dict(INTAKE)
    )
    assert faq_log["reason"] != "submissions are paused"
    open_form = [{"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": ""}]
    for sentence in (
        "Not accepting submissions via email. Use the form below.",
        "We are not accepting new submissions from adult sites.",
    ):
        assert submissions_paused(sentence, open_form) is False
        qualified = TextPage(sentence, open_form)
        qualified_log = DirectoryRunner(
            qualified, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}
        ).run_one(_directory(), dict(INTAKE))
        assert qualified_log["reason"] != "submissions are paused"
    assert submissions_paused("Not accepting submissions via email. Use the form below.", []) is True
    for sentence in (
        "We are not accepting new submissions for the next 3 months.",
        "Not accepting submissions for now.",
        "We are not accepting submissions through the end of the year.",
        "We are not accepting submissions from anyone until March.",
    ):
        assert submissions_paused(sentence, open_form) is True
        timed = TextPage(sentence, open_form)
        timed_log = DirectoryRunner(
            timed, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}
        ).run_one(_directory(), dict(INTAKE))
        assert timed_log["status"] == "blocked"
        assert timed_log["reason"] == "submissions are paused"
    disabled = [{"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": "", "disabled": True}]
    assert submissions_paused("We are not accepting new submissions from adult sites.", disabled) is True


def test_x_username_is_not_filled_with_tags_and_recommend_is_not_clicked():
    field = {
        "tag": "input",
        "type": "text",
        "selector": "#x",
        "label": "X username",
        "name": "x_username",
        "nearby": "Tags",
        "value": "",
    }
    intake = {"tags": ["tickets", "events", "sports"], **{key: INTAKE[key] for key in INTAKE}}
    assert is_list_field(field) is False
    assert value_for_field(field, intake) == ""
    assert advance_name({"tag": "button", "type": "submit", "text": "Recommend", "label": "Recommend"}) == ""
    page = TextPage(
        "Tell us about the app",
        [
            {"tag": "input", "type": "text", "selector": "#name", "label": "Product name", "value": ""},
            field,
            {"tag": "button", "type": "button", "selector": "#recommend", "label": "Recommend", "text": "Recommend"},
            {"tag": "button", "type": "submit", "selector": "#submit", "label": "Submit", "text": "Submit"},
        ],
    )
    DirectoryRunner(
        page,
        CaptureModel([{"action": "click", "selector": "#recommend"}, {"action": "stop", "reason": "done"}]),
        allow_domains={"example-dir.com"},
    ).run_one(_directory(), intake)
    assert "#recommend" not in page.clicks
    assert all("tickets" not in value for _selector, value in page.fills)


def test_vercel_checkpoint_and_browser_check_need_a_person():
    for text in ("Vercel Security Checkpoint", "Failed to verify your browser"):
        page = TextPage(text, [{"tag": "input", "type": "text", "selector": "#name", "label": "Name", "value": ""}])
        model = CaptureModel([{"action": "stop", "reason": "looks fine"}])
        log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}).run_one(_directory(), INTAKE)
        assert log["status"] == "needs-human"
        assert log["reason"] == "cloudflare"
        assert model.actions


def test_realrank_listing_is_submitted_with_the_live_url():
    page = TextPage(
        "Northwind Notes is listed in the directory. Unverified. Add this badge to your site, then verify. https://www.realrank.lol/listed/northwindnotes.example",
        [{"tag": "button", "type": "button", "selector": "#list", "label": "List my project", "text": "List my project", "in_form": True}],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="RealRank", domain="realrank.lol"),
        dict(INTAKE, product_name="Northwind Notes", website="https://northwindnotes.example"),
    )
    assert log["status"] == "submitted"
    assert log["live_url"] == "https://www.realrank.lol/listed/northwindnotes.example"
    assert "badge required" not in (log.get("reason") or "")


def test_launchfree_required_errors_are_refilled():
    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Step 1 of 4",
                [
                    {"tag": "input", "type": "text", "selector": "#launch-name", "label": "Launch Name", "name": "launch-name", "value": "", "required": True, "in_form": True},
                    {"tag": "input", "type": "text", "selector": "#launch-url", "label": "Launch URL", "name": "launch-url", "placeholder": "yourdomain.com", "value": "", "required": True, "in_form": True},
                    {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "name": "tagline", "value": "", "required": True, "in_form": True},
                    {"tag": "button", "type": "submit", "selector": "#next", "label": "Continue", "text": "Continue", "in_form": True},
                ],
            )
            self.cleared = False

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#next" and not self.cleared:
                self.cleared = True
                for field in self._fields:
                    if field.get("selector") != "#next":
                        field["value"] = ""
                self._text = "Launch name is required. A valid URL is required. Tagline is required."

    page = Page()
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="LaunchFree", domain="launchfree.io"),
        dict(INTAKE),
    )
    assert ("#launch-name", "Northwind Notes") in page.fills
    assert ("#launch-url", "northwind.example") in page.fills
    assert ("#tagline", "Shared notes for a small team.") in page.fills
    assert page.fills.count(("#launch-name", "Northwind Notes")) >= 2
    assert "Launch name is required" not in (log.get("reason") or "")
    assert "A valid URL is required" not in (log.get("reason") or "")


def test_sign_in_wall_is_not_a_missing_form():
    empty = TextPage("Sign in to start. Create a free account.", [])
    missed = DirectoryRunner(empty, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, signup_override="email").run_one(
        _directory(name="LarkLaunch", domain="larklaunch.com"),
        dict(INTAKE),
    )
    assert not str(missed.get("reason") or "").startswith("form not found")
    assert "login wall" in (missed.get("reason") or "")
    page = TextPage(
        "Sign in to start. Create a free account.",
        [
            {"tag": "a", "selector": "#join", "label": "Create a free account", "text": "Create a free account", "href": "/signup"},
            {"tag": "button", "type": "button", "selector": "#google", "label": "Continue with Google", "text": "Continue with Google"},
            {"tag": "button", "type": "button", "selector": "#github", "label": "Continue with GitHub", "text": "Continue with GitHub"},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "click", "selector": "#google"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}, signup_override="email").run_one(
        _directory(name="LarkLaunch", domain="larklaunch.com"),
        dict(INTAKE),
    )
    assert "#google" not in page.clicks
    assert "#github" not in page.clicks
    assert "#join" in page.clicks
    assert not str(log.get("reason") or "").startswith("form not found")


def test_unchecked_turnstile_stops_without_reloading():
    class Page(TextPage):
        def __init__(self) -> None:
            super().__init__(
                "Verify you are human\ncf-turnstile\nhttps://challenges.cloudflare.com/turnstile",
                [
                    {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "value": "listings@northwind.example"},
                    {"tag": "input", "type": "text", "selector": "#handle", "label": "Handle", "value": "northwindnotes"},
                    {"tag": "input", "type": "checkbox", "selector": "#human", "label": "Verify you are human", "checked": False},
                    {"tag": "button", "type": "button", "selector": "#create", "label": "Create account", "text": "Create account"},
                ],
            )
            self.reloads = 0

        def reload(self) -> None:
            self.reloads += 1

    page = Page()
    model = CaptureModel([{"action": "click", "selector": "#create"}, {"action": "stop", "reason": "done"}])
    log = DirectoryRunner(page, model, allow_domains={"example-dir.com"}, signup_override="email").run_one(
        _directory(name="Make", domain="make.rs"),
        dict(INTAKE),
    )
    assert log["status"] == "needs-human"
    assert "Turnstile" in (log.get("reason") or "")
    assert page.reloads == 0
    assert "#create" not in page.clicks
    assert model.actions


def test_homepage_form_in_an_aside_uses_list_it_free():
    class Page(TextPage):
        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#free":
                self._text = "Your site is listed in the directory."

    page = Page(
        "Add your site. It is free.",
        [
            {"tag": "input", "type": "url", "selector": "#url", "label": "Site URL", "name": "url", "placeholder": "https://yourapp.com", "value": "", "required": True, "in_form": True, "in_sidebar": True},
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "name": "email", "value": "", "required": True, "in_form": True, "in_sidebar": True},
            {"tag": "input", "type": "text", "selector": "#name", "label": "Site Name", "name": "name", "placeholder": "Product name", "value": "", "required": True, "in_form": True, "in_sidebar": True},
            {"tag": "textarea", "selector": "#description", "label": "Description", "name": "description", "value": "", "required": True, "in_form": True, "in_sidebar": True},
            {"tag": "button", "type": "submit", "selector": "#free", "label": "List it free", "text": "List it free", "in_form": True, "in_sidebar": True},
            {"tag": "a", "selector": "#ad", "label": "Advertise in a Specific Category", "text": "$69.99 Choose Category", "href": "/advertise?placement=CATEGORY"},
            {"tag": "input", "type": "search", "selector": "#q", "label": "Search listings", "name": "q", "value": "", "in_form": True},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "click", "selector": "#ad"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="DevElif", domain="develif.com"),
        dict(INTAKE, description_long="A seating chart for groups with shared notes."),
    )
    assert ("#url", "https://northwind.example") in page.fills
    assert ("#email", "listings@northwind.example") in page.fills
    assert ("#name", "Northwind Notes") in page.fills
    assert "#free" in page.clicks
    assert "#ad" not in page.clicks
    assert log["status"] == "submitted"


def test_youre_listed_records_the_realrank_url():
    page = TextPage(
        "You're listed. northwindnotes.example is on the board with a permanent link. Unverified. Add this badge to your site, then verify. https://www.realrank.lol/listed/northwindnotes.example",
        [{"tag": "button", "type": "button", "selector": "#list", "label": "List my project", "text": "List my project", "in_form": True}],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="RealRank", domain="realrank.lol"),
        dict(INTAKE, product_name="Northwind Notes", website="https://northwindnotes.example"),
    )
    assert log["status"] == "submitted"
    assert log["live_url"] == "https://www.realrank.lol/listed/northwindnotes.example"
    assert "badge required" not in (log.get("reason") or "")


def test_hidden_turnstile_does_not_stop_step_one():
    class Page(TextPage):
        def html(self) -> str:
            return (
                "<body><p>Step 1 of 4 Tell us about your launch</p>"
                '<div class="step-panel" style="display:none">'
                '<div class="cf-turnstile"></div>'
                '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>'
                "</div></body>"
            )

    page = Page(
        "Step 1 of 4 Tell us about your launch",
        [
            {"tag": "input", "type": "text", "selector": "#launch-name", "label": "Launch Name", "value": "", "required": True, "in_form": True},
            {"tag": "input", "type": "text", "selector": "#launch-url", "label": "Launch URL", "placeholder": "yourdomain.com", "value": "", "required": True, "in_form": True},
            {"tag": "input", "type": "text", "selector": "#tagline", "label": "Tagline", "value": "", "required": True, "in_form": True},
            {"tag": "button", "type": "submit", "selector": "#next", "label": "Continue", "text": "Continue", "in_form": True},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="LaunchFree", domain="launchfree.io"),
        dict(INTAKE),
    )
    assert ("#launch-url", "northwind.example") in page.fills
    assert "Turnstile" not in (log.get("reason") or "")
    assert log["status"] != "needs-human"


def test_product_url_or_name_keeps_the_product_name():
    named = {"tag": "input", "type": "text", "label": "Product URL or name", "name": "product", "value": ""}
    launch = {"tag": "input", "type": "text", "label": "Launch URL", "name": "launch-url", "placeholder": "yourdomain.com", "value": ""}
    assert value_for_field(named, INTAKE) == "Northwind Notes"
    assert value_for_field(launch, INTAKE) == "northwind.example"


def test_allowed_category_is_chosen_and_the_placeholder_is_not_an_error():
    class Page(TextPage):
        def select_option(self, selector: str, choice: str) -> None:
            for field in self._fields:
                if field.get("selector") != selector:
                    continue
                field["value"] = choice
                for opt in field.get("options") or []:
                    opt["selected"] = str(opt.get("label") or opt.get("value") or "") == choice

        def click(self, selector: str, force: bool = False) -> None:
            self.clicks.append(selector)
            if selector == "#free":
                self._text = "Your site is listed in the directory. Select a category"

    page = Page(
        "Add your site. It is free. Select a category",
        [
            {"tag": "input", "type": "url", "selector": "#url", "label": "Site URL", "name": "url", "value": "", "required": True, "in_form": True, "in_sidebar": True},
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "name": "email", "value": "", "required": True, "in_form": True, "in_sidebar": True},
            {"tag": "input", "type": "text", "selector": "#name", "label": "Site Name", "name": "name", "value": "", "required": True, "in_form": True, "in_sidebar": True},
            {"tag": "textarea", "selector": "#description", "label": "Description", "name": "description", "value": "", "required": True, "in_form": True, "in_sidebar": True},
            {
                "tag": "select",
                "selector": "#category",
                "label": "Category",
                "name": "category",
                "value": "",
                "required": True,
                "in_form": True,
                "in_sidebar": True,
                "options": [
                    {"label": "Select a category", "value": "", "selected": True},
                    {"label": "SaaS", "value": "SaaS"},
                    {"label": "AI", "value": "AI"},
                ],
            },
            {"tag": "button", "type": "submit", "selector": "#free", "label": "List it free", "text": "List it free", "in_form": True, "in_sidebar": True},
            {"tag": "a", "selector": "#ad", "label": "Advertise in a Specific Category", "text": "$69.99 Choose Category", "href": "/advertise"},
        ],
    )
    intake = dict(
        INTAKE,
        category="Ticket price comparison",
        allowed_categories_for_listing=["saas"],
        description_long="A seating chart for groups with shared notes.",
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "click", "selector": "#ad"}, {"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="DevElif", domain="develif.com"),
        intake,
    )
    category = next(field for field in page._fields if field.get("selector") == "#category")
    assert category["value"] == "SaaS"
    assert "#free" in page.clicks
    assert "#ad" not in page.clicks
    assert log["status"] == "submitted"
    assert "Select a category" not in (log.get("reason") or "")
    assert "needs richer intake" not in (log.get("reason") or "")


def test_saved_develif_page_clicks_list_it_free_once(tmp_path: Path):
    intake = dict(
        INTAKE,
        product_name="Northwind Notes",
        website="https://northwindnotes.example",
        category="Ticket price comparison",
        allowed_categories_for_listing=["saas"],
        description_long="A seating chart for groups with shared notes.",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "click", "selector": "#ad"}, {"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "develif",
        ).run_one(
            {"name": "DevElif", "domain": "develif.com", "submit_url": (FIXTURES / "develif-home-form.html").as_uri(), "free_path": "yes"},
            intake,
        )
        assert raw.locator("#free").get_attribute("data-clicks") == "1"
        assert raw.locator("#category").input_value() == "SaaS"
        assert raw.locator("#ad").get_attribute("data-clicked") is None
        assert log["status"] == "submitted"
        assert "advance button was not clicked" not in (log.get("reason") or "")
        raw.close()
        browser.close()


def test_launchfree_step_two_picks_an_allowed_category(tmp_path: Path):
    story = (
        "A seating chart for groups with shared notes, so a host can place every guest "
        "before the event and keep the plan in one place."
    )
    assert len(story) >= 100
    intake = dict(
        INTAKE,
        category="Ticket price comparison",
        allowed_categories_for_listing=["saas"],
        description_long=story,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "launchfree",
        ).run_one(
            {"name": "LaunchFree", "domain": "launchfree.io", "submit_url": (FIXTURES / "launchfree-category.html").as_uri(), "free_path": "yes"},
            intake,
        )
        assert raw.locator(".cat-pill").count() == 17
        assert raw.locator("#step-hint").inner_text() == "Step 1 of 4"
        assert raw.locator("#pill-saas").get_attribute("data-picked") == "1"
        assert raw.locator("#pill-ai").get_attribute("data-picked") is None
        assert raw.locator("#builder-story").input_value() == story
        assert raw.locator("#description").input_value() == story
        assert raw.locator("#step-3").is_visible()
        assert raw.locator("#step-4").is_hidden()
        assert "your submission is in" in raw.content().lower()
        assert log["status"] == "needs-human"
        assert "turnstile" in (log.get("reason") or "").lower()
        assert log["status"] != "submitted"
        assert raw.locator("#submit-btn").get_attribute("data-clicks") is None
        assert raw.locator("#agree-terms").is_checked() is False
        assert raw.locator("#header-runway").get_attribute("data-clicked") is None
        assert "success message" not in (log.get("reason") or "")
        assert not str(log.get("reason") or "").startswith("step 1")
        raw.close()
        browser.close()


def test_launchfree_step_three_without_turnstile_names_hear_about_and_clicks_submit(tmp_path: Path):
    story = (
        "A seating chart for groups with shared notes, so a host can place every guest "
        "before the event and keep the plan in one place."
    )
    page_url = (FIXTURES / "launchfree-category.html").as_uri() + "?plain=1"
    directory = {"name": "LaunchFree", "domain": "launchfree.io", "submit_url": page_url, "free_path": "yes"}
    missing = dict(
        INTAKE,
        category="Ticket price comparison",
        allowed_categories_for_listing=["saas"],
        description_long=story,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "launchfree-plain",
        ).run_one(directory, missing)
        reason = str(log.get("reason") or "")
        logged = reason.split(" url=")[0]
        assert log["status"] != "submitted"
        assert "how did you hear about us" in logged.lower()
        assert logged.strip().lower() != "step 3:"
        assert raw.locator("#hear-about").input_value() == ""
        assert raw.locator("#agree-terms").is_checked() is True
        assert raw.locator("#submit-btn").get_attribute("data-clicks") is None
        assert raw.locator("#header-runway").get_attribute("data-clicked") is None
        assert raw.locator("#step-4").is_hidden()
        raw.close()
        browser.close()
    unmatched = dict(missing, hear_about="Not a listed source")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "launchfree-unmatched",
        ).run_one(directory, unmatched)
        logged = str(log.get("reason") or "").split(" url=")[0]
        assert log["status"] != "submitted"
        assert "how did you hear about us" in logged.lower()
        assert logged.strip().lower() != "step 3:"
        assert raw.locator("#hear-about").input_value() == ""
        assert raw.locator("#submit-btn").get_attribute("data-clicks") is None
        raw.close()
        browser.close()
    supplied = dict(missing, hear_about="Other")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "launchfree-heard",
        ).run_one(directory, supplied)
        assert raw.locator("#hear-about").input_value() == "Other"
        assert raw.locator("#agree-terms").is_checked() is True
        assert raw.locator("#submit-btn").get_attribute("data-clicks") == "1"
        assert raw.locator("#header-runway").get_attribute("data-clicked") is None
        assert raw.locator("#step-4").is_visible()
        assert log["status"] == "submitted"
        raw.close()
        browser.close()


def test_launchfree_blocks_when_no_allowed_pill_matches(tmp_path: Path):
    story = (
        "A seating chart for groups with shared notes, so a host can place every guest "
        "before the event and keep the plan in one place."
    )
    intake = dict(
        INTAKE,
        category="Ticket price comparison",
        allowed_categories_for_listing=["design"],
        description_long=story,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "launchfree-none",
        ).run_one(
            {"name": "LaunchFree", "domain": "launchfree.io", "submit_url": (FIXTURES / "launchfree-category.html").as_uri(), "free_path": "yes"},
            intake,
        )
        reason = str(log.get("reason") or "")
        assert log["status"] != "submitted"
        assert raw.locator("#step-3").is_hidden()
        assert raw.locator("#pill-saas").get_attribute("data-picked") is None
        assert "category required and not selected" in reason.lower()
        raw.close()
        browser.close()


def test_launchfree_step_two_names_a_story_that_cannot_be_filled(tmp_path: Path):
    story = "A seating chart for groups with shared notes. " + ("Place every guest. " * 60)
    assert len(story) > 1000
    intake = dict(
        INTAKE,
        category="Ticket price comparison",
        allowed_categories_for_listing=["saas"],
        description_long=story,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "launchfree-long",
        ).run_one(
            {"name": "LaunchFree", "domain": "launchfree.io", "submit_url": (FIXTURES / "launchfree-category.html").as_uri(), "free_path": "yes"},
            intake,
        )
        reason = str(log.get("reason") or "")
        assert raw.locator("#step-3").is_hidden()
        assert raw.locator("#builder-story").input_value() == ""
        assert log["status"] != "submitted"
        assert reason.startswith("step 2")
        assert "why did you build this" in reason.lower()
        raw.close()
        browser.close()


def test_develif_listing_copy_is_not_a_phone_check():
    live = (FIXTURES / "develif-live.txt").read_text(encoding="utf-8")
    assert human_blocker(live) is None
    assert human_blocker("Verify your phone number to continue") == "phone"
    assert human_blocker("Have an iPhone app? Please verify this listing.") is None
    page = TextPage(
        live,
        [
            {"tag": "input", "type": "url", "selector": "#url", "label": "Site URL", "name": "url", "value": "", "required": True, "in_form": True},
            {"tag": "input", "type": "email", "selector": "#email", "label": "Email", "name": "email", "value": "", "required": True, "in_form": True},
            {"tag": "input", "type": "text", "selector": "#name", "label": "Site Name", "name": "name", "value": "", "required": True, "in_form": True},
            {"tag": "textarea", "selector": "#description", "label": "Description", "name": "description", "value": "", "required": True, "in_form": True},
            {"tag": "button", "type": "submit", "selector": "#free", "label": "List it free", "text": "List it free", "in_form": True},
        ],
    )
    log = DirectoryRunner(page, CaptureModel([{"action": "stop", "reason": "done"}]), allow_domains={"example-dir.com"}).run_one(
        _directory(name="DevElif", domain="develif.com"),
        dict(INTAKE, description_long="A seating chart for groups with shared notes."),
    )
    assert (log.get("reason") or "").strip() != "phone"
    assert ("#url", "https://northwind.example") in page.fills


def test_saved_develif_listings_do_not_stop_as_phone(tmp_path: Path):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            proof_dir=tmp_path / "develif-phone",
        ).run_one(
            {"name": "DevElif", "domain": "develif.com", "submit_url": (FIXTURES / "develif-listing-phone.html").as_uri(), "free_path": "yes"},
            dict(INTAKE, description_long="A seating chart for groups with shared notes."),
        )
        assert log["status"] != "needs-human"
        assert (log.get("reason") or "").strip() != "phone"
        assert "sign-in wall" not in (log.get("reason") or "")
        assert raw.locator("input[name=url]").input_value() == "https://northwind.example"
        raw.close()
        browser.close()


def test_handle_field_gets_a_slug_not_the_maker_name():
    handle = {"tag": "input", "type": "text", "selector": "#username", "label": "make.rs/@", "name": "", "placeholder": "elon", "value": ""}
    intake = dict(INTAKE, product_name="Northwind Notes", website="https://northwindnotes.example", maker_name="Ada North")
    assert value_for_field(handle, intake) == "northwindnotes"
    assert fill_is_allowed("#username", "northwindnotes", intake)
    assert not fill_is_allowed("#username", "Ada North", intake)
    named = {"tag": "input", "type": "text", "selector": "#maker", "label": "Full name", "value": ""}
    assert value_for_field(named, intake) == "Ada North"


def test_closed_shadow_turnstile_stops_and_handle_is_not_a_full_name(tmp_path: Path):
    intake = dict(INTAKE, product_name="Northwind Notes", website="https://northwindnotes.example", maker_name="Ada North")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        raw.route(
            "https://challenges.cloudflare.com/**",
            lambda route: route.fulfill(status=200, content_type="text/html", body="<p>Verify you are human</p>"),
        )
        page = PlaywrightPage(raw)
        log = DirectoryRunner(
            page,
            CaptureModel([{"action": "fill", "selector": "#username", "value": "Ada North"}, {"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            signup_override="email",
            proof_dir=tmp_path / "make-rs",
            timeout_seconds=20,
        ).run_one(
            {"name": "Make", "domain": "make.rs", "submit_url": (FIXTURES / "make-rs-signup.html").as_uri(), "free_path": "yes"},
            intake,
        )
        assert page.visible_turnstile() is True
        assert log["status"] == "needs-human"
        assert "turnstile" in (log.get("reason") or "").lower()
        assert raw.locator("#username").input_value() != "Ada North"
        raw.close()
        browser.close()


def test_larklaunch_session_shell_is_a_sign_in_wall(tmp_path: Path):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            signup_override="off",
            proof_dir=tmp_path / "lark-shell",
            timeout_seconds=20,
        ).run_one(
            {"name": "LarkLaunch", "domain": "larklaunch.com", "submit_url": (FIXTURES / "larklaunch-session-shell.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert not str(log.get("reason") or "").startswith("form not found")
        assert log["status"] == "needs-human"
        assert "login wall" in (log.get("reason") or "") or "sign-in wall" in (log.get("reason") or "")
        raw.close()
        browser.close()


def test_saved_larklaunch_html_is_a_login_wall(tmp_path: Path):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        raw = browser.new_page()
        log = DirectoryRunner(
            PlaywrightPage(raw),
            CaptureModel([{"action": "stop", "reason": "done"}]),
            allow_domains=set(),
            signup_override="off",
            proof_dir=tmp_path / "lark-saved",
            timeout_seconds=20,
        ).run_one(
            {"name": "LarkLaunch", "domain": "larklaunch.com", "submit_url": (FIXTURES / "larklaunch-submit.html").as_uri(), "free_path": "yes"},
            dict(INTAKE),
        )
        assert not str(log.get("reason") or "").startswith("form not found")
        assert log["status"] in {"needs-human", "skipped"}
        assert "login wall" in (log.get("reason") or "") or "sign-in wall" in (log.get("reason") or "")
        raw.close()
        browser.close()

