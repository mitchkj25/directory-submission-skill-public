"""Decisions that keep a live run from looping, inventing a success, or typing a password."""

from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from logic import listing_handle

FORBIDDEN_OAUTH = ("github", "microsoft", "discord", "apple", "facebook")
BASIC_GOOGLE_SCOPES = {"email", "profile", "openid"}
BROAD_SCOPE_WORDS = ("drive", "calendar", "gmail", "contacts", "spreadsheet", "youtube", "photos")


_SOCIAL_WORDS = ("twitter", "linkedin", "github", "youtube", "instagram", "facebook", "discord", "social")
_WEBSITE_NAMES = {"website", "url", "homepage", "site", "siteurl", "websiteurl"}


def _field_text(field: dict) -> str:
    raw = " ".join(str(field.get(key) or "") for key in ("name", "label", "placeholder"))
    raw = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw)
    raw = re.sub(r"[*＊∗✱]", " ", raw)
    raw = re.sub(r"\((?:required|optional)\)", " ", raw, flags=re.IGNORECASE)
    return raw


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def is_social_field(field: dict) -> bool:
    text = _field_text(field).lower()
    if re.search(r"\b(twitter|linkedin|github|youtube|instagram|facebook|discord|social)\b", text):
        return True
    tokens = set(re.findall(r"[a-z0-9]+", text))
    return "x" in tokens and "website" not in tokens and "url" not in tokens


def is_archive_search(field: dict) -> bool:
    """The archive search above a directory form. A field inside the submit form is a listing field."""
    if field.get("in_form"):
        return False
    blob = " ".join(str(field.get(key) or "") for key in ("label", "placeholder", "accessible_name", "name", "aria_label")).lower()
    if re.search(r"\bsearch apps\b", blob):
        return True
    kind = str(field.get("type") or "").lower()
    if kind == "search" and (field.get("in_nav") or field.get("in_header")):
        return True
    return False


def is_image_url_field(field: dict) -> bool:
    """An optional or required image URL. Matched on the label or name, not the placeholder or the value."""
    if str(field.get("type") or "").lower() == "file" or field.get("chooser"):
        return False
    identity = " ".join(str(field.get(key) or "") for key in ("label", "name")).lower()
    if not re.search(r"\b(?:image|logo|icon|screenshot|photo|picture)\b", identity):
        return False
    kind = str(field.get("type") or "").lower()
    if kind == "url":
        return True
    return bool(re.search(r"\b(?:url|link)\b", identity))


def is_handle_field(field: dict) -> bool:
    """A public handle or username, including a make.rs/@ field. A person's full name is not one."""
    blob = " ".join(
        str(field.get(key) or "")
        for key in ("name", "label", "placeholder", "selector", "id", "accessible_name")
    ).lower()
    if re.search(r"\b(full name|your name|first name|last name|maker name)\b", blob):
        return False
    if re.search(r"/@", blob):
        return True
    return bool(re.search(r"\b(handle|username|user name)\b", blob))


def is_website_field(field: dict) -> bool:
    if is_social_field(field) or is_image_url_field(field) or is_archive_search(field):
        return False
    text = _field_text(field).lower()
    if "screenshot" in text:
        return False
    if str(field.get("type") or "").lower() == "url" and not re.search(r"\bname\b", text):
        return True
    if "slug" not in text and re.search(r"\b(website|homepage)\b", text):
        return True
    if "slug" not in text and re.search(r"\burl\b", text) and not re.search(r"\bname\b", text):
        return True
    for key in ("name", "label", "placeholder"):
        if _compact(_field_text({key: field.get(key) or ""})) in _WEBSITE_NAMES:
            return True
    return False


def social_value(field: dict, intake: dict) -> str:
    social = intake.get("social") or {}
    if not isinstance(social, dict):
        return ""
    text = _field_text(field).lower()
    if re.search(r"\btwitter\b", text) or re.search(r"\bx\b", text):
        return str(social.get("x") or social.get("twitter") or "").strip()
    for key in _SOCIAL_WORDS:
        if key == "social":
            continue
        if re.search(rf"\b{key}\b", text):
            return str(social.get(key) or "").strip()
    return ""


def is_deal_field(field: dict) -> bool:
    """A discount or offer. Nothing is invented for it."""
    blob = _field_text(field).lower()
    return bool(re.search(r"\b(deal|discount|coupon|promo code|promo|offer)\b", blob))


def value_for_field(field: dict, intake: dict) -> str:
    """An intake value for a field. Site-prefilled name, tagline, and description are replaced."""
    if str(field.get("type") or "").lower() == "password" or is_deal_field(field):
        return ""
    existing = _stored_text(field.get("value"))
    if is_social_field(field):
        candidate = "" if existing else social_value(field, intake)
    else:
        candidate = _intake_text(field, intake)
    if not candidate:
        return ""
    if existing and is_description_field(field) and description_is_junk(existing):
        return candidate
    if existing:
        if len(candidate) <= len(existing):
            return ""
        need = required_min_length(field)
        if need and len(existing) >= need:
            return ""
        if listing_field_name(field):
            return candidate
        return ""
    return candidate


def _intake_text(field: dict, intake: dict) -> str:
    blob = _field_text(field).lower()
    email = str(intake.get("signup_email") or intake.get("contact_email") or "").strip()
    kind = str(field.get("type") or "").lower()
    tag = str(field.get("tag") or "").lower()
    text_like = tag == "textarea" or kind in {"email", "text", "search", "tel", "url", "number", ""} and tag in {"input", "textarea", ""}
    if is_archive_search(field):
        return ""
    if is_submission_email(field) and kind not in {"checkbox", "radio"} and text_like:
        return email
    if is_image_url_field(field):
        if field.get("required") or "*" in str(field.get("label") or ""):
            return str(intake.get("logo_url") or "").strip()
        return ""
    if is_website_field(field):
        site = str(intake.get("website") or "").strip()
        placeholder = str(field.get("placeholder") or "").lower()
        if site and re.search(r"\b(?:yourdomain\.com|domain\.com|example\.com)\b", placeholder):
            host = urlparse(site).netloc or site
            return host.removeprefix("www.")
        return site
    maker = str(intake.get("maker_name") or "").strip()
    note = str(intake.get("maker_note") or intake.get("founder_note") or "").strip()
    if re.search(r"\b(maker note|founder note|maker story)\b", blob):
        return note or maker
    if is_handle_field(field):
        return listing_handle(intake)
    if maker and re.search(r"\b(full name|your name|first name|last name)\b", blob):
        return maker
    faq = intake.get("faq") or intake.get("faqs") or ""
    if re.search(r"\bfaq\b", blob):
        if isinstance(faq, list):
            return " ".join(str(item).strip() for item in faq if str(item).strip())
        return str(faq).strip()
    if is_origin_story_field(field):
        return approved_description(field, intake)
    if is_tagline_field(field) or is_description_field(field) or any(token in blob for token in ("description", "tagline", "about", "summary")):
        return description_for_field(field, intake)
    product = str(intake.get("product_name") or "").strip()
    if "product" in blob or re.search(r"\b(name|title)\b", blob):
        if "user" not in blob and "file" not in blob and "company" not in blob:
            return product
    phone = str(intake.get("business_phone") or "").strip()
    if phone and re.search(r"\bphone\b", blob):
        return phone
    if re.search(r"\bcountry\b", blob):
        return _address_part(intake, "country")
    if re.search(r"\bcity\b", blob):
        return _address_part(intake, "city")
    return ""


_MIN_LENGTH = re.compile(r"(\d{2,5})\s*\+?\s*(?:characters|character|chars|char)\b", re.IGNORECASE)
_AT_LEAST = re.compile(r"(?:at least|minimum|min\.?)\s+(\d{2,5})\b", re.IGNORECASE)
_MAX_PHRASE = re.compile(
    r"\b(?:max(?:imum)?|up to)\.?\s+(\d+)\s*(?:characters|character|chars|char)?\b",
    re.IGNORECASE,
)


def _field_blob(field: dict) -> str:
    raw = " ".join(str(field.get(key) or "") for key in ("label", "placeholder", "nearby", "text", "name"))
    raw = re.sub(r"[*＊∗✱]", " ", raw)
    raw = re.sub(r"\((?:required|optional)\)", " ", raw, flags=re.IGNORECASE)
    return raw.lower()


_FRACTION_MIN = re.compile(r"\d+\s*/\s*(\d+)\s*min\b", re.IGNORECASE)
_BARE_MIN = re.compile(r"\b(\d{2,5})\s*min\b", re.IGNORECASE)
_FRACTION_MAX = re.compile(r"\d+\s*/\s*(\d+)(?!\s*min)\b", re.IGNORECASE)
_MAX_LENGTH = _MAX_PHRASE


def required_min_length(field: dict) -> int:
    blob = _MAX_PHRASE.sub(" ", _field_blob(field))
    nums = [int(item) for item in _MIN_LENGTH.findall(blob)]
    nums.extend(int(item) for item in _AT_LEAST.findall(blob))
    nums.extend(int(item) for item in _FRACTION_MIN.findall(blob))
    nums.extend(int(item) for item in _BARE_MIN.findall(blob))
    raw = str(field.get("minlength") or "").strip()
    if raw.isdigit():
        nums.append(int(raw))
    return max(nums) if nums else 0


def field_max_length(field: dict) -> int:
    """0 when the field does not show a maximum."""
    blob = _field_blob(field)
    caps = [int(item) for item in _MAX_LENGTH.findall(blob)]
    caps.extend(int(item) for item in _FRACTION_MAX.findall(blob) if int(item) >= 20)
    raw = str(field.get("maxlength") or "").strip()
    if raw.isdigit():
        caps.append(int(raw))
    return min(caps) if caps else 0


def is_tagline_field(field: dict) -> bool:
    """Tagline, slogan, headline, one-liner, and short description all take one_line."""
    blob = _field_blob(field)
    if re.search(r"\b(taglines?|slogans?|headlines?|one-liners?|one liners?)\b", blob):
        return True
    return bool(re.search(r"\bshort description\b", blob))


def description_is_junk(value: str) -> bool:
    """Page text that is a script path or asset, not a product description."""
    text = " ".join((value or "").split())
    if not text:
        return False
    if re.search(r"\.(?:js|mjs|css|map)\b", text, re.IGNORECASE):
        return True
    if re.search(r"/assets/|node_modules|<script", text, re.IGNORECASE):
        return True
    return False


def is_origin_story_field(field: dict) -> bool:
    """Why did you build this, including a builder-story box. It is not a separate intake fact."""
    blob = _field_blob(field)
    return "builder-story" in blob or "builder_story" in blob or "why did you build" in blob


def approved_description(field: dict, intake: dict) -> str:
    """The approved intake description in full. Empty when using it would cut that copy."""
    cap = field_max_length(field)
    for key in ("description_long", "description_short", "one_line"):
        text = str(intake.get(key) or "").strip()
        if not text:
            continue
        if cap and len(text) > cap:
            return ""
        return text
    return ""


def is_description_field(field: dict) -> bool:
    """About and description boxes. A tagline keeps one_line."""
    if is_tagline_field(field):
        return False
    blob = _field_blob(field)
    return "description" in blob or "summary" in blob or bool(re.search(r"\babout\b", blob))


def description_for_field(field: dict, intake: dict) -> str:
    """Taglines use one_line, trimmed to the field maximum. A description with a minimum uses the longest intake text that meets it."""
    if is_tagline_field(field):
        text = str(intake.get("one_line") or "").strip()
        cap = field_max_length(field)
        if cap and len(text) > cap:
            text = text[:cap].rstrip()
        return text
    need = required_min_length(field)
    cap = field_max_length(field)
    if is_description_field(field):
        keys = ("description_long", "description_short", "long_description_500")
    else:
        keys = ("one_line", "description_short", "description_long", "long_description_500")
    candidates = [str(intake.get(key) or "").strip() for key in keys]
    candidates = [item for item in candidates if item]
    one_line = str(intake.get("one_line") or "").strip()
    if not candidates:
        if is_description_field(field) and not need and one_line and (not cap or len(one_line) <= cap):
            return one_line
        return ""

    def fits(item: str) -> bool:
        if need and len(item) < need:
            return False
        if cap and len(item) > cap:
            return False
        return True

    short = str(intake.get("description_short") or "").strip()
    longer_fits = any(fits(item) and len(item) > len(short) for item in candidates)
    if (
        is_description_field(field)
        and cap
        and cap <= 350
        and short
        and len(short) <= cap
        and not longer_fits
        and (not need or len(short) >= need or need > cap)
    ):
        return short
    fitting = [item for item in candidates if fits(item)]
    if not fitting:
        if is_description_field(field) and not need and one_line and (not cap or len(one_line) <= cap):
            return one_line
        return ""
    if need or is_description_field(field):
        return max(fitting, key=len)
    return fitting[0]


def description_fill_value(field: dict, intake: dict, proposed: str) -> str:
    """Replace a model one_line, or any value under the minimum, on a description field."""
    if not is_description_field(field):
        return proposed
    chosen = description_for_field(field, intake)
    proposed = str(proposed or "").strip()
    one_line = str(intake.get("one_line") or "").strip()
    need = required_min_length(field)
    if not chosen:
        return "" if proposed == one_line else proposed
    if proposed == one_line or (need and (not proposed or len(proposed) < need)):
        return chosen
    if need:
        return chosen
    return proposed or chosen


def below_length_minimum(field: dict) -> bool:
    """The live counter or the stored text is still shorter than the field minimum."""
    need = required_min_length(field)
    blob = _field_blob(field)
    match = re.search(r"(\d+)\s*/\s*(\d+)", blob)
    if match and (need or re.search(r"\bmin\b", blob)):
        current = int(match.group(1))
        target = need or int(match.group(2))
        if current < target:
            return True
    value = _stored_text(field.get("value"))
    return bool(need) and len(value) < need


def scaled_step_cap(base: int, missing: int, wizard_total: int) -> int:
    """25 plus room for missing fields and wizard steps, never above 80. A smaller explicit cap stays."""
    base = max(1, int(base or 25))
    if base < 25:
        return base
    extra = max(0, int(wizard_total or 1) - 1)
    return min(80, base + 5 * max(0, int(missing)) + 10 * extra)


