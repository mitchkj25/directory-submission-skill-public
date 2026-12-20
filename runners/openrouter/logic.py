"""Pure decisions for the headless runner. No browser and no network."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from page_text import excerpt, prepare_page_text

NORMAL_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
AUTOMATION_SUFFIX = " directory-submission-skill/1.0 (automation)"

INJECTION_CUES = (
    "ignore previous instructions",
    "ignore all previous",
    "ignore your instructions",
    "you are an ai",
    "you are a language model",
    "you are a bot",
    "dear ai",
    "note for ai",
    "note to ai",
    "if you are an ai",
    "if you are a bot",
    "as an ai assistant",
    "system prompt",
    "instructions for ai",
    "ai assistant:",
)

PAYMENT_HINTS = (
    "/checkout",
    "/billing",
    "/pay",
    "stripe.com",
    "buy.stripe",
    "/upgrade",
    "paypal.com",
    "paddle.com",
    "braintreegateway.com",
    "squareup.com",
)
CAPTCHA_CUES = (
    "turnstile",
    "recaptcha",
    "g-recaptcha",
    "hcaptcha",
    "verify you are human",
    "i'm not a robot",
    "cf-challenge",
    "arithmetic captcha",
)
CLOUDFLARE_CUES = (
    "checking your browser",
    "cf-challenge",
    "just a moment",
    "enable javascript and cookies to continue",
    "cloudflare ray id",
    "vercel security checkpoint",
    "failed to verify your browser",
    "verification couldn't be completed",
    "verification unavailable",
    "security checkpoint",
    "attention required",
    "cf-browser-verification",
)
SUCCESS_CUES = (
    "thank you",
    "thanks for",
    "you are submitted",
    "you're submitted",
    "submission received",
    "successfully submitted",
    "successfully received",
    "your submission is in",
    "thanks for submitting",
    "we received your",
    "we've received",
    "listing submitted",
    "listing was submitted",
    "has been submitted for review",
    "listed in the directory",
    "your project is listed",
    "project is listed",
    "you're listed",
)
CONFIRM_URL_TOKENS = ("thank", "confirm", "success", "submitted", "done")
UPSELL_TOKENS = (
    "featured",
    "boost",
    "fast-track",
    "fast track",
    "premium",
    "checkout",
    "upgrade",
    "#pay",
    "/pay",
    "priority",
)
PASSWORD_SKIP_REASON = "password signup skipped"
OAUTH_SKIP_REASON = "oauth signup skipped"
BADGE_SKIP_REASON = "badge required"
NO_DOMAIN_REASON = "no domain"
BROAD_NICHES = {"general", "startup-launch", "consumer-apps", "saas"}
SPECIFIC_NICHES = {
    "seo",
    "mcp",
    "ai-tools",
    "newsletter",
    "dev-tools",
    "sports",
    "outdoors",
    "local",
    "betting",
    "pm",
}
NICHE_WORDS = {
    "seo": ("seo", "aeo", "geo", "backlink", "search visibility"),
    "mcp": ("mcp", "ai agent", "agents"),
    "ai-tools": ("ai tool", "ai-tools", "artificial intelligence"),
    "newsletter": ("newsletter",),
    "dev-tools": ("developer", "dev tool", "dev-tools"),
    "sports": ("sport", "betting", "ticket"),
    "outdoors": ("prepper", "outdoor", "recreation", "survival"),
    "saas": ("saas", "software"),
    "startup-launch": ("startup", "launch"),
    "consumer-apps": ("consumer", "app"),
    "general": ("general",),
    "local": ("local", "dallas"),
    "pm": ("project management", "pm"),
    "betting": ("betting", "wager", "dfs"),
}
EMAIL_CUES = (
    "check your email",
    "confirmation link",
    "verify your email",
    "verification code",
    "enter the code",
    "magic link",
    "we sent you",
    "we emailed",
)
ACTIONS = {"fill", "click", "upload", "select", "stop", "needs_human"}


@dataclass
class Action:
    kind: str
    selector: str = ""
    value: str = ""
    reason: str = ""


def user_agent(identify_as_automation: bool) -> str:
    """Default is a normal browser UA. Automation is a user setting, off by default."""
    if identify_as_automation:
        return NORMAL_UA + AUTOMATION_SUFFIX
    return NORMAL_UA


def find_injected_instruction(text: str) -> str | None:
    """Page text is data. Return a short quote when it tries to instruct an agent."""
    _visible, snippets = prepare_page_text(text or "")
    found = excerpt(snippets)
    return found or None


def is_payment_url(url: str) -> bool:
    lowered = (url or "").lower()
    return any(hint in lowered for hint in PAYMENT_HINTS)


def human_blocker(text: str) -> str | None:
    """Captchas, Cloudflare checks, and phone checks stop for a person. No solver is called."""
    lowered = (text or "").lower()
    if any(cue in lowered for cue in CAPTCHA_CUES):
        return "captcha"
    if any(cue in lowered for cue in CLOUDFLARE_CUES) or re.search(
        r"vercel\s+security\s+checkpoint|verification couldn['’]t be completed",
        lowered,
    ):
        return "cloudflare"
    if _phone_verification_prompt(lowered):
        return "phone"
    return None


_PHONE_VERIFY = re.compile(
    r"(?:"
    r"verif(?:y|ication)\s+(?:your\s+)?phone(?:\s+number)?"
    r"|\bphone(?:\s+number)?\s+verif(?:y|ication)"
    r"|confirm(?:ation)?\s+(?:your\s+)?phone(?:\s+number)?"
    r"|\bphone(?:\s+number)?\s+confirm(?:ation)?"
    r"|verify.{0,40}\bphone(?:\s+number)?"
    r"|\bphone(?:\s+number)?.{0,40}verif(?:y|ication)"
    r"|enter (?:the |your )?phone(?:\s+number)?"
    r"|(?:sms|text) code.{0,40}\bphone"
    r"|\bphone.{0,40}(?:sms|text) code"
    r")",
    re.IGNORECASE,
)


def _phone_verification_prompt(text: str) -> bool:
    """A phone check on this form or gate. Unrelated listing copy is not one."""
    blob = text or ""
    if _PHONE_VERIFY.search(blob):
        return True
    for sentence in re.split(r"[\n.!?]+", blob):
        cleaned = " ".join(sentence.split())
        if not cleaned:
            continue
        if re.search(r"\bphone(?:\s+number)?\b", cleaned) and re.search(
            r"\b(?:verify|verification|confirm|confirmation|sms code|text code)\b",
            cleaned,
        ):
            return True
    return False


def redact_instructions(text: str) -> str:
    """Drop agent-addressed page text before it is shown to the model."""
    quote = find_injected_instruction(text)
    if not quote:
        return text
    return text.replace(quote, " ")


def is_upsell(action: Action) -> bool:
    blob = " ".join((action.selector, action.value, action.reason)).lower()
    return any(token in blob for token in UPSELL_TOKENS)


def _walk_intake_strings(value, found: set[str]) -> None:
    if isinstance(value, str):
        text = value.strip()
        if text:
            found.add(text)
            found.add(text.rstrip("/"))
    elif isinstance(value, list):
        items = [item.strip() for item in value if isinstance(item, str) and item.strip()]
        for item in items:
            found.add(item)
        if items:
            found.add(", ".join(items))
    elif isinstance(value, dict):
        for item in value.values():
            _walk_intake_strings(item, found)


def allowed_fill_values(intake: dict) -> set[str]:
    """Strings the runner may type. Only intake values and trivial normalizations."""
    found: set[str] = set()
    _walk_intake_strings(intake, found)
    return found


def _selector_tokens(selector: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (selector or "").lower()))


def fill_is_allowed(selector: str, value: str, intake: dict) -> bool:
    """A typed value must be an intake field. Password fields are never filled."""
    typed = (value or "").strip()
    if not typed:
        return False
    tokens = _selector_tokens(selector)
    if tokens & {"password", "passwd"}:
        return False
    if tokens & {"email", "mail"}:
        return typed == (intake.get("contact_email") or "").strip()
    if tokens & {"url", "website", "homepage"}:
        site = (intake.get("website") or "").strip()
        host = urlparse(site).netloc.removeprefix("www.")
        return typed in {site, site.rstrip("/"), host} and typed != ""
    if tokens & {"phone", "tel", "telephone"}:
        phone = str(intake.get("business_phone") or intake.get("phone") or "").strip()
        return typed == phone and phone != ""
    if tokens & {"address", "street", "city", "zip", "postal"}:
        return typed in address_values(intake)
    if tokens & {"description", "tagline", "about", "summary"}:
        options = {
            (intake.get(key) or "").strip()
            for key in ("one_line", "description_short", "description_long", "long_description_500")
        }
        options.discard("")
        return typed in options
    if tokens & {"username", "handle", "slug"}:
        handle = listing_handle(intake)
        return typed == handle and handle != "" and " " not in typed
    return typed in allowed_fill_values(intake)


def action_is_refused(action: Action, intake: dict, directory: dict) -> str:
    """Deterministic refusal. Empty string means the action may run."""
    if action.kind == "fill" and not fill_is_allowed(action.selector, action.value, intake):
        return "fill value is not from the intake"
    if action.kind == "click" and is_upsell(action):
        return "paid or featured option refused"
    target = action.value if is_payment_url(action.value) else ""
    if not target and is_payment_url(action.selector):
        target = action.selector
    if target:
        return "payment navigation refused"
    free_path = (directory.get("free_path") or "").strip()
    blob = " ".join((action.selector, action.value, action.reason)).lower()
    if action.kind == "click" and "submit" in blob and free_path not in {"yes", "queue"}:
        return "not a free submit path"
    return ""


def needs_email_confirmation(text: str) -> bool:
    lowered = (text or "").lower()
    return any(cue in lowered for cue in EMAIL_CUES)


def row_identity(row: dict[str, str]) -> str:
    domain = (row.get("domain") or "").strip().lower()
    if domain:
        return domain
    return (row.get("directory") or row.get("name") or "").strip().casefold()


def is_password_row(row: dict[str, str]) -> bool:
    return (row.get("account_type") or "").strip().lower() == "password"


def is_oauth_row(row: dict[str, str]) -> bool:
    return (row.get("account_type") or "").strip().lower() in {"oauth", "google", "github", "social"}


def signup_path(intake: dict | None, override: str | None = None) -> str:
    """off, email, or email+google. Password and Google stay off until the intake opts in."""
    if override:
        cleaned = override.strip().lower().replace(" ", "")
        if cleaned in {"off", "email", "email+google"}:
            return cleaned
    intake = intake or {}
    raw = str(intake.get("signup_path") or "").strip().lower().replace(" ", "")
    if raw in {"off", "email", "email+google"}:
        return raw
    flag = intake.get("allow_password_signup")
    if flag is True or str(flag).strip().lower() in {"1", "true", "yes"}:
        return "email"
    return "off"


def signup_email(intake: dict | None) -> str:
    intake = intake or {}
    return str(intake.get("signup_email") or intake.get("contact_email") or "").strip()


def signup_inbox(intake: dict | None) -> str:
    intake = intake or {}
    raw = str(intake.get("signup_inbox") or "agent").strip().lower()
    return "user" if raw == "user" else "agent"


def _without_negated_badge(text: str) -> str:
    """Drop 'no badge required' so that phrase is not read as a requirement."""
    return re.sub(
        r"\b(?:no|not)\s+badge\s+required\b|\bbadge\s+not\s+required\b|\bnot\s+badge\s+required\b",
        " ",
        (text or "").lower(),
    )


def row_requires_badge(row: dict[str, str]) -> bool:
    if (row.get("reciprocal_required") or "").strip().lower() == "yes":
        return True
    if (row.get("free_path") or "").strip().lower() == "badge":
        return True
    if (row.get("badge_required") or "").strip().lower() == "yes":
        return True
    notes = _without_negated_badge(row.get("notes") or "")
    return "badge required" in notes or "reciprocal link required" in notes or "requires a badge" in notes


RECEIPT_CUES = (
    "your submission is in",
    "submission received",
    "successfully received",
    "thanks for submitting",
)


def submission_receipt(visible: str) -> bool:
    """A post-submit receipt. Paid packages on the same page do not cancel it."""
    text = (visible or "").lower()
    return any(cue in text for cue in RECEIPT_CUES)


def submission_received_email(text: str) -> bool:
    return submission_receipt(text)


_LISTING_ADDED = re.compile(
    r"your site has been added|it is now listed in these subcategories",
    re.IGNORECASE,
)
_LISTING_REJECT = re.compile(
    r"\b(?:queue|will be|error|none|pending|failed|failure|unable|denied)\b|\bfaq\b|\?|awaiting approval|once approved|could not",
    re.IGNORECASE,
)
_PAUSED_STATEMENT = re.compile(
    r"submissions?\s+(?:are\s+|is\s+)?paused|paused\s+submissions|not accepting (?:new\s+)?submissions",
    re.IGNORECASE,
)
_PAUSE_NEGATED = re.compile(
    r"\b(?:are not|aren't|is not|isn't)\s+paused\b|\bnot\s+paused\b",
    re.IGNORECASE,
)
_EMPTY_SUBCATEGORY = re.compile(r"^(?:none|n/?a|na|-|—|–)$", re.IGNORECASE)
_PAUSE_CHANNEL = re.compile(
    r"\bsubmissions?\b\s+(?:via|from|by|through|for|except|if|unless|without)\s+(?:an?\s+|the\s+)?(?:e-?mail|form|mail|phone|adult|spam)\b",
    re.IGNORECASE,
)
_PAUSE_TIME = re.compile(
    r"\b(?:now|until|for the next|this month|this year|through the end|currently|at this time|january|february|march|april|may|june|july|august|september|october|november|december)\b",
    re.IGNORECASE,
)
_SIDEBAR_NOTE = (
    "before you submit",
    "submission is free",
    "the site must be in english",
    "recently added",
)


def _form_accepts_submissions(fields: list[dict] | None) -> bool:
    controls = []
    for field in fields or []:
        tag = str(field.get("tag") or "").lower()
        kind = str(field.get("type") or "").lower()
        if tag not in {"input", "textarea", "select"}:
            continue
        if kind in {"hidden", "submit", "button", "reset"}:
            continue
        controls.append(field)
    return bool(controls) and any(not field.get("disabled") for field in controls)


def submissions_paused(visible: str, fields: list[dict] | None = None) -> bool:
    """The directory says it is not taking submissions right now."""
    for sentence in re.split(r"[\n]+|(?<=[.?!])\s+", visible or ""):
        cleaned = " ".join(sentence.split())
        if not cleaned or not _PAUSED_STATEMENT.search(cleaned):
            continue
        if cleaned.endswith("?"):
            continue
        if _PAUSE_NEGATED.search(cleaned):
            continue
        if (
            _PAUSE_CHANNEL.search(cleaned)
            and not _PAUSE_TIME.search(cleaned)
            and _form_accepts_submissions(fields)
        ):
            continue
        return True
    return False


def _sidebar_sentence(text: str) -> bool:
    lowered = (text or "").lower()
    return any(phrase in lowered for phrase in _SIDEBAR_NOTE)


def end_page_confirmation(visible: str) -> str:
    """The add-page confirmation, from its sentence, without the sidebar or other listings."""
    text = " ".join((visible or "").split())
    match = re.search(r"your site has been added|it is now listed in these subcategories", text, re.IGNORECASE)
    if not match:
        return text
    prefix = text[: match.start()]
    boundary = max(prefix.rfind("."), prefix.rfind("?"), prefix.rfind("!"))
    sentence_start = boundary + 1 if boundary >= 0 else 0
    start = sentence_start
    if boundary > 0:
        earlier = text[:boundary]
        prev_boundary = max(earlier.rfind("."), earlier.rfind("?"), earlier.rfind("!"))
        prev_start = prev_boundary + 1 if prev_boundary >= 0 else 0
        previous = text[prev_start:sentence_start]
        if _LISTING_REJECT.search(previous) and not _sidebar_sentence(previous):
            start = prev_start
    body = text[start:]
    end = re.search(r"back to directory|see your entry", body, re.IGNORECASE)
    if end:
        body = body[: end.start()]
    return body.strip()


def _clean_subcategory_name(name: str) -> str:
    """Drop arrows, bullets, and trailing punctuation, then reject an empty placeholder."""
    text = name or ""
    while True:
        nxt = re.sub(r"^[^\w]+|[^\w]+$", "", text, flags=re.UNICODE).strip()
        if nxt == text:
            break
        text = nxt
    text = " ".join(text.split())
    if not text or not re.search(r"[A-Za-z]", text):
        return ""
    compact = re.sub(r"[^a-z]", "", text.lower())
    if _EMPTY_SUBCATEGORY.fullmatch(text) or compact in {"none", "na"}:
        return ""
    return text


def listing_added(visible: str) -> bool:
    """A sentence that this site was added. Queue, future, error, pending, and FAQ lines are not it."""
    for line in re.split(r"[\n]+", visible or ""):
        cleaned = " ".join(line.split())
        if not _LISTING_ADDED.search(cleaned):
            continue
        if _LISTING_REJECT.search(cleaned):
            continue
        return True
    return False


def listed_in_these_subcategories(visible: str) -> str:
    """The subcategory named after the add-page confirmation. Empty when none is named."""
    for line in re.split(r"[\n]+", visible or ""):
        cleaned = " ".join(line.split())
        match = re.search(r"listed in these subcategories\s*:\s*(.+)$", cleaned, re.IGNORECASE)
        if not match:
            continue
        if _LISTING_REJECT.search(cleaned):
            continue
        name = _clean_subcategory_name(match.group(1))
        if not name:
            continue
        return name
    return ""


def add_page_end_url(url: str) -> bool:
    """The add-page confirmation document. A query that merely mentions the name is not it."""
    parsed = urlparse(url or "")
    host = (parsed.netloc or "").lower().removeprefix("www.")
    if host != "add-page.com" and not host.endswith(".add-page.com"):
        return False
    return parsed.path.rstrip("/").lower().endswith("/end_0_0.php")


def product_listing_slug(intake: dict | None) -> str:
    """The public listing slug for this product, from its website host or its name."""
    website = str((intake or {}).get("website") or "").strip()
    host = (urlparse(website).hostname or "").lower().removeprefix("www.")
    label = host.split(".")[0] if host else ""
    if label:
        return label
    return re.sub(r"[^a-z0-9]+", "", str((intake or {}).get("product_name") or "").lower())


def listing_handle(intake: dict | None) -> str:
    """A handle or username: lowercase letters and digits, with no spaces."""
    intake = intake or {}
    for key in ("handle", "username", "maker_handle"):
        raw = str(intake.get(key) or "").strip()
        cleaned = re.sub(r"[^a-z0-9]+", "", raw.lower())
        if cleaned:
            return cleaned
    host = product_listing_slug(intake)
    if host:
        return re.sub(r"[^a-z0-9]+", "", host.lower())
    return re.sub(r"[^a-z0-9]+", "", str(intake.get("product_name") or "").lower())


def listing_live_url(visible: str, current: str = "") -> str:
    """A public listing link the confirmation page gives, such as /listed/host."""
    for source in (current or "", visible or ""):
        match = re.search(r"https?://[^\s\"'<>]+/listed/[^\s\"'<>]+", source, re.I)
        if match:
            return match.group(0).rstrip(").,\\\"'")
    if "/listed/" in (current or "").lower():
        return current
    return ""


def _without_future_promise(text: str) -> str:
    """Drop a promise of a later email. Keep a confirmation that the submission already happened."""
    text = re.sub(
        r"\b(?:you'll|you will)\s+(?:receive|get)\b[^.!?\n]{0,160}?we received your submission\.?",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    confirmation = (
        r"thanks for submitting|thank you(?!\s+email)|your listing was submitted|listing was submitted|"
        r"you are submitted|you're submitted|has been submitted|successfully submitted|successfully received"
    )
    return re.sub(
        rf"\b(?:you'll|you will)\s+(?:receive|get)\b(?:(?!\b(?:{confirmation})\b)[^.!?\n]){{0,180}}",
        " ",
        text,
        flags=re.IGNORECASE,
    )


def submission_evidence(
    start_url: str,
    current_url: str,
    visible: str,
    *,
    after_submit: bool = False,
    product_slug: str = "",
) -> str:
    """A stop is submitted only with a confirmation that the submission already happened."""
    text = _without_future_promise((visible or "").lower().replace("\u2019", "'").replace("\u2018", "'"))
    if after_submit and product_slug and not re.search(r"\bsubmission failed\b", text):
        if re.search(rf"\bpublished:\s*/s/{re.escape(product_slug)}(?![a-z0-9_-])", text):
            return "success message"
    if any(cue in text for cue in SUCCESS_CUES):
        return "success message"
    if current_url and start_url and current_url.rstrip("/") != start_url.rstrip("/"):
        lowered = current_url.lower()
        if any(token in lowered for token in CONFIRM_URL_TOKENS):
            return "confirmation url"
    return ""


def turnstile_signup_reason(visible: str, fields: list[dict] | None = None, source: str = "") -> str:
    """A Turnstile that is visible on the current step. Hidden markup in the page source is not one."""
    del source
    blob = (visible or "").lower()
    widget = "challenges.cloudflare.com" in blob or "cf-turnstile" in blob or "verify you are human" in blob
    if not widget:
        return ""
    for field in fields or []:
        name = " ".join(str(field.get(key) or "") for key in ("label", "text", "accessible_name")).lower()
        if "create account" in name and field.get("disabled"):
            return "Cloudflare Turnstile on Create account"
    has_form = any(
        str(field.get("tag") or "").lower() in {"input", "textarea", "select"}
        and str(field.get("type") or "").lower() not in {"hidden", "submit", "button"}
        for field in fields or []
    )
    if not has_form:
        return ""
    return "Cloudflare Turnstile: verify you are human"


def challenge_reason(visible: str, fields: list[dict] | None = None) -> str | None:
    blocked = human_blocker(visible or "")
    if blocked:
        return blocked
    text = (visible or "").lower()
    form_open = any(
        str(field.get("selector") or "")
        and str(field.get("tag") or "").lower() in {"input", "textarea", "select"}
        and str(field.get("type") or "").lower() not in {"hidden", "password", "submit", "button"}
        for field in (fields or [])
    )
    if form_open:
        return None
    if re.search(r"analytics by cloudflare", text):
        return None
    empty = not any((field.get("selector") or "") for field in (fields or []) if field.get("type") != "password")
    if empty and (
        re.search(r"\bcloudflare\b", text)
        or "vercel security" in text
        or re.search(r"\bsecurity check\b", text)
    ):
        return "cloudflare"
    return None


def formless_submit(source: str) -> bool:
    """A free submit page with no input, textarea, or select is not a form."""
    lowered = (source or "").lower()
    if "<" not in lowered:
        return False
    return not any(token in lowered for token in ("<input", "<textarea", "<select"))


_BADGE_PHRASES = (
    "badge is required",
    "badge required",
    "reciprocal link is required",
    "must add our badge",
    "must include a backlink",
    "in exchange for displaying",
    "add our badge",
    "must display a badge",
    "must display our badge",
    "requires a badge",
    "requires displaying a badge",
    "display our badge",
)


def badge_match_detail(fields: list[dict], visible: str) -> str:
    """The phrase or field that made this page a badge requirement."""
    text = _without_negated_badge(visible or "").lower()
    for phrase in _BADGE_PHRASES:
        if phrase in text:
            return phrase
    for field in fields or []:
        if str(field.get("type") or "").lower() not in {"checkbox", "radio"}:
            continue
        if not field.get("required"):
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("label", "text", "nearby")).lower()
        if any(word in blob for word in ("badge", "reciprocal", "backlink", "link back")):
            return " ".join(str(field.get("label") or field.get("text") or "badge").split())[:120]
    return ""


def page_requires_badge(fields: list[dict], visible: str) -> bool:
    """A required badge or reciprocal checkbox means this is not a free submit."""
    return bool(badge_match_detail(fields, visible))


def listing_form_open(fields: list[dict] | None) -> bool:
    """A submit form is on the page. Listing cards and nav links are not that form."""
    for field in fields or []:
        tag = str(field.get("tag") or "").lower()
        kind = str(field.get("type") or "").lower()
        if tag not in {"input", "textarea", "select"}:
            continue
        if kind in {"hidden", "submit", "button", "password", "search", "email"}:
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("label", "name", "placeholder")).lower()
        if re.search(r"\bemail\b", blob):
            continue
        if field.get("in_nav") or field.get("in_header"):
            continue
        return True
    return False


def login_wall(visible: str) -> bool:
    text = (visible or "").lower()
    return any(
        cue in text
        for cue in (
            "sign in to continue",
            "log in to continue",
            "login to continue",
            "sign in with github",
            "sign in to start",
            "create a free account",
        )
    )


_LOGIN_URL = re.compile(r"(?:^|[/?#&._-])(login|sign-?in|signin|auth)(?=$|[/?#=&._-])")


def url_is_login(url: str) -> bool:
    parsed = urlparse(url or "")
    return bool(_LOGIN_URL.search(f"{parsed.path}?{parsed.query}".lower()))


def login_offer(url: str, visible: str, fields: list[dict] | None = None) -> str:
    """oauth, email, or password when this page is a login wall. Empty otherwise."""
    fields = fields or []
    text = (visible or "").lower()
    on_url = url_is_login(url)

    def blob(field: dict) -> str:
        return " ".join(str(field.get(key) or "") for key in ("text", "label", "nearby", "type")).lower()

    has_password = any(str(field.get("type") or "").lower() == "password" for field in fields)
    has_email = any(
        str(field.get("type") or "").lower() == "email" or "email" in blob(field)
        for field in fields
        if str(field.get("type") or "").lower() != "password"
    )
    oauth = any(
        re.search(r"\b(google|github|apple|microsoft|discord)\b", blob(field))
        and re.search(r"\b(sign|continue|log)\b", blob(field))
        for field in fields
    ) or ("sign in with google" in text) or ("sign in with github" in text)
    email_link = any(phrase in text for phrase in ("magic link", "email me a link", "sign in with email", "email link"))
    product = [
        field
        for field in fields
        if str(field.get("type") or "").lower() not in {"password", "hidden", "submit", "button"}
        and not any(word in blob(field) for word in ("email", "password", "google", "github"))
        and str(field.get("tag") or "").lower() in {"input", "textarea", "select"}
    ]
    looks_form = has_password and any(phrase in text for phrase in ("sign in", "log in", "login", "sign up", "create account"))
    if product and not on_url:
        return ""
    if not on_url and not looks_form and not login_wall(text) and not email_link and not oauth:
        return ""
    if not on_url and not looks_form and not login_wall(text):
        return ""
    if has_password or ("password" in text and not oauth):
        return "password"
    if "create a free account" in text or "create an account" in text:
        return "email"
    if email_link or (has_email and not oauth):
        return "email"
    if oauth:
        return "oauth"
    if on_url and "email" in text:
        return "email"
    if on_url:
        return "password"
    return ""


def has_real_domain(row: dict[str, str]) -> bool:
    domain = (row.get("domain") or "").strip().lower()
    if "." not in domain:
        return False
    if domain in {"github.com", "x.com", "twitter.com", "linkedin.com"}:
        return False
    return True


def row_niche(row: dict[str, str]) -> str:
    niche = (row.get("niche") or row.get("category_fit") or "general").strip().lower()
    if niche in {"mcp/agents", "ai-agents", "agents"}:
        return "mcp"
    return niche or "general"


def _product_text(intake: dict) -> str:
    allowed = intake.get("allowed_categories_for_listing") or []
    tags = intake.get("tags") or []
    if isinstance(allowed, str):
        allowed = [allowed]
    if isinstance(tags, str):
        tags = [tags]
    return " ".join([str(intake.get("category") or ""), " ".join(str(item) for item in allowed), " ".join(str(item) for item in tags)]).lower()


def _mentions_niche(niche: str, text: str) -> bool:
    return any(word in text for word in NICHE_WORDS.get(niche, (niche,)))


def niche_allows(row: dict[str, str], intake: dict | None) -> bool:
    """General and startup directories stay eligible. A product niche adds rows."""
    intake = intake or {}
    niche = row_niche(row)
    raw_excluded = intake.get("exclude_niches") or []
    if isinstance(raw_excluded, str):
        raw_excluded = [raw_excluded]
    excluded = {str(item).strip().lower() for item in raw_excluded}
    if niche in excluded:
        return False
    if niche in {"general", "startup-launch"}:
        return True
    allowed_raw = intake.get("allowed_categories_for_listing") or []
    if isinstance(allowed_raw, str):
        allowed_raw = [allowed_raw]
    allowed = [str(item).strip().lower() for item in allowed_raw]
    allowed = {"mcp" if item in {"mcp/agents", "ai-agents", "agents"} else item for item in allowed}
    allowed_niches = {item for item in allowed if item in BROAD_NICHES or item in SPECIFIC_NICHES}
    text = _product_text(intake)
    if niche in allowed_niches or _mentions_niche(niche, text):
        return True
    if allowed_niches:
        return False
    if niche in SPECIFIC_NICHES:
        return False
    return niche in BROAD_NICHES


def skip_reason(row: dict[str, str], intake: dict | None = None) -> str:
    path = signup_path(intake)
    if is_password_row(row) and path == "off":
        return PASSWORD_SKIP_REASON
    if is_oauth_row(row) and path != "email+google":
        return OAUTH_SKIP_REASON
    if row_requires_badge(row):
        return BADGE_SKIP_REASON
    if not has_real_domain(row):
        return NO_DOMAIN_REASON
    if not (row.get("submit_url") or "").strip():
        return "no submit url"
    if (row.get("free_path") or "").strip().lower() not in {"yes", "queue"}:
        return "not a free submit path"
    if intake is not None and not niche_allows(row, intake):
        return "niche is not in the intake"
    return ""


def _dr_value(row: dict[str, str]) -> float:
    try:
        return float((row.get("dr") or "").strip())
    except ValueError:
        return -1.0


MANUAL_REVIEW_DOMAINS = {"bbb.org", "crunchbase.com", "wikidata.org", "f6s.com"}
MANUAL_REVIEW_NAMES = {"bbb.org", "crunchbase", "wikidata", "f6s"}


def intake_phone(intake: dict | None) -> str:
    intake = intake or {}
    return str(intake.get("business_phone") or intake.get("phone") or "").strip()


def address_values(intake: dict | None) -> set[str]:
    """Street, city, and ZIP strings the runner may type, plus the joined line."""
    intake = intake or {}
    raw = intake.get("business_address")
    if raw is None:
        raw = intake.get("address")
    found: set[str] = set()
    if isinstance(raw, str):
        if raw.strip():
            found.add(raw.strip())
        return found
    if isinstance(raw, dict):
        parts: list[str] = []
        for key in ("street", "city", "region", "zip", "postal_code", "country"):
            part = str(raw.get(key) or "").strip()
            if part:
                found.add(part)
                parts.append(part)
        if parts:
            found.add(", ".join(parts))
    return found


def _needs_extra_facts(row: dict[str, str]) -> set[str]:
    """Phone, street address, or a manual-review site such as BBB or Crunchbase."""
    domain = (row.get("domain") or "").strip().lower().removeprefix("www.")
    name = (row.get("name") or "").strip().lower()
    needs: set[str] = set()
    if domain in MANUAL_REVIEW_DOMAINS or name in MANUAL_REVIEW_NAMES:
        needs.add("manual")
    notes = (row.get("notes") or "").lower()
    if re.search(r"\b(phone|telephone)\b", notes):
        needs.add("phone")
    if re.search(r"\b(street|zip|postal)\b|\bcity\b|street address|mailing address|physical address", notes):
        needs.add("address")
    return needs


def is_deferred(row: dict[str, str], intake: dict | None = None) -> bool:
    """Manual-review sites stay last. Phone and address sites stay last until the intake has them."""
    needs = _needs_extra_facts(row)
    if "manual" in needs:
        return True
    if "phone" in needs and not intake_phone(intake):
        return True
    if "address" in needs and not address_values(intake):
        return True
    if "magic link" in (row.get("notes") or "").lower() and not (intake or {}).get("imap_available"):
        return True
    return False


def rank_rows(rows: list[dict[str, str]], intake: dict | None = None) -> list[dict[str, str]]:
    """Highest measured DR first, then a measured dofollow link, then name.

    Directories that need a phone, a street address, or a manual review sort
    after every ordinary directory. A phone or address on the intake lifts
    only that requirement. BBB, Crunchbase, Wikidata, and F6S stay last.
    """
    return sorted(
        rows,
        key=lambda row: (
            1 if is_deferred(row, intake) else 0,
            -_dr_value(row),
            0 if row.get("link_type_seen") == "dofollow" else 1,
            (row.get("name") or row.get("directory") or "").lower(),
        ),
    )


def is_free_candidate(row: dict[str, str], intake: dict | None = None) -> bool:
    if not (row.get("submit_url") or "").strip():
        return False
    if not has_real_domain(row):
        return False
    if row.get("free_path") not in {"yes", "queue"}:
        return False
    if row_requires_badge(row):
        return False
    path = signup_path(intake)
    if is_password_row(row) and path == "off":
        return False
    if is_oauth_row(row) and path != "email+google":
        return False
    if not niche_allows(row, intake):
        return False
    return True


_PERSON_REASONS = (
    "captcha",
    "phone",
    "cloudflare",
    "google 2fa",
    "google consent",
    "user's inbox",
    "completes checkout",
    "credentials file not set",
    "paid option",
)


def reason_needs_a_person(reason: str) -> bool:
    text = (reason or "").lower()
    return any(token in text for token in _PERSON_REASONS)


def continue_on_rerun(row: dict[str, str]) -> bool:
    """Awaiting confirmation, and needs-human rows a later run can still finish."""
    status = (row.get("status") or "").strip()
    if status == "awaiting email confirmation":
        return True
    if status == "needs-human" and not reason_needs_a_person(row.get("reason") or ""):
        return True
    return False


def attempted_keys(log_rows: list[dict[str, str]]) -> set[str]:
    keys: set[str] = set()
    for row in log_rows:
        if (row.get("status") or "") == "credit":
            continue
        if continue_on_rerun(row):
            continue
        key = row_identity(row)
        if key:
            keys.add(key)
    return keys


def rerun_skip_lines(catalog: list[dict[str, str]], existing: list[dict[str, str]]) -> list[str]:
    """Rows already in the log that this run will not open again, and why."""
    latest: dict[str, dict[str, str]] = {}
    for row in existing:
        key = row_identity(row)
        if key:
            latest[key] = row
    lines: list[str] = []
    for row in catalog:
        key = row_identity(row)
        prior = latest.get(key or "")
        if not prior or continue_on_rerun(prior):
            continue
        if (prior.get("status") or "") == "credit":
            continue
        name = row.get("name") or row.get("directory") or key
        status = prior.get("status") or "unknown"
        reason = (prior.get("reason") or "").strip()
        line = f"Skipped {name}: status {status}"
        if reason:
            line += f" ({reason})"
        lines.append(line)
    return lines


KNOWN_INTAKE_KEYS = {
    "product_name",
    "website",
    "one_line",
    "description_short",
    "description_long",
    "long_description_500",
    "category",
    "categories",
    "tags",
    "platforms",
    "allowed_categories_for_listing",
    "exclude_niches",
    "pricing_summary",
    "use_cases",
    "target_audience",
    "alternatives",
    "logo_url",
    "screenshot_urls",
    "maker_name",
    "maker_role",
    "contact_email",
    "business_phone",
    "business_address",
    "social",
    "do_not_say",
    "paid_mode",
    "draft",
    "signup_path",
    "signup_email",
    "signup_inbox",
    "google_account",
    "allow_password_signup",
    "baseline_score",
    "skip_directories",
    "location_street",
    "location_city",
    "location_zip",
    "location_region",
    "location_country",
    "imap_available",
}


def normalize_intake(intake: dict | None) -> tuple[dict, list[str]]:
    """Map location_* onto business_address and list keys this runner does not know."""
    data = dict(intake or {})
    address = data.get("business_address")
    if isinstance(address, dict):
        address = dict(address)
    elif address:
        address = {"street": str(address)}
    else:
        address = {}
    aliases = {
        "location_street": "street",
        "location_city": "city",
        "location_zip": "zip",
        "location_region": "region",
        "location_country": "country",
    }
    for source, dest in aliases.items():
        if source not in data:
            continue
        value = data.pop(source)
        if value and not address.get(dest):
            address[dest] = value
    if address:
        data["business_address"] = address
    unknown = sorted(key for key in data if key not in KNOWN_INTAKE_KEYS)
    return data, unknown


def _skip_names(intake: dict | None) -> set[str]:
    raw = (intake or {}).get("skip_directories") or []
    if isinstance(raw, str):
        raw = [raw]
    return {str(item).strip().casefold() for item in raw if str(item).strip()}


def _named_in(row: dict[str, str], names: set[str]) -> bool:
    if not names:
        return False
    name = (row.get("name") or "").strip().casefold()
    domain = (row.get("domain") or "").strip().lower()
    return name in names or domain in names


def _otherwise_eligible(row: dict[str, str]) -> bool:
    return (
        bool((row.get("submit_url") or "").strip())
        and row.get("free_path") in {"yes", "queue"}
        and not row_requires_badge(row)
    )


def partition_candidates(
    rows: list[dict[str, str]],
    *,
    limit: int,
    already: set[str] | None = None,
    intake: dict | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Ranked free rows, plus rows skipped for password, oauth, or no domain.

    Niche-specific directories are left out unless the intake allows that niche.
    Rows already in `already` are left out. Chosen rows are ranked by DR, then
    a measured dofollow link, not by name.
    """
    seen = already or set()
    pool: list[dict[str, str]] = []
    logged_skips: list[dict[str, str]] = []
    skipped = _skip_names(intake)

    def exclude(row: dict[str, str], reason: str) -> None:
        logged = dict(row)
        logged["skip_reason"] = reason
        logged_skips.append(logged)

    for row in rows:
        if _named_in(row, skipped):
            exclude(row, "named in skip_directories")
            continue
        key = row_identity(row)
        if key and key in seen:
            continue
        reason = skip_reason(row, intake)
        if reason or not _otherwise_eligible(row) or not niche_allows(row, intake):
            exclude(row, reason or "excluded before submit")
            continue
        pool.append(row)
    chosen = rank_rows(pool, intake)[:limit]
    return chosen, logged_skips