def _choice_labels(field: dict) -> list[str]:
    labels = []
    for opt in field.get("options") or []:
        if isinstance(opt, dict):
            labels.append(str(opt.get("label") or opt.get("value") or "").strip())
        else:
            labels.append(str(opt).strip())
    return [item for item in labels if item]


def _choice_kind(field: dict) -> str:
    blob = _field_blob(field)
    if "platform" in blob:
        return "platforms"
    if "categor" in blob:
        return "categories"
    return ""


def _as_list(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _choice_wanted(intake: dict, kind: str) -> list[str]:
    if kind == "platforms":
        return _as_list(intake.get("platforms"))
    primary = _as_list(intake.get("category")) + _as_list(intake.get("categories")) + _as_list(intake.get("tags"))
    return primary


def _allowed_category_fallback(intake: dict) -> list[str]:
    """Allowed listing categories, used only when the product category matches no option."""
    return _as_list((intake or {}).get("allowed_categories_for_listing"))


def _match_option(labels: list[str], wanted: list[str]) -> str:
    for option in labels:
        lowered = option.lower()
        for item in wanted:
            needle = item.lower()
            if needle and (needle == lowered or needle in lowered or lowered in needle):
                return option
    return ""


def _category_text(field: dict) -> bool:
    blob = _field_blob(field)
    return bool(re.search(r"\bcategor", blob) or re.search(r"\btags?\b", blob))


def _search_signal(field: dict) -> bool:
    if "search" in str(field.get("placeholder") or "").lower():
        return True
    if str(field.get("role") or "").lower() in {"combobox", "listbox"}:
        return True
    for key in ("aria_autocomplete", "aria_haspopup", "aria_controls"):
        if str(field.get(key) or "").strip():
            return True
    if str(field.get("aria_expanded") or "").strip():
        return True
    return bool(field.get("reveals_options"))


def is_category_combobox(field: dict) -> bool:
    """A category or tag search box, including a plain input that only looks like one after it is opened."""
    if str(field.get("tag") or "").lower() == "select":
        return False
    if str(field.get("type") or "").lower() in {"hidden", "file", "checkbox", "radio", "submit", "button", "password"}:
        return False
    return _category_text(field) and _search_signal(field)


def choice_is_required(field: dict) -> bool:
    """Optional choices, including ones labeled Optional, do not block the submit."""
    if re.search(r"\boptional\b", _field_blob(field)):
        return False
    return bool(field.get("required"))


def product_is_website(intake: dict) -> bool:
    """A product with an http website address."""
    return bool(re.match(r"https?://", str((intake or {}).get("website") or "").strip(), re.I))


def website_platform_option(field: dict, intake: dict) -> str:
    """The Web option when this product is a website and that option is on the control."""
    if "platform" not in _field_blob(field) or not product_is_website(intake):
        return ""
    for label in _choice_labels(field):
        if label.strip().lower() == "web":
            return label
    return ""


def is_platform_dropdown(field: dict) -> bool:
    """A Platforms select, combobox, or button. A chip counter or a platform checkbox is not one."""
    kind = str(field.get("type") or "").lower()
    tag = str(field.get("tag") or "").lower()
    role = str(field.get("role") or "").lower()
    if kind in {"checkbox", "radio", "file", "hidden"} or tag == "textarea":
        return False
    if tag == "input" and kind not in {"button", "submit"} and role not in {"combobox", "listbox"}:
        return False
    identity = " ".join(str(field.get(key) or "") for key in ("label", "name", "text", "accessible_name")).lower()
    return "platform" in identity


def _platform_face(field: dict) -> str:
    """The dropdown face with the chevron, arrows, and trailing punctuation removed."""
    raw = str(field.get("value") or field.get("text") or field.get("accessible_name") or "")
    cleaned = re.sub(r"[^\w\s]+", " ", raw, flags=re.UNICODE)
    return " ".join(cleaned.split())


def platform_unset(field: dict) -> bool:
    """A Platforms control still showing its placeholder, such as Select platforms ▾."""
    if not is_platform_dropdown(field):
        return False
    face = _platform_face(field)
    words = set(re.findall(r"[a-z0-9]+", face.lower()))
    placeholder = {"select", "a", "an", "platform", "platforms", "choose", "please", "dropdown"}
    if not words or words <= placeholder:
        return True
    options = [opt for opt in field.get("options") or [] if isinstance(opt, dict)]
    selected = [opt for opt in options if opt.get("selected")]
    if selected:
        label = _platform_face({"value": str(selected[0].get("label") or selected[0].get("value") or "")})
        label_words = set(re.findall(r"[a-z0-9]+", label.lower()))
        if not label_words or label_words <= placeholder:
            return True
    if options and not selected and face.lower() not in {
        str(opt.get("label") or "").strip().lower() for opt in options
    } | {str(opt.get("value") or "").strip().lower() for opt in options}:
        return True
    return False


def match_choice(field: dict, intake: dict) -> str:
    """An option whose label matches the intake. Never invent a category."""
    kind = _choice_kind(field)
    if not kind:
        return ""
    labels = _choice_labels(field)
    wanted = _choice_wanted(intake, kind)
    if kind == "platforms":
        picked = _match_option(labels, wanted) if wanted else ""
        return picked or website_platform_option(field, intake)
    picked = _match_option(labels, wanted)
    if picked or kind != "categories":
        return picked
    return _match_option(labels, _allowed_category_fallback(intake))


def choice_limit(field: dict) -> int:
    """How many categories a search box accepts. A plain select stays at one."""
    match = re.search(r"(?:up to|at most|maximum|max)\s+(\d+)", _field_blob(field))
    if match:
        return max(1, int(match.group(1)))
    if re.search(r"\bcategories\b", _field_blob(field)):
        return 3
    return 1


def category_queries(intake: dict) -> list[str]:
    """Short search terms from category and tags. Not the internal niche list."""
    queries: list[str] = []
    for item in _choice_wanted(intake, "categories"):
        queries.append(item)
        for word in re.findall(r"[a-z0-9]{3,}", item.lower()):
            if word not in {"the", "and", "for", "with"}:
                queries.append(word)
    found: list[str] = []
    for query in queries:
        if query and query.lower() not in {item.lower() for item in found}:
            found.append(query)
    return found[:8]


def _option_score(label: str, wanted: list[str]) -> int:
    lowered = label.lower()
    best = 0
    for item in wanted:
        needle = item.lower().strip()
        if not needle:
            continue
        if needle == lowered:
            best = max(best, 100)
        elif needle in lowered or lowered in needle:
            best = max(best, 70)
        elif set(re.findall(r"[a-z0-9]+", needle)) & set(re.findall(r"[a-z0-9]+", lowered)):
            best = max(best, 40)
    return best


def best_category_matches(groups: list[tuple[str, list[str]]], intake: dict, limit: int) -> list[str]:
    """Rank real options. A short list returned for a tag is a site match."""
    wanted = _choice_wanted(intake, "categories")
    baseline: set[str] = set()
    if groups and not groups[0][0]:
        baseline = {label.lower() for label in groups[0][1]}
    scored: dict[str, int] = {}
    for query, labels in groups:
        filtered = bool(query) and (len(labels) < len(baseline) or {label.lower() for label in labels} != baseline)
        for label in labels:
            score = _option_score(label, wanted)
            if filtered and score == 0 and 0 < len(labels) <= 5:
                score = 25
            if score > scored.get(label, 0):
                scored[label] = score
    ranked = sorted((score, label) for label, score in scored.items() if score > 0)
    ranked.sort(key=lambda item: (-item[0], item[1].lower()))
    return [label for _, label in ranked[: max(0, limit)]]


def no_match_message(text: str) -> str:
    match = re.search(r"no categor\w* match[^.]*|no results[^.]*|no match[^.]{0,40}", text or "", re.I)
    return " ".join(match.group(0).split()) if match else ""


def category_fill_refused(field: dict, value: str) -> bool:
    """Never type into a category field unless the value is an exact visible option."""
    if not is_category_combobox(field) or not str(value or "").strip():
        return False
    labels = [label.lower() for label in _choice_labels(field)]
    return str(value).strip().lower() not in labels


_AI_AUTOFILL = re.compile(
    r"\b(?:fetch with ai|fill from website|fill with ai|autofill|auto-fill|generate with ai|generate description|write with ai|ai autofill|ai fill|ai writer)\b",
    re.I,
)


def is_ai_autofill(field: dict) -> bool:
    blob = " ".join(str(field.get(key) or "") for key in ("text", "label", "nearby", "placeholder"))
    return bool(_AI_AUTOFILL.search(blob))


def page_required_names(text: str) -> list[str]:
    """Listing fields the page itself says are still required."""
    found: list[str] = []
    for match in re.finditer(
        r"\b(website url|product name|tagline|description)\b[^.]{0,40}\brequired\b|\brequired\b[^.]{0,40}\b(website url|product name|tagline|description)\b",
        text or "",
        re.I,
    ):
        raw = (match.group(1) or match.group(2) or "").lower()
        name = {"website url": "Website URL", "product name": "Product name", "tagline": "Tagline", "description": "Description"}.get(raw, "")
        if name and name not in found:
            found.append(name)
    return found


def _address_part(intake: dict, key: str) -> str:
    raw = intake.get("business_address") or {}
    if isinstance(raw, dict):
        return str(raw.get(key) or "").strip()
    return ""


def location_option(field: dict, intake: dict) -> str:
    """Country or city from business_address, only when an option actually matches."""
    blob = _field_blob(field)
    if re.search(r"\bcountry\b", blob):
        wanted = _address_part(intake, "country")
    elif re.search(r"\bcity\b", blob):
        wanted = _address_part(intake, "city")
    else:
        return ""
    if not wanted:
        return ""
    labels = _choice_labels(field)
    if not labels:
        return wanted
    return _match_option(labels, [wanted])


def missing_intake_keys(fields: list[dict], intake: dict) -> list[str]:
    """Keys the intake must grow before this form can be filled honestly."""
    missing: list[str] = []
    for field in fields:
        blob = _field_blob(field)
        need = required_min_length(field)
        if need and ("description" in blob or "about" in blob or "summary" in blob or need >= 500):
            if not description_for_field(field, intake):
                missing.append("long_description_500" if need >= 500 else "description_long")
        kind = _choice_kind(field)
        if (
            kind
            and choice_is_required(field)
            and _choice_labels(field)
            and str(field.get("role") or "").lower() != "combobox"
            and not match_choice(field, intake)
            and (not str(field.get("value") or "").strip() or platform_unset(field))
        ):
            missing.append(kind)
    found: list[str] = []
    for key in missing:
        if key not in found:
            found.append(key)
    return found


def category_match_words(intake: dict) -> list[str]:
    """Category words from the intake, including the allowed-category list."""
    words: list[str] = []
    for key in ("allowed_categories_for_listing", "category", "categories", "tags"):
        words.extend(_as_list((intake or {}).get(key)))
    return words


def _compact_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def _name_matches_words(name: str, words: list[str]) -> bool:
    token = _compact_name(name)
    if len(token) < 3:
        return False
    for word in words:
        needle = _compact_name(word)
        if len(needle) < 3:
            continue
        if token == needle or token in needle or needle in token:
            return True
    return False


def is_category_choice(field: dict) -> bool:
    """A chip, an aria-pressed button, or a label.chip-check. A text input, textarea, or select is not one."""
    tag = str(field.get("tag") or "").lower()
    kind = str(field.get("type") or "").lower()
    if tag in {"textarea", "select"} or kind in {"text", "textarea", "email", "url", "search", "tel", "password", "number", "hidden"}:
        return False
    if tag == "input" and kind not in {"button", "submit", "checkbox", "radio"}:
        return False
    return bool(field.get("chip"))


def _category_choice_name(field: dict) -> str:
    """The chip's own text. A filled value is not a category name."""
    value = " ".join(str(field.get("value") or "").split())
    name = accessible_name(field)
    if value and name == value:
        name = " ".join(str(field.get("text") or field.get("label") or "").split())
    return name


def required_category_selector(fields: list[dict], visible: str, intake: dict) -> str:
    """A required category chip or button that matches the intake. Empty when none does."""
    words = category_match_words(intake)
    if not words:
        return ""
    asked = bool(
        re.search(
            r"pick a categor|select a categor|choose a categor|categor\w* to continue|category required|categor\w* required",
            visible or "",
            re.IGNORECASE,
        )
    )
    matches: list[dict] = []
    for field in fields or []:
        if field.get("hidden") or field.get("collapsed"):
            continue
        if not is_category_choice(field):
            continue
        if field.get("checked") or field.get("selected"):
            continue
        if advance_name(field):
            continue
        if _subcategory_confirmation_chip(field, fields):
            continue
        name = _category_choice_name(field)
        if not name or not _name_matches_words(name, words):
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("label", "nearby", "text", "placeholder")).lower()
        if not (asked or field.get("chip") or "categor" in blob):
            continue
        if str(field.get("selector") or ""):
            matches.append(field)
    exact = [item for item in matches if _compact_name(_category_choice_name(item)) in {_compact_name(word) for word in words}]
    chosen = (exact or matches)[:1]
    if chosen:
        return str(chosen[0].get("selector") or "")
    return ""


def allowed_category_missing(fields: list[dict], visible: str, intake: dict) -> bool:
    """A required category whose pills include nothing the intake may use."""
    chips = [
        field
        for field in fields or []
        if field.get("chip") and not field.get("hidden") and not advance_name(field)
    ]
    if not chips or any(field.get("checked") or field.get("selected") for field in chips):
        return False
    words = category_match_words(intake)
    if words and any(_name_matches_words(_category_choice_name(field), words) for field in chips):
        return False
    blob = visible or ""
    for field in chips:
        blob += " " + " ".join(str(field.get(key) or "") for key in ("label", "nearby", "text"))
    return bool(
        re.search(
            r"category\s*\*|please (?:pick|select|choose) a categor|category required|categor\w* required",
            blob,
            re.IGNORECASE,
        )
    )


def category_reveal_selector(fields: list[dict], visible: str, intake: dict) -> str:
    """The Show all control that hides the matching category. Empty when the match is already visible."""
    if not category_match_words(intake):
        return ""
    if required_category_selector(fields, visible, intake):
        return ""
    words = category_match_words(intake)
    chips = [field for field in fields or [] if field.get("chip") and not advance_name(field)]
    if not chips:
        return ""
    for field in chips:
        if (field.get("checked") or field.get("selected")) and _name_matches_words(accessible_name(field), words):
            return ""
    for field in fields or []:
        if advance_name(field):
            continue
        if re.match(r"^show all\b", accessible_name(field), re.IGNORECASE):
            selector = str(field.get("selector") or "")
            if selector:
                return selector
    return ""


def url_details_selector(fields: list[dict]) -> str:
    """Fetch details after the URL, or Skip, fill in by hand when Fetch details is absent."""
    fetch = ""
    skip = ""
    for field in fields or []:
        if field.get("hidden") or field.get("collapsed"):
            continue
        name = accessible_name(field).strip().lower()
        selector = str(field.get("selector") or "")
        if not selector:
            continue
        if re.match(r"^fetch details\b", name):
            fetch = selector
        elif re.match(r"^skip\b", name) and "fill" in name:
            skip = selector
    return fetch or skip


def category_group_unselected(fields: list[dict], visible: str) -> bool:
    """A Category * group whose chips are all unselected."""
    chips = [field for field in fields or [] if field.get("chip") and not advance_name(field)]
    if not chips or any(field.get("checked") or field.get("selected") for field in chips):
        return False
    blob = visible or ""
    for field in list(fields or []):
        blob += " " + " ".join(str(field.get(key) or "") for key in ("label", "text", "accessible_name", "nearby"))
    return bool(re.search(r"category\s*\*", blob, re.IGNORECASE))


_UNMAPPED_CONTENT = (
    (re.compile(r"key features?", re.IGNORECASE), "Key features"),
    (re.compile(r"use cases?", re.IGNORECASE), "Use cases"),
    (re.compile(r"\btags?\b", re.IGNORECASE), "Tags"),
)


def unmapped_required_names(fields: list[dict], intake: dict) -> list[str]:
    """Key features, use cases, or tags that are required and absent from the intake."""
    names: list[str] = []
    for field in fields or []:
        kind = str(field.get("type") or "").lower()
        if kind in {"submit", "button", "hidden", "checkbox", "radio", "file"} or field.get("chooser"):
            continue
        if not _required_control(field):
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("label", "name", "placeholder"))
        label = ""
        for pattern, name in _UNMAPPED_CONTENT:
            if pattern.search(blob):
                label = name
                break
        if not label or label in names:
            continue
        if value_for_field(field, intake) or list_field_values(field, intake) or control_done(field, intake, ""):
            continue
        names.append(label)
    return names


def choice_not_in_intake(field: dict, intake: dict) -> bool:
    """A platform, pricing, or category control the intake does not support."""
    if not field or advance_name(field):
        return False
    name = accessible_name(field).strip()
    if not name:
        return False
    kind = str(field.get("type") or "").lower()
    tag = str(field.get("tag") or "").lower()
    if kind not in {"checkbox", "radio", "button"} and tag != "button":
        return False
    blob = " ".join(str(field.get(key) or "") for key in ("label", "nearby", "text", "name", "placeholder")).lower()
    lowered = name.lower()
    if "platform" in blob:
        wanted = [item.lower() for item in _as_list((intake or {}).get("platforms"))]
        return not any(lowered == item or lowered in item or item in lowered for item in wanted)
    if re.search(r"\bfreemium\b", lowered):
        return "freemium" not in str((intake or {}).get("pricing_summary") or "").lower()
    if is_optional_badge(field):
        return True
    if field.get("chip") or "categor" in blob:
        return not _name_matches_words(name, category_match_words(intake or {}))
    return False


_PLACEHOLDER_CHOICE = re.compile(
    r"^(?:select|choose|pick)\s+(?:a|an|your)\s+[a-z][a-z ]*$",
    re.IGNORECASE,
)


def placeholder_choice_line(line: str) -> bool:
    """A dropdown's unselected face, such as Select a category. A please-select sentence is not one."""
    return bool(_PLACEHOLDER_CHOICE.match(" ".join((line or "").split()).strip().rstrip(".")))


def category_choice_made(fields: list[dict] | None) -> bool:
    """A category control whose current value is a real option."""
    for field in fields or []:
        if "categor" not in _field_blob(field):
            continue
        value = " ".join(str(field.get("value") or "").split())
        if value and not placeholder_choice_line(value):
            return True
        for opt in field.get("options") or []:
            if not isinstance(opt, dict) or not opt.get("selected"):
                continue
            label = " ".join(str(opt.get("label") or opt.get("value") or "").split())
            if str(opt.get("value") or "").strip() and not placeholder_choice_line(label):
                return True
    return False


def category_stuck_reason(visible: str, fields: list[dict] | None = None) -> str:
    """The page still requires a category after Continue."""
    if category_choice_made(fields):
        if re.search(
            r"please (?:pick|select|choose) a categor|category required|categor\w* required",
            visible or "",
            re.IGNORECASE,
        ):
            return "Category required and not selected"
        return ""
    if re.search(
        r"pick a categor|select a categor|choose a categor|category required|categor\w* required",
        visible or "",
        re.IGNORECASE,
    ):
        return "Category required and not selected"
    if category_group_unselected(fields or [], visible or ""):
        return "Category required and not selected"
    return ""


def selected_category_outside_intake(fields: list[dict], intake: dict) -> str:
    """A required category that is already filled with a value the intake does not list."""
    words = category_match_words(intake)
    for field in fields or []:
        blob = " ".join(str(field.get(key) or "") for key in ("label", "name", "placeholder", "nearby")).lower()
        if "categor" not in blob:
            continue
        if not field.get("required") and not choice_is_required(field):
            continue
        value = " ".join(str(field.get("value") or "").split())
        if not value or _name_matches_words(value, words):
            continue
        return value[:80]
    return ""


def is_optional_badge(field: dict) -> bool:
    """A badge or reciprocal control that the page does not require."""
    blob = " ".join(str(field.get(key) or "") for key in ("label", "text", "nearby", "accessible_name")).lower()
    if "badge" not in blob and "reciprocal" not in blob and "backlink" not in blob:
        return False
    if field.get("required"):
        return False
    if re.search(r"\b(required|must)\b", blob):
        return False
    return True


def plain_sum_answer(text: str) -> str:
    """The sum of two small numbers in a plain question. Image and third-party captchas stay blank."""
    if re.search(r"recaptcha|hcaptcha|turnstile|select all images", text or "", re.IGNORECASE):
        return ""
    match = re.search(r"what is\s+(\d{1,2})\s*\+\s*(\d{1,2})\b", text or "", re.IGNORECASE)
    if not match:
        return ""
    left, right = int(match.group(1)), int(match.group(2))
    if left > 20 or right > 20:
        return ""
    return str(left + right)


def sum_field_selector(fields: list[dict], visible: str) -> str:
    """The empty input that should receive a plain sum shown on the page."""
    if not plain_sum_answer(visible):
        return ""
    for field in fields or []:
        if field.get("collapsed") or field.get("hidden"):
            continue
        name = str(field.get("name") or "").lower()
        if name in {"math_answer", "mathanswer"} and not str(field.get("value") or "").strip():
            return str(field.get("selector") or "")
    for field in fields or []:
        blob = accessible_name(field).lower()
        kind = str(field.get("type") or "").lower()
        if field.get("collapsed") or field.get("hidden"):
            continue
        if "what is" in blob and kind not in {"button", "submit", "checkbox", "radio", "hidden", "file"}:
            if not str(field.get("value") or "").strip():
                return str(field.get("selector") or "")
    empties = []
    for field in fields or []:
        kind = str(field.get("type") or "").lower()
        tag = str(field.get("tag") or "").lower()
        if tag not in {"input", "textarea"} or kind in {"button", "submit", "checkbox", "radio", "file", "hidden", "email", "url", "password"}:
            continue
        if field.get("collapsed") or field.get("hidden"):
            continue
        if is_website_field(field) or str(field.get("value") or "").strip():
            continue
        empties.append(field)
    if len(empties) == 1:
        return str(empties[0].get("selector") or "")
    return ""


_SIDEBAR_VALIDATION = re.compile(
    r"\b(?:before you submit|submission is free|the site must be in english|one site can be added to many subcategor)\b",
    re.IGNORECASE,
)


def validation_errors(text: str) -> str:
    lines = []
    for line in re.split(r"[\n]+|(?<=[.?!])\s+", text or ""):
        cleaned = " ".join(line.split()).strip()
        if not cleaned or len(cleaned) > 180 or _SIDEBAR_VALIDATION.search(cleaned):
            continue
        if re.search(r"\bno\b", cleaned, re.I) and re.search(r"\brequired\b", cleaned, re.I):
            if not re.search(r"\b(must|at least|too short|invalid|please enter|is required)\b", cleaned, re.I):
                continue
        if re.search(r"\b(must|at least|too short|required|invalid|please enter|characters)\b", cleaned, re.I):
            lines.append(cleaned)
    return "; ".join(lines[:4])


def required_errors_intake_can_fill(text: str, intake: dict) -> bool:
    """Required-field lines the intake can supply. Other validation stays."""
    lines = [
        " ".join(line.split())
        for line in re.split(r"[\n;]+|(?<=[.?!])\s+", text or "")
        if re.search(r"\b(?:is required|a valid url is required)\b", line or "", re.I)
    ]
    if not lines:
        return False
    intake = intake or {}
    for line in lines:
        low = line.lower()
        if "url" in low and str(intake.get("website") or "").strip():
            continue
        if "tagline" in low and str(intake.get("one_line") or intake.get("description_short") or intake.get("description_long") or "").strip():
            continue
        if "email" in low and str(intake.get("contact_email") or intake.get("signup_email") or "").strip():
            continue
        if "description" in low and str(intake.get("description_long") or intake.get("one_line") or "").strip():
            continue
        if "name" in low and str(intake.get("product_name") or "").strip():
            continue
        return False
    return True


def cookie_selector(fields: list[dict]) -> str:
    for field in fields:
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label", "nearby", "selector")).lower()
        if "cookie" not in blob and "consent" not in blob:
            continue
        if any(word in blob for word in ("accept", "agree", "allow", "got it")):
            return str(field.get("selector") or "")
    return ""


def is_oauth_button(field: dict) -> bool:
    """A Continue/Sign in with Google, GitHub, or Apple control, or a Google preference button."""
    blob = " ".join(str(field.get(key) or "") for key in ("text", "label", "accessible_name")).lower()
    if re.search(r"\bgoogle\b", blob) and re.search(r"\bpreferred\b", blob):
        return True
    return bool(
        re.search(r"\b(?:google|github|apple|microsoft|discord)\b", blob)
        and re.search(r"\b(?:continue|sign[\s-]?in|log[\s-]?in|sign[\s-]?up)\b", blob)
    )


def google_selector(fields: list[dict]) -> str:
    for field in fields:
        if not is_oauth_button(field):
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label")).lower()
        if re.search(r"\bgoogle\b", blob):
            return str(field.get("selector") or "")
    return ""


def forbidden_oauth_selector(fields: list[dict], selector: str) -> bool:
    for field in fields:
        if field.get("selector") != selector:
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label", "nearby")).lower()
        return any(name in blob for name in FORBIDDEN_OAUTH)
    return False


def google_scope_refused(
    visible: str,
    *,
    url: str = "",
    after_google_click: bool = False,
    path: str = "off",
) -> bool:
    """A YouTube field on a directory form is not a Google consent screen."""
    on_google = "accounts.google.com" in (url or "").lower()
    if path != "email+google" and not on_google:
        return False
    if not on_google and not after_google_click:
        return False
    lowered = (visible or "").lower()
    if "wants to access" not in lowered and "google account" not in lowered:
        return False
    return any(re.search(rf"\b{re.escape(word)}\b", lowered) for word in BROAD_SCOPE_WORDS)


_GOOGLE_WORD = re.compile(r"\bgoogle\b", re.IGNORECASE)
_VERIFY_ITS_YOU = re.compile(r"\bverify it['’]s you\b", re.IGNORECASE)
_TAP_ON_PHONE = re.compile(r"\btap\b.{0,80}\bon your phone\b", re.IGNORECASE)


def google_prompt_number(visible: str, *, url: str = "", after_google_click: bool = False) -> str:
    """A 2FA number only counts on accounts.google.com, or after this runner clicked Google.

    Ordinary page text such as 'iPhone' or 'since 2015' is not a prompt.
    """
    on_google = "accounts.google.com" in (url or "").lower()
    if not on_google and not after_google_click:
        return ""
    text = visible or ""
    if not _GOOGLE_WORD.search(text):
        return ""
    if not (_VERIFY_ITS_YOU.search(text) or _TAP_ON_PHONE.search(text)):
        return ""
    match = re.search(r"\b(\d{2,8})\b", text)
    return match.group(1) if match else "shown on the page"


def _stored_text(value) -> str:
    """A counter such as 0/120 is not a saved answer."""
    text = str(value or "").strip()
    if re.fullmatch(r"0\s*/\s*\d+", text):
        return ""
    return text


def values_match(current: str, intended: str) -> bool:
    """A non-empty read-back that equals the intended value. Empty never matches."""
    live = _stored_text(current)
    wanted = str(intended or "").strip()
    return bool(live) and bool(wanted) and live == wanted


def field_identity(field: dict) -> str:
    parts = [
        str(field.get("label") or "").strip().lower(),
        str(field.get("name") or "").strip().lower(),
        str(field.get("placeholder") or "").strip().lower(),
    ]
    identity = "|".join(parts).strip("|")
    return identity or str(field.get("selector") or "")


def page_fingerprint(url: str, fields: list[dict]) -> str:
    keys = tuple(sorted(field_identity(field) for field in fields))
    return f"{url}#{hash(keys)}"