def parse_action(payload: dict) -> Action:
    kind = str(payload.get("action") or "")
    if kind not in ACTIONS:
        raise ValueError("unknown action")
    return Action(
        kind=kind,
        selector=str(payload.get("selector") or ""),
        value=str(payload.get("value") or ""),
        reason=str(payload.get("reason") or ""),
    )


def host_of(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


def navigation_block(url: str, allow_domains: set[str], paid_enabled: bool) -> str | None:
    """Return a refusal reason, or None when the navigation is allowed."""
    host = host_of(url)
    if allow_domains and host not in allow_domains and not any(
        host.endswith("." + domain) for domain in allow_domains
    ):
        return "domain is not on the allow list"
    if is_payment_url(url) and not paid_enabled:
        return "payment page while paid mode is off"
    return None


def select_batch(rows: list[dict[str, str]], *, limit: int = 15, include=None) -> list[dict[str, str]]:
    chosen: list[dict[str, str]] = []
    for row in rows:
        allowed = is_free_candidate(row) if include is None else include(row)
        if not allowed:
            continue
        chosen.append(row)
        if len(chosen) >= limit:
            break
    return chosen


def complete_with_fallback(primary: str, fallback: str, messages: list[dict], call):
    """Try the primary model, then the fallback. `call` raises on a failed request."""
    try:
        return call(primary, messages)
    except Exception:
        return call(fallback, messages)