def repeat_verdict(
    history: list[dict],
    action_kind: str,
    selector: str,
    value: str,
    current: str,
    *,
    identity: str = "",
    fingerprint: str = "",
    last_fingerprint: str = "",
) -> str:
    """already filled, repeat loop, or empty when the action should run.

    A click that changes the URL or the set of fields is not a loop, even when
    the control's id was rewritten by the page.
    """
    if fingerprint and last_fingerprint and fingerprint != last_fingerprint:
        return ""
    key = identity or selector
    skips = [
        item
        for item in history
        if item.get("action") == action_kind and item.get("skipped") and (item.get("identity") or item.get("selector")) == key
    ]
    if action_kind == "fill" and current and current == value:
        if skips:
            return "repeat loop"
        return "already filled"
    same = [
        item
        for item in history
        if item.get("action") == action_kind
        and not item.get("skipped")
        and (item.get("identity") or item.get("selector")) == key
    ]
    if len(same) >= 2 and (not fingerprint or fingerprint == last_fingerprint):
        return "repeat loop"
    return ""


def is_hear_about_field(field: dict) -> bool:
    """How did you hear about us. It is not a category."""
    blob = _field_blob(field)
    return bool(re.search(r"how did you hear|hear-about|hear_about|heard about us", blob))


def approved_hear_about(field: dict, intake: dict) -> str:
    """An intake source that matches one of the field's options. Nothing is invented."""
    wanted = ""
    for key in ("hear_about", "how_did_you_hear", "referral_source"):
        text = str((intake or {}).get(key) or "").strip()
        if text:
            wanted = text
            break
    if not wanted:
        return ""
    options = [opt for opt in field.get("options") or [] if isinstance(opt, dict)]
    if not options:
        return wanted
    for opt in options:
        label = str(opt.get("label") or "").strip()
        value = str(opt.get("value") or "").strip()
        if wanted.lower() in {label.lower(), value.lower()} and value and not placeholder_choice_line(label):
            return label or value
    return ""


def is_free_terms_checkbox(field: dict) -> bool:
    """A required terms checkbox on the free submission. A paid or newsletter box is not one."""
    if str(field.get("type") or "").lower() != "checkbox":
        return False
    if is_newsletter_field(field):
        return False
    blob = _field_blob(field)
    if re.search(r"\b(?:paid|premium|featured|boost|fast[- ]track|priority|sponsored)\b", blob):
        return False
    return bool(re.search(r"\b(?:agree to|terms of service|privacy policy|i agree)\b", blob))


def is_newsletter_field(field: dict) -> bool:
    """A newsletter or subscribe box. The submission form's email field is not one."""
    blob = " ".join(str(field.get(key) or "") for key in ("label", "placeholder", "name", "text", "nearby")).lower()
    return bool(re.search(r"\b(?:newsletter|subscribe|weekly email)\b", blob))


def is_newsletter_signup(field: dict) -> bool:
    """A Sign up or Subscribe control for a newsletter. The listing submit is not one."""
    plain = " ".join(re.sub(r"[^\w\s]", " ", accessible_name(field)).split()).lower()
    if not re.search(r"\b(?:sign up|subscribe)\b", plain):
        return False
    if field.get("in_header") or field.get("in_footer") or field.get("in_nav"):
        return True
    blob = " ".join(str(field.get(key) or "") for key in ("label", "placeholder", "name", "text", "nearby")).lower()
    return bool(re.search(r"\b(?:newsletter|subscribe|weekly email)\b", blob))


def is_submission_email(field: dict) -> bool:
    """An email input in the submission form. Newsletter, footer, and button controls are not."""
    if is_newsletter_field(field) or is_oauth_button(field):
        return False
    if field.get("in_footer") or field.get("in_header") or field.get("in_nav"):
        return False
    tag = str(field.get("tag") or "").lower()
    if tag not in {"input", "textarea"}:
        return False
    kind = str(field.get("type") or "").lower()
    blob = " ".join(str(field.get(key) or "") for key in ("label", "placeholder", "name")).lower()
    return kind == "email" or bool(re.search(r"\bemail\b", blob))


def email_link_selector(fields: list[dict]) -> str:
    """The email Send link or magic-link control. Google sign-in is not one."""
    for field in fields or []:
        if is_oauth_button(field) or is_newsletter_signup(field):
            continue
        tag = str(field.get("tag") or "").lower()
        kind = str(field.get("type") or "").lower()
        if tag in {"input", "textarea", "select"} and kind not in {"submit", "button"}:
            continue
        blob = " ".join(
            re.sub(r"[^\w\s]", " ", str(field.get(key) or ""))
            for key in ("accessible_name", "text", "label", "nearby")
        )
        plain = " ".join(blob.split()).lower()
        if re.search(r"\b(?:magic link|send magic link|send link|email send)\b", plain):
            selector = str(field.get("selector") or "")
            if selector:
                return selector
    return ""


def can_fill(field: dict) -> bool:
    if field.get("contenteditable"):
        return True
    if str(field.get("role") or "").lower() == "textbox":
        return True
    tag = str(field.get("tag") or "").lower()
    kind = str(field.get("type") or "").lower()
    if tag == "textarea":
        return True
    if tag == "select":
        return False
    if tag != "input":
        return False
    return kind not in {"submit", "button", "checkbox", "radio", "file", "hidden", "image", "password"}


def error_text(exc: BaseException) -> str:
    message = " ".join(str(exc).split())[:400]
    return f"{exc.__class__.__name__}: {message}".strip()


def navigation_error(exc: BaseException) -> bool:
    text = f"{exc.__class__.__name__} {exc}".lower()
    return "navigat" in text or "unable to retrieve content" in text


def browser_died(exc: BaseException) -> bool:
    text = f"{exc.__class__.__name__} {exc}".lower()
    return any(token in text for token in ("target closed", "browser closed", "browser has been closed", "context closed"))


_LOGIN_REJECTED = ("invalid login credentials", "incorrect password", "wrong password")
_AUTH_ERRORS = _LOGIN_REJECTED + ("already exists", "already registered", "already in use", "email is taken")


def auth_error_text(visible: str) -> str:
    """The login or signup error sentence, when the page shows one."""
    raw = " ".join((visible or "").split())
    lowered = raw.lower()
    for phrase in _AUTH_ERRORS:
        at = lowered.find(phrase)
        if at < 0:
            continue
        start = raw.rfind(".", 0, at)
        if start < 0:
            start = max(0, at - 60)
        else:
            start += 1
        end = raw.find(".", at + len(phrase))
        if end < 0:
            end = min(len(raw), at + len(phrase) + 60)
        sentence = raw[start:end].strip()
        if len(sentence) > 160:
            sentence = raw[max(0, at - 40) : at + len(phrase) + 40].strip()
        return sentence
    return ""


def login_rejected(visible: str) -> bool:
    lowered = (visible or "").lower()
    return any(phrase in lowered for phrase in _LOGIN_REJECTED)


def account_exists(visible: str) -> bool:
    """A duplicate account or email in one sentence. 'No account needed' is not one."""
    text = re.sub(r"\bno account needed\b", " ", (visible or "").lower())
    if "email is taken" in text:
        return True
    pattern = re.compile(
        r"\b(?:account|email|e-mail|address)\b.{0,80}\b(?:already exists|already registered|already in use)\b"
        r"|\b(?:already exists|already registered|already in use)\b.{0,80}\b(?:account|email|e-mail|address)\b"
    )
    sentences = [part.strip() for part in re.split(r"[.!?\n]+", text) if part.strip()]
    return any(pattern.search(sentence) for sentence in sentences)


def listed_subcategory(visible: str) -> str:
    """A subcategory the directory says this site is already listed in. Empty when none is named."""
    match = re.search(r"listed in:\s*([^\n.]+)", visible or "", re.IGNORECASE)
    if not match:
        return ""
    name = " ".join(match.group(1).split())
    if re.search(r"no subcategory", name, re.IGNORECASE):
        return ""
    return name[:120]


def empty_required(fields: list[dict]) -> list[str]:
    missing = []
    for field in fields:
        if is_newsletter_field(field) or is_archive_search(field):
            continue
        if not field.get("required"):
            continue
        kind = str(field.get("type") or "").lower()
        if kind in {"submit", "button", "checkbox", "radio", "hidden"}:
            continue
        label = str(field.get("label") or field.get("name") or field.get("selector") or "field")
        if kind == "file":
            if not field.get("filled") and not field.get("files"):
                missing.append(label)
            continue
        if platform_unset(field) or not str(field.get("value") or "").strip():
            missing.append(label)
    return missing


def missing_required_labels(fields: list[dict], text: str = "") -> list[str]:
    """Required controls that are still empty, plus names from validation text."""
    found: list[str] = []
    for field in fields:
        if is_newsletter_field(field):
            continue
        kind = str(field.get("type") or "").lower()
        if kind in {"submit", "button", "checkbox", "radio", "hidden"}:
            continue
        label = str(field.get("label") or field.get("name") or "").strip()
        clean = " ".join(label.replace("*", " ").split())
        required = bool(field.get("required")) or "*" in label
        if not required or not clean:
            continue
        if kind == "file":
            empty = not field.get("files") and not field.get("filled")
        else:
            empty = platform_unset(field) or not str(field.get("value") or "").strip()
        if empty or field.get("invalid"):
            found.append(clean.split(" Drag ")[0][:80])
    for match in re.finditer(r"\b([A-Za-z][A-Za-z0-9 ]{0,40}?) is required\b", text or "", re.I):
        name = " ".join(match.group(1).split())
        if re.search(r"\b(?:newsletter|weekly email)\b", name, re.I):
            continue
        if name and name not in found:
            found.append(name)
    return found


_UPLOAD_COUNTER = re.compile(r"\((\d+)\s*/\s*\d+\)")
_UPLOAD_SUCCESS = re.compile(r"uploaded|success|✓|✔", re.IGNORECASE)
_UPLOAD_ERROR_WORDS = re.compile(
    r"too large|invalid|unsupported|\bfailed\b|\berror\b|not allowed|can(?:not|'t) upload|files of this type",
    re.IGNORECASE,
)
_DROPZONE_PROMPT = re.compile(
    r"[^.!\n]*(?:drag\s*(?:and|&)\s*drop|click to upload|first screenshot becomes your hero)[^.!\n]*",
    re.IGNORECASE,
)
_SIGNUP_PHRASES = ("sign up", "signup", "register", "create a free account", "create account", "create an account")
_LOGIN_PHRASES = ("log in", "login", "sign in")


def _upload_count(state: dict) -> int | None:
    text = " ".join(str(state.get("zone") or state.get("text") or "").split())
    counts = [int(match.group(1)) for match in _UPLOAD_COUNTER.finditer(text)]
    return max(counts) if counts else None


def listing_field_name(field: dict) -> str:
    """Website URL, Product name, Tagline, or Description. Empty for every other control."""
    if str(field.get("type") or "").lower() == "file":
        return ""
    blob = _field_blob(field)
    if is_website_field(field) or re.search(r"\bwebsite\b", blob):
        return "Website URL"
    if "tagline" in blob:
        return "Tagline"
    if "description" in blob or re.search(r"\babout\b", blob):
        return "Description"
    if "product" in blob and re.search(r"\bname\b", blob):
        return "Product name"
    return ""


def empty_listing_fields(fields: list[dict]) -> list[str]:
    missing: list[str] = []
    for field in fields:
        name = listing_field_name(field)
        if name and name not in missing and not str(field.get("value") or "").strip():
            missing.append(name)
    return missing


def _without_dropzone_prompt(text: str) -> str:
    return " ".join(_DROPZONE_PROMPT.sub(" ", text or "").split())


def upload_rejection(before: dict, after: dict) -> str:
    """An error that appeared after the upload. The dropzone prompt is not an error."""
    before_text = " ".join(str(before.get(key) or "") for key in ("zone", "text")).split()
    before_text = " ".join(before_text)
    after_text = " ".join(str(after.get(key) or "") for key in ("zone", "text")).split()
    after_text = " ".join(after_text)
    if after_text.startswith(before_text):
        gained = after_text[len(before_text) :]
    elif before_text and before_text in after_text:
        gained = after_text.replace(before_text, " ", 1)
    else:
        gained = after_text
    gained = _without_dropzone_prompt(gained)
    match = _UPLOAD_ERROR_WORDS.search(gained)
    if not match:
        return ""
    return match.group(0)


def upload_accepted(before: dict, after: dict) -> bool:
    """Any one signal is enough. A site may clear the FileList after it accepts the file.

    A rejection that appeared after the upload wins, even when the file input was removed.
    The dropzone's own prompt is not a rejection.
    A higher dropzone counter, or a new thumbnail inside the upload section, counts.
    """
    if upload_rejection(before, after):
        return False
    before_text = " ".join(str(before.get("text") or "").split())
    after_text = " ".join(str(after.get("text") or "").split())
    before_count = _upload_count(before)
    after_count = _upload_count(after)
    if after_count is not None and after_count > (before_count or 0):
        return True
    if int(after.get("thumbs") or 0) > int(before.get("thumbs") or 0):
        return True
    if int(after.get("ticks") or 0) > int(before.get("ticks") or 0):
        return True
    if int(after.get("previews") or 0) > int(before.get("previews") or 0):
        return True
    if int(after.get("files") or 0) >= 1:
        return True
    if after.get("event"):
        return True
    if after.get("detached") and not before.get("detached"):
        return True
    filename = str(after.get("filename") or "")
    if filename and filename.lower() in after_text.lower() and filename.lower() not in before_text.lower():
        return True
    if bool(after.get("preview")) and not before.get("preview"):
        return True
    gained = after_text[len(before_text):] if after_text.startswith(before_text) else after_text
    if after_text != before_text and _UPLOAD_SUCCESS.search(gained or after_text) and not _UPLOAD_SUCCESS.search(before_text):
        return True
    return False


_ADVANCE_EXACT = {"submit", "finish", "launch", "schedule launch", "complete submission"}
_ADVANCE_PREFIXES = ("save and continue", "continue", "next", "proceed", "review")
_PAID_BUTTON = re.compile(
    r"premium|featured|upgrade|\bbuy\b|\bpay\b|checkout|boost|pick your launch plan|upsell|[$€£]\s*\d",
    re.IGNORECASE,
)
_CHROME_NAME = re.compile(r"^(?:back|previous)$", re.IGNORECASE)
_COMPLETED_EDIT = re.compile(r"completed\s+edit", re.IGNORECASE)


def accessible_name(field: dict) -> str:
    return " ".join(str(field.get("accessible_name") or field.get("text") or field.get("label") or "").split())


def is_runway_submit(field: dict) -> bool:
    """The step's Get on the Runway button. A header or nav link with that name is not it."""
    plain = " ".join(re.sub(r"[^\w\s]", " ", accessible_name(field)).split()).lower()
    if plain != "get on the runway":
        return False
    if field.get("in_header") or field.get("in_nav"):
        return False
    if str(field.get("tag") or "").lower() == "a":
        return False
    return True


def is_free_submit_control(field: dict) -> bool:
    """The form's free submit control, whether its selector is an id or a data-dsk marker."""
    if not field or field.get("disabled") or is_chrome_control(field) or is_oauth_button(field) or is_newsletter_signup(field):
        return False
    plain = " ".join(re.sub(r"[^\w\s]", " ", accessible_name(field)).split()).lower()
    if re.search(r"\b(?:fast[- ]track|priority|expedited|instant|standard|paid)\b", plain):
        return False
    kind = str(field.get("type") or "").lower()
    if kind == "submit" or plain == "send" or plain == "submit" or plain.startswith("submit ") or plain == "list it free":
        return True
    return is_runway_submit(field)


def is_chrome_control(field: dict) -> bool:
    """Sidebar, stepper, Back, Previous, and Completed edit controls are not form fields."""
    tag = str(field.get("tag") or "").lower()
    kind = str(field.get("type") or "").lower()
    if field.get("in_form") and tag in {"input", "textarea", "select"}:
        return False
    if field.get("in_form") and "list it free" in accessible_name(field).lower():
        return False
    if field.get("in_stepper") or field.get("in_sidebar"):
        return True
    blob = " ".join(str(field.get(key) or "") for key in ("accessible_name", "text", "label"))
    if _CHROME_NAME.match(accessible_name(field)):
        return True
    if _COMPLETED_EDIT.search(blob):
        return True
    return False


def is_suggestion_chip(field: dict) -> bool:
    """A + or Add chip, including FAQ suggestions and Add question / Add link. A category chip is not one."""
    if field.get("chip"):
        return False
    tag = str(field.get("tag") or "").lower()
    kind = str(field.get("type") or "").lower()
    if tag in {"input", "textarea", "select"} or kind in {"text", "textarea", "email", "url", "search", "tel"}:
        return False
    if is_tagline_field(field):
        return False
    name = accessible_name(field)
    if not name:
        return False
    if re.match(r"^add more details\b", name, re.IGNORECASE):
        return False
    if name[:1] in {"+", "＋"}:
        return True
    if re.match(r"^add\b", name, re.IGNORECASE):
        return True
    lowered = name.lower()
    if "add question" in lowered or "add link" in lowered or "faq suggestion" in lowered:
        return True
    return False


def _intake_text_blob(intake: dict) -> str:
    parts: list[str] = []
    for key in ("faq", "faqs", "maker_note", "founder_note", "one_line", "description_short", "description_long"):
        value = (intake or {}).get(key)
        if isinstance(value, list):
            parts.extend(str(item) for item in value)
        elif isinstance(value, dict):
            parts.extend(f"{name} {item}" for name, item in value.items())
        elif value:
            parts.append(str(value))
    social = (intake or {}).get("social") or (intake or {}).get("socials") or {}
    if isinstance(social, dict):
        parts.extend(f"{name} {item}" for name, item in social.items())
    return " ".join(parts).lower()


def suggestion_is_mapped(field: dict, intake: dict) -> bool:
    """True when the chip text is already present in the intake. Nothing is invented."""
    if not is_suggestion_chip(field):
        return False
    name = accessible_name(field).lstrip("+＋").strip()
    name = re.sub(r"^add\s+", "", name, flags=re.IGNORECASE).strip()
    if len(name) < 3:
        return False
    return name.lower() in _intake_text_blob(intake)


def advance_name(field: dict) -> str:
    """Advance button label. Continue to launch schedule matches. A priced or upsell label does not."""
    if not field or is_chrome_control(field) or is_oauth_button(field) or is_newsletter_signup(field) or field.get("disabled"):
        return ""
    token = accessible_name(field).lower()
    if not token or _PAID_BUTTON.search(token) or re.search(r"\bcontinue\s+with\b", token):
        return ""
    plain = " ".join(re.sub(r"[^\w\s]", " ", token).split())
    if re.search(r"\b(?:recommend|upvote|vote)\b", plain):
        return ""
    if is_runway_submit(field) or plain == "submit" or plain.startswith("submit for review") or plain == "list it free":
        if re.search(r"\b(?:fast[- ]track|priority|expedited|instant|standard|paid)\b", plain):
            return ""
        return "submit"
    if token in _ADVANCE_EXACT:
        return token
    for prefix in _ADVANCE_PREFIXES:
        if token.startswith(prefix):
            return prefix
    return ""


def advance_selector(fields: list[dict]) -> str:
    """The advance button in the step footer, then the one in the form."""
    ranked: list[tuple[int, int, str]] = []
    for field in fields:
        if field.get("hidden") or field.get("collapsed"):
            continue
        name = advance_name(field)
        if not name:
            continue
        selector = str(field.get("selector") or "")
        if not selector:
            continue
        place = 0 if field.get("in_footer") else 2 if field.get("in_form") else 4
        prefer = 0 if name.startswith("continue") or name == "save and continue" else 1
        ranked.append((place + prefer, len(ranked), selector))
    if not ranked:
        return ""
    ranked.sort()
    return ranked[0][2]


def is_radio_control(field: dict) -> bool:
    kind = str(field.get("type") or "").lower()
    role = str(field.get("role") or "").lower()
    return kind == "radio" or role == "radio"


def _pricing_value_text(field: dict) -> str:
    parts = [str(field.get("value") or ""), str(field.get("text") or ""), str(field.get("label") or "")]
    for opt in field.get("options") or []:
        if isinstance(opt, dict) and (opt.get("selected") or str(opt.get("value") or "") == str(field.get("value") or "")):
            parts.append(str(opt.get("label") or ""))
            parts.append(str(opt.get("value") or ""))
    return " ".join(parts)


def pricing_already_chosen(field: dict, intake: dict) -> bool:
    """A select, listbox, or combobox whose current value is already the free option."""
    if not product_is_free(intake):
        return False
    tag = str(field.get("tag") or "").lower()
    kind = str(field.get("type") or "").lower()
    role = str(field.get("role") or "").lower()
    if tag != "select" and kind != "select" and role not in {"listbox", "combobox"}:
        return False
    text = _pricing_value_text(field).lower()
    if not re.search(r"\bfree\b", text):
        return False
    if re.search(r"\b(freemium|subscription|one-time|one time)\b", text):
        return False
    return True


def continue_selector(fields: list[dict]) -> str:
    for field in fields:
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label")).lower()
        if is_oauth_button(field):
            continue
        if not any(word in blob for word in ("continue", "next", "submit")):
            continue
        tag = str(field.get("tag") or "").lower()
        kind = str(field.get("type") or "").lower()
        if tag in {"button", "a"} or kind in {"submit", "button"} or str(field.get("role") or "") == "button":
            selector = str(field.get("selector") or "")
            if selector:
                return selector
    return ""


def _auth_blob(field: dict) -> str:
    return " ".join(str(field.get(key) or "") for key in ("text", "label", "href")).lower()


def signup_selector(fields: list[dict]) -> str:
    """A sign-up control outside the header. Prefer a link that keeps next=."""
    ranked: list[tuple[int, str]] = []
    login = ""
    for field in fields:
        if is_oauth_button(field) or field.get("in_header") or field.get("in_nav"):
            continue
        blob = _auth_blob(field)
        selector = str(field.get("selector") or "")
        if not selector:
            continue
        href = str(field.get("href") or "").lower()
        if any(phrase in blob for phrase in _SIGNUP_PHRASES):
            ranked.append((0 if "next=" in href else 1, selector))
        elif (
            not login
            and str(field.get("tag") or "").lower() == "a"
            and (any(phrase in blob for phrase in _LOGIN_PHRASES) or "login" in href or "sign-in" in href)
        ):
            login = selector
    if ranked:
        ranked.sort()
        return ranked[0][1]
    return login


def login_submit_selector(fields: list[dict]) -> str:
    """The submit button in the login form, not a header link or an anchor to /login."""
    for field in fields:
        if field.get("in_header") or field.get("in_nav"):
            continue
        tag = str(field.get("tag") or "").lower()
        href = str(field.get("href") or "").lower()
        if tag == "a" or "/login" in href or href.rstrip("/").endswith("login"):
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label", "value")).lower()
        kind = str(field.get("type") or "").lower()
        if is_oauth_button(field) or not re.search(r"\b(log in|sign in|login)\b", blob):
            continue
        if kind in {"submit", "button"} or tag == "button":
            selector = str(field.get("selector") or "")
            if selector:
                return selector
    return ""


def _field_words(field: dict) -> str:
    return " ".join(str(field.get(key) or "") for key in ("text", "label", "name", "placeholder")).lower()


def _has_name_field(fields: list[dict]) -> bool:
    return any(re.search(r"\b(full name|your name|first name|last name)\b", _field_words(field)) for field in fields)


def _has_login_controls(fields: list[dict]) -> bool:
    for field in fields:
        blob = _field_words(field)
        if "forgot password" in blob or "forgot your password" in blob:
            return True
        if re.search(r"\bsign in\b|\blog in\b", blob) and "sign up" not in blob:
            return True
    return False


def _on_login_url(url: str) -> bool:
    parsed = urlparse(url or "")
    return bool(re.search(r"(?:^|[/?#&._-])(login|sign-?in|signin|auth)(?=$|[/?#=&._-])", f"{parsed.path}?{parsed.query}".lower()))


def signup_form_ready(fields: list[dict], url: str) -> bool:
    """A sign-up form, not a login page that merely links to Sign up."""
    if not any(str(field.get("type") or "").lower() == "password" for field in fields):
        return False
    lowered = (url or "").lower()
    on_signup_url = any(token in lowered for token in ("signup", "sign-up", "/register"))
    on_login_url = _on_login_url(url) and not on_signup_url
    has_name = _has_name_field(fields)
    has_submit = bool(create_account_selector(fields, url))
    if on_login_url:
        return False
    if _has_login_controls(fields) and not has_name and not has_submit and not on_signup_url:
        return False
    return on_signup_url or has_submit or has_name


def create_account_selector(fields: list[dict], url: str = "") -> str:
    """The Create Account submit button, not a header Sign up link."""
    on_signup = any(token in (url or "").lower() for token in ("signup", "sign-up", "/register"))
    ranked: list[tuple[int, str]] = []
    for field in fields:
        if is_oauth_button(field) or field.get("in_header") or field.get("in_nav"):
            continue
        selector = str(field.get("selector") or "")
        if not selector:
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label")).lower()
        tag = str(field.get("tag") or "").lower()
        kind = str(field.get("type") or "").lower()
        href = str(field.get("href") or "").lower()
        if tag == "a" and on_signup and "signup" in href:
            continue
        if "create account" in blob:
            rank = 0
        elif re.search(r"\bregister\b", blob):
            rank = 1
        elif "sign up" in blob or "signup" in blob:
            rank = 2
        else:
            continue
        if kind != "submit" and tag != "button":
            rank += 5
        ranked.append((rank, selector))
    ranked.sort()
    return ranked[0][1] if ranked else ""


def _distinct_urls(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    found: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text and text not in found:
            found.append(text)
    return found


def is_screenshot_field(field: dict) -> bool:
    blob = " ".join(str(field.get(key) or "") for key in ("name", "label", "placeholder", "nearby", "text")).lower()
    return "screenshot" in blob or bool(re.search(r"\bscreens?\b", blob))


def file_source(field: dict, intake: dict) -> str:
    sources = upload_sources(field, intake)
    return sources[0] if sources else ""


def upload_sources(field: dict, intake: dict) -> list[str]:
    """Logo once, or each distinct screenshot. The same path is never returned twice."""
    if str(field.get("type") or "").lower() != "file" and not field.get("chooser"):
        return []
    blob = " ".join(str(field.get(key) or "") for key in ("name", "label", "placeholder", "nearby", "text")).lower()
    shots = _distinct_urls(intake.get("screenshot_urls"))
    logo = str(intake.get("logo_url") or "").strip()
    if is_screenshot_field(field):
        return shots or ([logo] if logo else [])
    if any(token in blob for token in ("logo", "icon", "image", "avatar", "photo")) or field.get("required"):
        return [logo or shots[0]] if (logo or shots) else []
    return []


def upload_basename(source: str) -> str:
    path = urlparse(str(source or "")).path if "://" in str(source or "") else str(source or "")
    return Path(path).name.lower()


def screenshot_target(field: dict, intake: dict) -> int:
    if is_screenshot_field(field):
        return max(len(_distinct_urls(intake.get("screenshot_urls"))), 1)
    return 1


def _named_counter(text: str, word: str) -> int | None:
    if not word:
        return _upload_count({"zone": text or ""})
    found = [int(match.group(1)) for match in re.finditer(rf"\b{word}\w*\s*(?:\([^)]{{0,30}}\))?\s*\((\d+)\s*/\s*\d+\)", text or "", re.IGNORECASE)]
    if not found:
        return None
    return max(found)


def zone_upload_count(field: dict, state: dict | None, visible: str = "") -> int | None:
    """The dropzone counter for this field. A screenshot counter is not applied to the logo."""
    zone = str((state or {}).get("zone") or "")
    local = " ".join(str(field.get(key) or "") for key in ("label", "nearby", "text"))
    if is_screenshot_field(field):
        word = "screenshot"
    elif re.search(r"\blogos?\b", local):
        word = "logo"
    else:
        word = ""
    if not word:
        return _upload_count({"zone": zone or local})
    for text in (zone, local, visible):
        found = _named_counter(text, word)
        if found is not None:
            return found
    return None


_FILENAME = re.compile(r"[\w.-]+\.(?:png|jpe?g|webp|gif)", re.IGNORECASE)


def zone_filenames(state: dict | None) -> list[str]:
    """Filenames in the zone, including a repeated name. Repeats are how a duplicate is found."""
    names = [str(item or "").strip() for item in (state or {}).get("names") or [] if str(item or "").strip()]
    filename = str((state or {}).get("filename") or "").strip()
    if filename:
        names.append(filename)
    if names:
        return names
    return _FILENAME.findall(str((state or {}).get("zone") or ""))


def duplicate_filenames(names: list[str]) -> list[str]:
    """The second copy of a filename. A different name is never a duplicate."""
    seen: set[str] = set()
    found: list[str] = []
    for name in names:
        key = Path(name).stem.lower()
        if not key:
            continue
        if key in seen and name not in found:
            found.append(name)
        seen.add(key)
    return found


def screenshot_minimum(field: dict) -> int:
    """How many screenshots the site requires. The n/5 counter is a maximum."""
    blob = _field_blob(field)
    match = re.search(r"(?:at least|minimum|min\.?)\s+(\d+)\b", blob)
    if match:
        return int(match.group(1))
    if field.get("required") or "*" in str(field.get("label") or ""):
        return 1
    return 0


def _required_control(field: dict) -> bool:
    if is_newsletter_field(field):
        return False
    kind = str(field.get("type") or "").lower()
    if kind in {"submit", "button", "hidden"}:
        return False
    label = str(field.get("label") or "")
    return bool(field.get("required")) or "*" in label


def control_done(field: dict, intake: dict, visible: str = "") -> bool:
    """A required control already holds its value, chip, or counter."""
    if platform_unset(field) and product_is_website(intake):
        return False
    kind = str(field.get("type") or "").lower()
    if kind in {"checkbox", "radio"}:
        return bool(field.get("checked"))
    local = " ".join(str(field.get(key) or "") for key in ("label", "nearby", "text"))
    if is_category_combobox(field) or re.search(r"\bcategor", local):
        count = _named_counter(f"{local} {visible}", "categor")
        if count == 0:
            return False
        if count is not None and count >= 1:
            return True
        if is_category_combobox(field):
            return False
    if kind == "file" or field.get("chooser"):
        count = zone_upload_count(field, {"zone": local}, visible)
        if is_screenshot_field(field):
            if count == 0:
                return False
            if count is None:
                return bool(field.get("filled") or int(field.get("files") or 0) >= 1)
            return count >= screenshot_minimum(field)
        if count is not None:
            return count >= 1
        if "logo" in local.lower() and not field.get("filled") and int(field.get("files") or 0) < 1:
            return False
        return bool(field.get("filled") or int(field.get("files") or 0) >= 1)
    value = _stored_text(field.get("value"))
    need = required_min_length(field)
    if need and len(value) < need:
        return False
    return bool(value)


def _missing_rank(field: dict) -> int:
    blob = _field_blob(field)
    if "description" in blob or re.search(r"\babout\b", blob):
        return 0
    if re.search(r"\bcategor", blob):
        return 1
    if "logo" in blob:
        return 2
    if is_screenshot_field(field):
        return 3
    return 4


def first_missing_field(fields: list[dict], intake: dict, visible: str = "") -> dict | None:
    """The first required control that is empty or still at a zero counter."""
    gaps = []
    for field in fields:
        kind = str(field.get("type") or "").lower()
        watched = _required_control(field) or kind == "file" or field.get("chooser") or is_category_combobox(field)
        if not watched or control_done(field, intake, visible):
            continue
        blob = _field_blob(field)
        if not _required_control(field) and "logo" not in blob and not is_screenshot_field(field) and not re.search(r"\bcategor", blob):
            continue
        gaps.append(field)
    if not gaps:
        return None
    gaps.sort(key=_missing_rank)
    return gaps[0]


def save_draft_selector(fields: list[dict]) -> str:
    for field in fields:
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label")).lower()
        if "save draft" in blob or "save as draft" in blob:
            selector = str(field.get("selector") or "")
            if selector:
                return selector
    return ""


def _control_enabled(field: dict) -> bool:
    if field.get("disabled") or field.get("busy"):
        return False
    if str(field.get("aria_disabled") or "").lower() == "true":
        return False
    if str(field.get("visible") or "yes").lower() in {"false", "no", "0"}:
        return False
    return str(field.get("type") or "").lower() != "hidden"


def _is_text_control(field: dict) -> bool:
    """A visible enabled input or textarea. File inputs and buttons do not count."""
    if not _control_enabled(field):
        return False
    tag = str(field.get("tag") or "").lower()
    kind = str(field.get("type") or "").lower()
    if tag == "textarea" or kind == "textarea":
        return True
    if field.get("contenteditable") or str(field.get("role") or "").lower() == "textbox":
        return True
    if tag == "select":
        return True
    if tag != "input":
        return False
    return kind not in {"submit", "button", "checkbox", "radio", "file", "hidden", "image", "password"}


def _is_file_control(field: dict) -> bool:
    if not _control_enabled(field):
        return False
    return str(field.get("type") or "").lower() == "file" or bool(field.get("chooser"))


def _progress_ready(fields: list[dict]) -> bool:
    for field in fields:
        if not _control_enabled(field):
            continue
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label")).lower()
        if not any(phrase in blob for phrase in ("continue", "next", "submit", "save draft")):
            continue
        tag = str(field.get("tag") or "").lower()
        kind = str(field.get("type") or "").lower()
        if tag in {"button", "a"} or kind in {"submit", "button"} or str(field.get("role") or "") == "button":
            if field.get("selector"):
                return True
    return False


def _looks_like_login_url(url: str) -> bool:
    parsed = urlparse(url or "")
    blob = f"{parsed.path}?{parsed.query}".lower()
    if any(token in blob for token in ("signup", "sign-up", "register")):
        return False
    return bool(re.search(r"(?:^|[/?#&._-])(login|sign-?in|signin|auth)(?=$|[/?#=&._-])", blob))


def session_state(fields: list[dict], visible: str, url: str = "") -> str:
    """Signed-out or unloaded session: login redirect, avatar placeholder, or a sign-in link."""
    if _looks_like_login_url(url):
        return "redirected to login"
    for field in fields:
        blob = " ".join(str(field.get(key) or "") for key in ("text", "label", "aria_label", "href")).lower()
        text = str(field.get("text") or "").strip()
        if text == "?" and (field.get("in_header") or field.get("avatar") or "avatar" in blob):
            return "avatar placeholder"
        if field.get("avatar") and text in {"?", ""}:
            return "avatar placeholder"
        tag = str(field.get("tag") or "").lower()
        href = str(field.get("href") or "").lower()
        if tag == "a" and (re.search(r"\b(sign in|log in)\b", blob) or "/login" in href or "sign-in" in href):
            return "sign in link"
    if re.search(r"avatar[^\n]{0,40}\?", visible or "", re.IGNORECASE):
        return "avatar placeholder"
    return "loaded"


def form_is_shell(fields: list[dict], visible: str = "", url: str = "") -> bool:
    """The header rendered and the form body is still a placeholder."""
    textish = any(_is_text_control(field) for field in fields)
    state = session_state(fields, visible, url)
    if state == "redirected to login":
        return True
    if state in {"avatar placeholder", "sign in link"} and not textish:
        return True
    if not textish and any(field.get("busy") or field.get("disabled") for field in fields):
        return True
    if not textish and re.search(r"\b(loading|skeleton)\b", visible or "", re.IGNORECASE):
        return True
    if not textish and re.search(r"opening your session", visible or "", re.IGNORECASE):
        return True
    return False


def form_step_ready(fields: list[dict], visible: str = "", url: str = "") -> bool:
    """True when this step can be filled.

    A loading shell needs a visible enabled text control and Continue, Next, or Submit.
    File inputs inside that shell do not make it ready. A normal page with a text
    field or a plain file field is ready.
    """
    if form_is_shell(fields, visible, url):
        return any(_is_text_control(field) for field in fields) and _progress_ready(fields)
    if any(_is_text_control(field) for field in fields):
        return True
    if any(_is_file_control(field) for field in fields):
        return True
    return False


def labeled_optional(field: dict) -> bool:
    """The label or name says optional, and the control is not marked required."""
    if field.get("required") or "*" in str(field.get("label") or ""):
        return False
    blob = " ".join(str(field.get(key) or "") for key in ("label", "name")).lower()
    return bool(re.search(r"\boptional\b", blob))


def _field_satisfied(field: dict, intake: dict, visible: str) -> bool:
    """Filled, already correct, or optional with nothing in the intake."""
    if is_archive_search(field):
        return True
    if control_done(field, intake, visible):
        return True
    if _required_control(field):
        return False
    if labeled_optional(field):
        return True
    kind = str(field.get("type") or "").lower()
    if kind == "file" or field.get("chooser"):
        if is_screenshot_field(field):
            return screenshot_minimum(field) == 0 and not upload_sources(field, intake)
        return not upload_sources(field, intake)
    if is_list_field(field):
        return not list_field_values(field, intake)
    if is_deal_field(field):
        return True
    return value_for_field(field, intake) == ""


_PLACEHOLDER_WORD = {"choose", "select", "please", "none", "na", "n"}


def _placeholder_choice(text: str) -> bool:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return not words or all(word in _PLACEHOLDER_WORD for word in words)


def unset_category_name(fields: list[dict]) -> str:
    """The label of a category control that still has no real selection."""
    for field in fields or []:
        blob = " ".join(str(field.get(key) or "") for key in ("label", "name", "text")).lower()
        if "subcategor" in blob or "podkat" in blob or "categor" not in blob:
            continue
        tag = str(field.get("tag") or "").lower()
        role = str(field.get("role") or "").lower()
        if tag not in {"select", "input"} and role not in {"combobox", "listbox"}:
            continue
        options = [opt for opt in field.get("options") or [] if isinstance(opt, dict)]
        joined = " ".join(
            " ".join(str(opt.get("label") or opt.get("value") or "").split()) for opt in options
        ).strip()
        value = " ".join(str(field.get("value") or "").split())
        selected = [opt for opt in options if opt.get("selected")]
        chosen = False
        if selected:
            opt_value = " ".join(str(selected[0].get("value") or "").split())
            opt_label = " ".join(str(selected[0].get("label") or "").split())
            chosen = bool(opt_value) and not _placeholder_choice(opt_label) and not _placeholder_choice(opt_value)
        elif value and not (len(options) > 1 and value == joined) and not _placeholder_choice(value):
            chosen = True
        if chosen:
            continue
        name = " ".join(str(field.get("label") or "Category").split())
        return name or "Category"
    return ""


def empty_required_names(fields: list[dict], intake: dict, visible: str = "") -> list[str]:
    """Names of required controls that are still empty."""
    names: list[str] = []
    for field in fields:
        if not _required_control(field) or control_done(field, intake, visible):
            continue
        name = listing_field_name(field) or str(field.get("label") or field.get("name") or "field").strip()
        name = " ".join(name.split())[:80]
        if name and name not in names:
            names.append(name)
    return names


def step_is_complete(fields: list[dict], intake: dict, visible: str = "") -> bool:
    """Every field is filled, already correct, or optional with no intake value."""
    controls = []
    for field in fields:
        kind = str(field.get("type") or "").lower()
        tag = str(field.get("tag") or "").lower()
        if kind in {"submit", "button", "hidden"} or (tag == "button" and kind != "file") or is_archive_search(field):
            continue
        controls.append(field)
    if not controls:
        return False
    return all(_field_satisfied(field, intake, visible) for field in controls)


_WEEK_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


def _week_rank(text: str) -> tuple[int, int, int]:
    match = re.search(
        r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s+(\d{1,2}))?,?\s*(\d{4})\b",
        text or "",
        re.IGNORECASE,
    )
    if match:
        day = int(match.group(2) or 1)
        return (int(match.group(3)), _WEEK_MONTHS[match.group(1).lower()[:3]], day)
    match = re.search(
        r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b",
        text or "",
        re.IGNORECASE,
    )
    if not match:
        return (9999, 99, 99)
    return (9999, _WEEK_MONTHS[match.group(1).lower()[:3]], int(match.group(2)))


_FREE_CLOSED = (
    (re.compile(r"next free week\s*:\s*none|no free (?:launch )?weeks?(?:\s+open)?", re.IGNORECASE), "no free launch week open"),
    (re.compile(r"every free week|free slots booked|free weeks?(?:\s+\w+){0,6}\s+booked|\d+\s+of\s+\d+\s+free slots booked", re.IGNORECASE), "every free slot booked"),
    (re.compile(r"free queue (?:is )?closed", re.IGNORECASE), "free queue closed"),
    (re.compile(r"free listing requires (?:payment|a badge|badge|a reciprocal|reciprocal)", re.IGNORECASE), "free listing requires payment"),
)
_TOTAL_TODAY = re.compile(r"total today[^$\n]{0,24}\$\s*([0-9]+(?:\.[0-9]{1,2})?)", re.IGNORECASE)


def pay_button_label(fields: list[dict] | None) -> str:
    """A Pay or go-live label. That button is a stop, not a submit."""
    for field in fields or []:
        label = accessible_name(field)
        if re.search(r"\bpay\b", label, re.IGNORECASE) or re.search(r"\$\s*[1-9]", label) and re.search(r"go live", label, re.IGNORECASE):
            return " ".join(label.split())[:180]
    return ""


def total_today_amount(text: str) -> str:
    """A total-today price above zero, or empty."""
    match = _TOTAL_TODAY.search(text or "")
    if not match:
        return ""
    try:
        amount = float(match.group(1))
    except ValueError:
        return ""
    if amount <= 0:
        return ""
    return match.group(1)


def free_closed_reason(visible: str, fields: list[dict] | None = None) -> str:
    """Why this page cannot take a free submission. Empty when a free path is still open."""
    summary = ""
    quote = ""
    for line in re.split(r"[\n]+", visible or ""):
        cleaned = " ".join(line.split())
        if not cleaned:
            continue
        for pattern, label in _FREE_CLOSED:
            if pattern.search(cleaned):
                summary = label
                quote = cleaned[:180]
                break
        if summary:
            break
    pay = pay_button_label(fields)
    total = total_today_amount(visible or "")
    if not summary and (pay or total) and re.search(r"\b(launch|schedule|pricing|plan)\b", visible or "", re.IGNORECASE):
        if not re.search(r"\b(community|\$\s*0(?:\.00)?)\b", visible or "", re.IGNORECASE):
            summary = "no free launch week open"
            quote = pay or f"total today ${total}"
    if not summary:
        return ""
    if quote and quote.lower() not in summary.lower():
        return f"{summary}. {quote}"[:300]
    return summary


def earliest_free_launch_week(fields: list[dict], visible: str) -> str:
    """The earliest free launch week, `paid only` when every week is paid, or empty."""
    if not re.search(r"\b(launch|schedule|week)\b", visible or "", re.IGNORECASE):
        return ""
    free: list[dict] = []
    paid: list[dict] = []
    for field in fields:
        kind = str(field.get("type") or "").lower()
        tag = str(field.get("tag") or "").lower()
        if kind not in {"radio", "button", "checkbox"} and tag not in {"button", "a"}:
            continue
        if _listing_action(field):
            continue
        text = _launch_text(field)
        if not re.search(r"\b(week|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", text, re.IGNORECASE):
            continue
        if _launch_is_paid(text):
            paid.append(field)
        else:
            free.append(field)
    if not free and paid:
        return "paid only"
    if not free:
        return ""
    free.sort(key=lambda field: _week_rank(_launch_text(field)))
    chosen = next((field for field in free if not field.get("checked")), None)
    if chosen is None:
        return ""
    return str(chosen.get("selector") or "")


_WIZARD_STEP = re.compile(r"\bstep\s+(\d+)\s+of\s+(\d+)\b", re.IGNORECASE)
WIZARD_BASE_SECONDS = 300
WIZARD_STEP_SECONDS = 180
WIZARD_CAP_SECONDS = 900


_PANEL_TITLES = (
    (1, re.compile(r"\bproduct info\b", re.IGNORECASE)),
    (2, re.compile(r"\bclassification\s*(?:&|and)\s*discovery\b", re.IGNORECASE)),
    (3, re.compile(r"\bstory,?\s*links\s*(?:&|and)\s*faq\b", re.IGNORECASE)),
    (4, re.compile(r"\blaunch schedule\b", re.IGNORECASE)),
)


def heading_step(text: str) -> int:
    """Map an active panel title to its wizard step. Other text stays 0."""
    blob = text or ""
    for number, pattern in _PANEL_TITLES:
        if pattern.search(blob):
            return number
    return 0


def progress_step(text: str, total: int) -> int:
    """Map a progress percent onto a step when the wizard length is known."""
    match = re.search(r"(\d{1,3})\s*%", text or "")
    if not match or total < 1:
        return 0
    percent = int(match.group(1))
    if percent <= 0 or percent > 100:
        return 0
    return max(1, min(total, round(percent / 100 * total)))


def majority_step(signals: dict | None, cached: int = 0) -> dict:
    """Pick the wizard step from the panel, its heading, progress, and the current sidebar item."""
    signals = signals or {}
    votes: list[tuple[str, int]] = []
    total = 0
    panel = str(signals.get("panel_step") or "")
    found = wizard_steps(panel)
    if found:
        votes.append(("panel_step", found[0]))
        total = found[1]
    heading = str(signals.get("panel_heading") or "")
    heading_number = heading_step(heading) or (heading_step(panel) if not found else 0)
    if heading_number:
        votes.append(("panel_heading", heading_number))
    sidebar = str(signals.get("sidebar_current") or "")
    sidebar_found = wizard_steps(sidebar)
    sidebar_number = sidebar_found[0] if sidebar_found else heading_step(sidebar)
    if not sidebar_number:
        numbered = re.match(r"^\s*(\d+)\b", sidebar.strip())
        if numbered:
            sidebar_number = int(numbered.group(1))
    if sidebar_number:
        votes.append(("sidebar", sidebar_number))
    if not total and votes:
        total = 4
    progress = progress_step(str(signals.get("progress") or ""), total or 4)
    if progress and (votes or re.search(r"\bstep\b", str(signals.get("progress") or ""), re.IGNORECASE)):
        votes.append(("progress", progress))
    if not votes:
        return {"step": 0, "total": 0, "votes": {}, "mismatch": False}
    counts: dict[int, int] = {}
    for _name, step in votes:
        counts[step] = counts.get(step, 0) + 1
    best = max(counts.values())
    winners = [step for step, count in counts.items() if count == best]
    chosen = winners[0]
    if len(winners) > 1:
        for name in ("panel_step", "panel_heading", "sidebar", "progress"):
            for vote_name, step in votes:
                if vote_name == name and step in winners:
                    chosen = step
                    break
            else:
                continue
            break
    counts_list = sorted(counts.values())
    split = len(counts) == 2 and counts_list == [2, 2]
    return {
        "step": chosen,
        "total": total or 4,
        "votes": {name: step for name, step in votes},
        "mismatch": bool(cached and chosen and cached != chosen),
        "split": split,
    }


def mismatch_should_log(previous: int, chosen: int, votes: dict | None) -> bool:
    """A mismatch row is a backward step change or a 2-2 split. A forward step is quiet."""
    counts: dict[int, int] = {}
    for step in (votes or {}).values():
        counts[int(step)] = counts.get(int(step), 0) + 1
    split = len(counts) == 2 and sorted(counts.values()) == [2, 2]
    return split or bool(previous and chosen and chosen < previous)


_SITE_ERROR = re.compile(r"failed to fetch|something went wrong|network error|\btry again\b", re.IGNORECASE)
_SECRET_TEXT = re.compile(r"(?i)\b(bearer|token|cookie|authorization|set-cookie)\b\s*[:=]?\s*\S+")


def site_error_line(text: str) -> str:
    """The visible banner line for a fetch or network failure."""
    for line in re.split(r"[\n.]+", text or ""):
        cleaned = " ".join(line.split())
        if _SITE_ERROR.search(cleaned):
            return cleaned[:180]
    return ""


def is_network_error(text: str) -> bool:
    return bool(_SITE_ERROR.search(text or ""))


_TAKEN_LINE = re.compile(r"already taken|taken by another", re.IGNORECASE)
_TAKEN_NAME = re.compile(
    r"(?:slug|product name|listing name).{0,48}already exists|already exists.{0,48}(?:slug|product name|listing name)",
    re.IGNORECASE,
)
_VALIDATION_LINE = re.compile(
    r"already taken|already exists|already in use|is invalid|is required|must be|too short|please enter|taken by another|pick a categor|select a categor|please (?:pick|select|choose)|please go back|at least one subcategory|choose at least one platform|at least one platform|has not been added to any",
    re.IGNORECASE,
)
_OUR_DRAFT = re.compile(
    r"launch pending|hasn.?t finished launch setup|has not finished launch setup|complete launch|finish launch setup|continue setup|your draft|my products|\bdrafts\b",
    re.IGNORECASE,
)
_RESUME_RANK = (
    "complete launch",
    "finish launch setup",
    "continue setup",
    "finish setup",
    "continue launch",
    "edit",
)


_SIDEBAR_NOTE = re.compile(
    r"\b(?:before you submit|submission is free|the site must be in english|one site can be added to many subcategor)\b",
    re.IGNORECASE,
)


def validation_line(text: str) -> str:
    """A short visible validation line, such as a slug that is already taken."""
    if re.search(r"choose at least one platform", text or "", re.IGNORECASE):
        return "Choose at least one platform"
    for line in re.split(r"[\n]+|(?<=[.?!])\s+", text or ""):
        cleaned = " ".join(line.split())
        if not cleaned or _SIDEBAR_NOTE.search(cleaned) or placeholder_choice_line(cleaned):
            continue
        if _VALIDATION_LINE.search(cleaned):
            return cleaned[:180]
    return ""


def taken_conflict_line(text: str) -> str:
    """The visible line that says this slug or product name is already used."""
    for line in re.split(r"[\n]+", text or ""):
        cleaned = " ".join(line.split())
        if _TAKEN_LINE.search(cleaned) or _TAKEN_NAME.search(cleaned):
            return cleaned[:180]
    return ""


_NOT_FOUND = re.compile(r"product not found", re.IGNORECASE)
_SLUG_VALUE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _text_input(field: dict) -> bool:
    """An input or textarea. Links and buttons are not slug fields."""
    tag = str(field.get("tag") or "").lower()
    role = str(field.get("role") or "").lower()
    kind = str(field.get("type") or "").lower()
    if tag in {"a", "button", "link"} or role in {"link", "button"}:
        return False
    if kind in {"button", "submit", "checkbox", "radio", "file", "hidden", "password"}:
        return False
    return tag in {"input", "textarea"} or role == "textbox" or kind in {"text", "url", "search"}


def _slug_field_blob(field: dict) -> str:
    return " ".join(str(field.get(key) or "") for key in ("label", "name", "placeholder", "accessible_name")).lower()


def slug_from_input(fields: list[dict] | None) -> str:
    """The Product page URL input's value. Page text and links are ignored."""
    ranked: list[tuple[int, str]] = []
    for field in fields or []:
        if not _text_input(field):
            continue
        blob = _slug_field_blob(field)
        if "slug checker" in blob:
            continue
        value = " ".join(str(field.get("value") or "").split()).lower()
        if not value or " " in value or not _SLUG_VALUE.fullmatch(value):
            continue
        if "product page url" in blob:
            ranked.append((0, value))
        elif re.search(r"\bslug\b", blob):
            ranked.append((1, value))
    if not ranked:
        return ""
    ranked.sort()
    return ranked[0][1]


def slug_from_product_name(name: str) -> str:
    """Intake product name, lowercased, with non-alphanumerics removed."""
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def slug_source(fields: list[dict] | None, product_name: str = "") -> tuple[str, str]:
    """`(slug, source)` from the input value, or from the intake product name."""
    found = slug_from_input(fields)
    if found:
        return found, "field"
    derived = slug_from_product_name(product_name)
    if derived:
        return derived, "intake"
    return "", ""


def conflict_slug(text: str, fields: list[dict] | None = None, product_name: str = "") -> str:
    """The slug input's value, or the intake product name. `text` is ignored."""
    del text
    slug, _source = slug_source(fields, product_name)
    return slug


def page_heading(text: str) -> str:
    """The first lines of a page, where the title or heading is shown."""
    lines = [" ".join(line.split()) for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return " ".join((text or "").split())[:240]
    return " ".join(lines[:2])[:240]


def product_page_status(text: str, product_name: str = "") -> str:
    """`missing` when this is not the product, `draft` for our pending listing, `other` for a public one."""
    body = text or ""
    if _NOT_FOUND.search(body[:500]):
        return "missing"
    name = " ".join((product_name or "").split())
    heading = page_heading(body)
    if name and name.lower() not in heading.lower():
        return "missing"
    if _OUR_DRAFT.search(body) or (name and re.search(r"\bdrafts\b|my products", body, re.IGNORECASE) and name.lower() in body.lower()):
        return "draft"
    if len(" ".join(body.split())) > 20:
        return "other"
    return ""


def dashboard_lists(text: str, product_name: str) -> bool:
    """True when a drafts or my-products list on the page names this product."""
    name = " ".join((product_name or "").split())
    if not name or name.lower() not in (text or "").lower():
        return False
    return bool(re.search(r"\bdrafts\b|my products", text or "", re.IGNORECASE))


def resume_landed(opened: str, landed: str) -> bool:
    """True when /products/<slug> redirected onto the same site's submit wizard."""
    opened_parts = urlparse(opened or "")
    landed_parts = urlparse(landed or "")
    if not landed_parts.hostname or landed_parts.hostname != opened_parts.hostname:
        return False
    opened_path = (opened_parts.path or "").rstrip("/").lower()
    landed_path = (landed_parts.path or "").rstrip("/").lower()
    if not landed_path or landed_path == opened_path or "/products/" in landed_path:
        return False
    return landed_path == "/submit" or landed_path.startswith("/submit/")


def schedule_form_ready(fields: list[dict], visible: str = "", url: str = "") -> bool:
    """The launch schedule form is on screen. A loading skeleton is not ready."""
    if form_is_shell(fields, visible, url):
        return False
    if re.search(r"\b(loading|skeleton)\b", visible or "", re.IGNORECASE):
        return False
    if re.search(r"\blaunch schedule\b|\bstep\s+4\s+of\s+\d+\b", visible or "", re.IGNORECASE):
        return True
    return form_step_ready(fields, visible, url)


def product_page_url(current: str, slug: str) -> str:
    """The public product URL on the same host as the form."""
    parsed = urlparse(current or "")
    host = parsed.hostname or "www.founder.best"
    scheme = parsed.scheme or "https"
    return f"{scheme}://{host}/products/{slug}"


def draft_ownership(text: str, product_name: str = "") -> str:
    """`draft` when the page is our unfinished listing, `other` when it is someone else's."""
    status = product_page_status(text, product_name)
    if status == "missing":
        return ""
    return status


def resume_selector(fields: list[dict], *, allow_edit: bool = True) -> str:
    """The owner control that opens launch setup. A priced plan is not one."""
    ranked: list[tuple[int, str]] = []
    for field in fields or []:
        label = " ".join(str(field.get(key) or "") for key in ("text", "label", "accessible_name")).lower()
        if re.search(r"premium|featured|upgrade|\$\s*\d", label):
            continue
        for index, phrase in enumerate(_RESUME_RANK):
            if phrase == "edit" and not allow_edit:
                continue
            if phrase in label:
                selector = str(field.get("selector") or "")
                if selector:
                    ranked.append((index, selector))
                break
    if not ranked:
        return ""
    ranked.sort()
    return ranked[0][1]


def should_record_response(method: str, url: str, status: int, page_url: str) -> bool:
    """Failures, plus same-site POST and PUT results. Cross-site successes stay out."""
    if status >= 400:
        return True
    if (method or "").upper() not in {"POST", "PUT"}:
        return False
    page_host = urlparse(page_url or "").hostname or ""
    host = urlparse(url or "").hostname or ""
    return bool(page_host and host and page_host == host)


def public_network_event(method: str, url: str, status: int | str = "", failure: str = "") -> dict:
    """Host and path only. Query strings, headers, cookies, and bodies stay out."""
    parsed = urlparse(url or "")
    failure_text = _SECRET_TEXT.sub(r"\1", " ".join(str(failure or "").split()))[:180]
    if isinstance(status, int):
        status_text: int | str = status
    else:
        status_text = _SECRET_TEXT.sub(r"\1", " ".join(str(status or "").split()))[:80]
    return {
        "method": str(method or "").upper()[:12],
        "host": parsed.hostname or "",
        "path": parsed.path or "",
        "status": status_text,
        "failure": failure_text,
    }


def wizard_steps(text: str) -> tuple[int, int] | None:
    match = _WIZARD_STEP.search(text or "")
    if not match:
        return None
    current, total = int(match.group(1)), int(match.group(2))
    if total < 1 or current < 1 or current > total:
        return None
    return current, total


def wizard_budget_seconds(total_steps: int, base: float = WIZARD_BASE_SECONDS) -> float:
    extra = max(0, int(total_steps) - 1)
    return min(float(WIZARD_CAP_SECONDS), float(base) + WIZARD_STEP_SECONDS * extra)


_LAUNCH_PAGE = re.compile(r"\b(launch|schedule)\b", re.IGNORECASE)
_FREE_LAUNCH = re.compile(r"\b(free|queue|community|standard)\b", re.IGNORECASE)
_PAID_LAUNCH = re.compile(r"\b(instant|featured|boost|premium|priority|expedite|fast[- ]track|paid)\b", re.IGNORECASE)


def _launch_text(field: dict) -> str:
    return " ".join(str(field.get(key) or "") for key in ("label", "text", "nearby", "value"))


def product_is_free(intake: dict) -> bool:
    """True when the intake price is free and does not also name a paid plan."""
    text = str(intake.get("pricing_summary") or "").strip().lower()
    if not text or not re.search(r"\bfree\b", text):
        return False
    if re.search(r"[$€£]\s*[1-9]|\b(?:paid|premium|month|year)\b", text):
        return False
    return True


def list_field_values(field: dict, intake: dict) -> list[str]:
    """Intake lists for a chip or free-text field. Empty when the intake has nothing."""
    if is_social_field(field):
        return []
    blob = _field_blob(field)
    if "platform" in blob:
        return _as_list(intake.get("platforms"))
    if re.search(r"\buse cases?\b", blob):
        return _as_list(intake.get("use_cases"))
    if "audience" in blob:
        return _as_list(intake.get("target_audience"))
    if "alternative" in blob:
        return _as_list(intake.get("alternatives"))
    if re.search(r"\btags?\b", blob):
        return _as_list(intake.get("tags"))
    return []


def is_list_field(field: dict) -> bool:
    if is_social_field(field):
        return False
    blob = _field_blob(field)
    return bool(re.search(r"\b(use cases?|target audience|audiences?|alternatives?|platforms?|tags?)\b", blob))


def free_pricing_selector(fields: list[dict], intake: dict) -> str:
    """The Free pricing control, and only when the intake says the product is free."""
    if not product_is_free(intake):
        return ""
    for field in fields:
        if pricing_already_chosen(field, intake) or not is_radio_control(field):
            continue
        text = " ".join(str(field.get(key) or "") for key in ("label", "text"))
        if re.search(r"\b(freemium|subscription|one-time|one time)\b", text, re.I):
            continue
        if not re.search(r"\bfree\b", text, re.I):
            continue
        if re.search(r"\b(paid|premium|pro|boost|featured)\b", text, re.I):
            continue
        if field.get("checked"):
            continue
        selector = str(field.get("selector") or "")
        if selector:
            return selector
    return ""


def _launch_is_paid(text: str) -> bool:
    """Standard and any priced plan are paid. Free and queue stay free."""
    if re.search(r"[$€£]\s*\d", text or ""):
        return True
    if re.search(r"\bstandard\b", text or "", re.IGNORECASE):
        return True
    return bool(_PAID_LAUNCH.search(text or ""))


def _listing_action(field: dict) -> bool:
    """A Recommend, upvote, or vote control on another listing is not the form submit."""
    plain = " ".join(re.sub(r"[^\w\s]", " ", accessible_name(field)).split()).lower()
    return bool(re.search(r"\b(?:recommend|upvote|vote)\b", plain))


def _launch_control(field: dict) -> bool:
    """A radio, checkbox, or button in the form, footer, or main panel. An anchor to another page is not one."""
    tag = str(field.get("tag") or "").lower()
    kind = str(field.get("type") or "").lower()
    if tag == "a" or str(field.get("href") or "").strip():
        return False
    if field.get("in_header") or field.get("in_nav"):
        return False
    if _listing_action(field):
        return False
    if kind not in {"radio", "checkbox", "button"} and tag != "button":
        return False
    return True


def launch_decision(fields: list[dict], visible: str) -> str:
    """A free launch selector, `paid only`, or empty when this is not that step."""
    if not _LAUNCH_PAGE.search(visible or ""):
        return ""
    options = []
    for field in fields:
        if not _launch_control(field):
            continue
        text = _launch_text(field)
        if not text.strip():
            continue
        if _launch_is_paid(text) or (_FREE_LAUNCH.search(text) and not _launch_is_paid(text)):
            options.append(field)
    if not options:
        return ""
    free = [field for field in options if not _launch_is_paid(_launch_text(field)) and _FREE_LAUNCH.search(_launch_text(field))]
    if not free:
        return "paid only"
    chosen = next((field for field in free if not field.get("checked")), free[0])
    if chosen.get("checked"):
        return ""
    return str(chosen.get("selector") or "")


def is_subcategory_field(field: dict) -> bool:
    blob = " ".join(str(field.get(key) or "") for key in ("label", "name", "selector", "id")).lower()
    return "subcategor" in blob or "podkat" in blob


def _intake_words(intake: dict) -> set[str]:
    phrases = _as_list((intake or {}).get("tags")) + _as_list((intake or {}).get("category")) + _as_list((intake or {}).get("categories"))
    words: set[str] = set()
    for phrase in phrases:
        words.update(word for word in re.findall(r"[a-z0-9]+", phrase.lower()) if len(word) >= 3)
    return words


def subcategory_match(field: dict, intake: dict) -> str:
    """The subcategory whose words are all in the intake. A shared substring is not a match."""
    intake_words = _intake_words(intake)
    best = ""
    score = 0
    for label in _choice_labels(field):
        words = [word for word in re.findall(r"[a-z0-9]+", label.lower()) if len(word) >= 3]
        if not words or any(word not in intake_words for word in words):
            continue
        if len(words) > score:
            score = len(words)
            best = label
    return best


def selected_option_label(field: dict) -> str:
    """The selected option's label. Its value may be a number such as 32."""
    value = " ".join(str(field.get("value") or "").split())
    for opt in field.get("options") or []:
        if isinstance(opt, dict):
            label = " ".join(str(opt.get("label") or "").split())
            opt_value = " ".join(str(opt.get("value") or "").split())
            marked = bool(opt.get("selected"))
        else:
            label = " ".join(str(opt).split())
            opt_value = label
            marked = False
        if not label:
            label = opt_value
        if marked or (value and value in {label, opt_value}):
            if label:
                return label
    return ""


def _subcategory_confirmation_chip(field: dict, fields: list[dict]) -> bool:
    """A chip that shows the subcategory already chosen. Clicking it can remove it."""
    if not field.get("chip"):
        return False
    select = next((item for item in fields or [] if is_subcategory_field(item)), None)
    if not select:
        return False
    chosen = selected_option_label(select).lower()
    if not chosen:
        return False
    name = _category_choice_name(field).lower()
    return bool(name) and (name == chosen or chosen in name)


def _added_subcategory_text(visible: str) -> str:
    """The name after 'will be added to:'. Empty for the no-subcategory placeholder."""
    match = re.search(r"will be added to:\s*([^\n]+)", visible or "", re.IGNORECASE)
    if not match:
        return ""
    rest = " ".join(match.group(1).split()).strip(" .")
    if re.search(r"no subcategory", rest, re.IGNORECASE):
        return ""
    return rest


def subcategory_chip_present(fields: list[dict], visible: str) -> bool:
    """A chosen subcategory. The placeholders 'No subcategory chosen yet' and 'No subcategory yet' are not one."""
    if _added_subcategory_text(visible):
        return True
    if re.search(r"no subcategory chosen yet", visible or "", re.IGNORECASE):
        return False
    if any(field.get("chip") for field in fields or []):
        return True
    if re.search(r"no subcategory", visible or "", re.IGNORECASE):
        return False
    return any(
        re.fullmatch(r"remove", " ".join(str(field.get(key) or "") for key in ("label", "text", "accessible_name")).strip(), re.IGNORECASE)
        for field in fields or []
    )


def subcategory_hold(fields: list[dict], intake: dict, visible: str) -> str:
    """`wait` while a subcategory is still disabled or unchosen, `none` when no option matches, else empty."""
    select = next((field for field in fields or [] if is_subcategory_field(field)), None)
    if not select or subcategory_chip_present(fields, visible):
        return ""
    if select.get("disabled"):
        return "wait"
    if subcategory_match(select, intake):
        return "wait"
    return "none"


def remove_control(fields: list[dict], filename: str) -> str:
    stem = Path(str(filename or "")).stem.lower()
    if not stem:
        return ""
    for field in fields:
        blob = " ".join(str(field.get(key) or "") for key in ("label", "text", "nearby")).lower()
        if stem not in blob:
            continue
        if not re.search(r"\b(remove|delete|clear)\b|×|✕", blob):
            continue
        selector = str(field.get("selector") or "")
        if selector:
            return selector
    return ""


PROOF_TEXT_CAP = 12000


def proof_field_lines(fields: list[dict], text: str) -> list[str]:
    """Label/value pairs, counters, and chips. These are kept ahead of page prose."""
    lines: list[str] = []
    for field in fields:
        kind = str(field.get("type") or "").lower()
        if kind in {"submit", "button", "password", "hidden"}:
            continue
        name = listing_field_name(field) or str(field.get("label") or field.get("name") or field.get("text") or "").strip()
        if kind in {"checkbox", "radio"}:
            state = "checked" if field.get("checked") else "unchecked"
            if name:
                line = f"{name}={state}"
                if line not in lines:
                    lines.append(line)
            continue
        value = str(field.get("value") or "").strip()
        if name and value:
            line = f"{name}={value}"
            if line not in lines:
                lines.append(line)
    for match in re.finditer(r"\b[A-Za-z][A-Za-z ]{0,40}\(\d+\s*/\s*\d+\)", text or ""):
        line = " ".join(match.group(0).split())
        if line not in lines:
            lines.append(line)
    for chip in re.findall(r"""data-chip(?:="[^"]*")?[^>]*>([^<]+)""", text or "", re.IGNORECASE):
        clean = " ".join(chip.split())
        line = f"chip={clean}"
        if clean and line not in lines:
            lines.append(line)
    return lines


def build_proof(visible: str, html: str, fields: list[dict], cap: int = PROOF_TEXT_CAP) -> str:
    lines = proof_field_lines(fields, f"{visible or ''}\n{html or ''}")
    header = "\n".join(lines)
    body = visible or ""
    if header and body:
        combined = header + "\n" + body
    else:
        combined = header or body
    if len(combined) <= cap:
        return combined
    if not header:
        return combined[:cap]
    room = max(0, cap - len(header) - 1)
    return (header + "\n" + body[:room]).strip()


def public_fields(fields: list[dict]) -> list[dict]:
    shown = []
    for field in fields:
        item = dict(field)
        if str(item.get("type") or "").lower() == "password":
            item.pop("value", None)
            item["note"] = "password field filled by the runner"
        shown.append(item)
    return shown


def public_history(history: list[dict]) -> list[dict]:
    shown = []
    for item in history[-8:]:
        row = {"action": item.get("action") or "", "selector": item.get("selector") or ""}
        if item.get("type") != "password":
            row["value"] = item.get("value") or ""
        shown.append(row)
    return shown


def new_password() -> str:
    return secrets.token_urlsafe(18)


def write_credential(path: Path, domain: str, email: str, password: str, *, confirmed: bool | None = None) -> None:
    """Append one JSON line. The file is mode 600 and is the only place the password is stored.

    Lines without `confirmed` stay valid. An unconfirmed attempt sets `confirmed` to false.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch()
    os.chmod(path, 0o600)
    record = {
        "domain": domain,
        "email": email,
        "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "password": password,
    }
    if confirmed is not None:
        record["confirmed"] = bool(confirmed)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    os.chmod(path, 0o600)


def _credential_confirmed(record: dict) -> bool:
    if "confirmed" not in record:
        return True
    return bool(record.get("confirmed"))


def read_credential(path: Path | None, domain: str) -> str:
    """The newest confirmed password for this domain. Unconfirmed attempts are skipped."""
    if path is None or not path.is_file():
        return ""
    found = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(record.get("domain") or "") != domain:
            continue
        if not _credential_confirmed(record):
            continue
        found = str(record.get("password") or "")
    return found


def human_state(
    directory: dict,
    url: str,
    blocker: str,
    filled: list[dict],
    steps: list[dict] | None = None,
    fields: list[dict] | None = None,
) -> dict:
    safe = []
    for item in filled:
        if item.get("secret"):
            safe.append({"selector": item.get("selector") or "", "secret": True})
        else:
            safe.append({"selector": item.get("selector") or "", "value": item.get("value") or ""})
    scanned = []
    for field in fields or []:
        scanned.append(
            {
                "selector": str(field.get("selector") or ""),
                "type": str(field.get("type") or ""),
                "label": str(field.get("label") or field.get("text") or field.get("accessible_name") or ""),
                "disabled": bool(field.get("disabled")),
            }
        )
    return {
        "directory": directory.get("name") or directory.get("domain") or "",
        "domain": directory.get("domain") or "",
        "submit_url": directory.get("submit_url") or "",
        "url": url,
        "blocker": blocker,
        "filled": safe,
        "steps": steps or [],
        "fields": scanned,
    }


def save_human_state(folder: Path, state: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", (state.get("directory") or "directory").lower()).strip("-")[:60] or "directory"
    path = folder / f"{slug}.json"
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return path


def restore_human_state(page, state: dict) -> None:
    page.goto(state.get("url") or state.get("submit_url") or "")
    for item in state.get("filled") or []:
        if item.get("secret") or not item.get("selector") or not item.get("value"):
            continue
        page.fill(item["selector"], item["value"])


def run_pool(items: list, worker, concurrency: int) -> list:
    """Run directories one at a time, or in a small pool when --concurrency is set."""
    if concurrency <= 1 or len(items) <= 1:
        return [worker(item) for item in items]
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        return list(pool.map(worker, items))
