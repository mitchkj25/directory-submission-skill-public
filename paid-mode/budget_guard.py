"""Budget guard for optional paid directory listings.

The ledger stores a merchant name, a domain, and an amount. It does not store
a card number, expiry, or CVC. The issuer's own limit is the real cap; this
check only stops the runner before a payment page is opened.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

CARD_RE = re.compile(r"(?:\d[ -]*?){13,19}")
SECRET_RE = re.compile(r"\b(?:cvv|cvc|card\s*number|card\s*expiry)\b", re.I)
LEDGER_FIELDS = [
    "timestamp",
    "merchant",
    "domain",
    "amount_usd",
    "order_id",
    "status",
    "note",
]
ATTEMPT_STATUSES = {"attempted", "approved", "charged"}
CHARGE_STATUSES = {"charged"}


class PaidModeError(Exception):
    """A paid-mode rule refused the charge before any payment page opened."""


@dataclass
class PaidConfig:
    enabled: bool = False
    total_budget_usd: float = 0.0
    max_per_listing_usd: float = 0.0
    max_submissions: int = 0
    one_time_only: bool = True
    min_dr: float | None = None
    require_dofollow: bool = True
    niches: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    approval: str = "every_charge"
    price_drift_tolerance_pct: float = 10.0
    approved_domains: list[str] = field(default_factory=list)


@dataclass
class ApprovalRequest:
    merchant: str
    domain: str
    amount_usd: float
    list_price_usd: float
    recurring: bool
    link_type: str

    def summary(self) -> str:
        follow = self.link_type or "link type not measured"
        renew = "recurring" if self.recurring else "one-time"
        return (
            f"{self.merchant} ({self.domain}): ${self.amount_usd:.2f} {renew}, "
            f"list price ${self.list_price_usd:.2f}, {follow}. "
            "Approve this exact charge?"
        )


def assert_no_card_data(*values: str) -> None:
    for value in values:
        if not value:
            continue
        if CARD_RE.search(value) or SECRET_RE.search(value):
            raise PaidModeError("card data is not stored")


def _scalar(raw: str):
    text = raw.strip().strip("'\"")
    if text in {"true", "false"}:
        return text == "true"
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [part.strip().strip("'\"") for part in inner.split(",")]
    try:
        if "." in text:
            return float(text)
        return int(text)
    except ValueError:
        return text


def load_config(path: str | Path) -> PaidConfig:
    """Read the nested paid-mode YAML used by this repo. No card fields exist."""
    data: dict = {}
    stack: list[tuple[int, dict]] = [(-1, data)]
    for raw_line in Path(path).read_text(encoding="utf-8").splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        key, _, value = raw_line.strip().partition(":")
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if value.strip() == "":
            child: dict = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = _scalar(value)
    block = data.get("paid_mode", data)
    criteria = block.get("criteria") or {}
    min_dr = criteria.get("min_dr")
    return PaidConfig(
        enabled=bool(block.get("enabled", False)),
        total_budget_usd=float(block.get("total_budget_usd") or 0),
        max_per_listing_usd=float(block.get("max_per_listing_usd") or 0),
        max_submissions=int(block.get("max_submissions") or 0),
        one_time_only=bool(block.get("one_time_only", True)),
        min_dr=float(min_dr) if min_dr not in (None, "") else None,
        require_dofollow=bool(criteria.get("require_dofollow", True)),
        niches=list(criteria.get("niches") or []),
        exclude=list(criteria.get("exclude") or []),
        approval=str(block.get("approval") or "every_charge"),
        price_drift_tolerance_pct=float(block.get("price_drift_tolerance_pct") or 10),
        approved_domains=[item.lower().removeprefix("www.") for item in (block.get("approved_domains") or [])],
    )


def enabled_from_env(config: PaidConfig, env: dict[str, str]) -> PaidConfig:
    """The YAML `enabled` flag is the toggle. PAID_MODE overrides it when set."""
    flag = env.get("PAID_MODE", "").strip().lower()
    if flag in {"1", "true", "yes", "on"}:
        config.enabled = True
    elif flag in {"0", "false", "no", "off"}:
        config.enabled = False
    return config


def _rows(path: str | Path) -> list[dict[str, str]]:
    file_path = Path(path)
    if not file_path.exists():
        return []
    with file_path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def spent(path: str | Path) -> float:
    total = 0.0
    for row in _rows(path):
        if row.get("status") in CHARGE_STATUSES:
            total += float(row.get("amount_usd") or 0)
    return total


def count_attempts(path: str | Path) -> int:
    return sum(1 for row in _rows(path) if row.get("status") in ATTEMPT_STATUSES)


def qualifies(
    row: dict[str, str],
    config: PaidConfig,
    *,
    price_usd: float | None,
    price_checked_on: date | None,
    today: date,
) -> bool:
    """True when a directory meets the paid-mode criteria and a fresh price."""
    if not config.enabled:
        return False
    if price_usd is None or price_checked_on is None:
        return False
    if price_usd > config.max_per_listing_usd:
        return False
    age = (today - price_checked_on).days
    if age < 0 or age > 30:
        return False
    if config.min_dr is not None:
        raw_dr = (row.get("dr") or "").strip()
        try:
            dr_value = float(raw_dr)
        except ValueError:
            return False
        if dr_value < config.min_dr:
            return False
    if config.require_dofollow and row.get("link_type_seen") != "dofollow":
        return False
    if config.niches and row.get("category_fit") not in config.niches:
        return False
    notes = (row.get("notes") or "").lower()
    excluded = {
        "badge_required": row.get("badge_required") == "yes",
        "reciprocal_link": row.get("reciprocal_required") == "yes",
        "listicle": "listicle" in notes,
        "pay_per_click": "pay per click" in notes or "pay-per-click" in notes,
    }
    if any(excluded.get(flag) for flag in config.exclude):
        return False
    return True


def preflight(
    config: PaidConfig,
    ledger_path: str | Path,
    *,
    merchant: str,
    domain: str,
    amount: float,
    recurring: bool,
    list_price: float,
    link_type: str = "",
) -> ApprovalRequest:
    """Check every cap. Returns a request the human must approve. Does not charge."""
    assert_no_card_data(merchant, domain, link_type)
    if not config.enabled:
        raise PaidModeError("paid mode is off")
    if config.approval != "every_charge":
        raise PaidModeError("batch or standing approval is refused")
    host = domain.lower().removeprefix("www.")
    if host not in config.approved_domains:
        raise PaidModeError("domain is not on the approved list")
    if recurring and config.one_time_only:
        raise PaidModeError("recurring charge refused")
    if amount > config.max_per_listing_usd:
        raise PaidModeError("over per-listing cap")
    if spent(ledger_path) + amount > config.total_budget_usd:
        raise PaidModeError("over total budget")
    if count_attempts(ledger_path) >= config.max_submissions:
        raise PaidModeError("over submission count")
    ceiling = list_price * (1 + config.price_drift_tolerance_pct / 100)
    if amount > ceiling:
        raise PaidModeError("price drifted; ask the human")
    return ApprovalRequest(
        merchant=merchant,
        domain=host,
        amount_usd=amount,
        list_price_usd=list_price,
        recurring=recurring,
        link_type=link_type,
    )


def decide(request: ApprovalRequest, approver) -> bool:
    """Human approval for this exact charge. A missing approver is a refusal."""
    if approver is None:
        return False
    return bool(approver(request))


def record(
    ledger_path: str | Path,
    *,
    merchant: str,
    domain: str,
    amount: float,
    order_id: str = "",
    status: str,
    note: str = "",
) -> None:
    assert_no_card_data(merchant, domain, order_id, note)
    if status not in {"attempted", "approved", "declined", "charged"}:
        raise PaidModeError("unknown ledger status")
    file_path = Path(ledger_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not file_path.exists()
    with file_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LEDGER_FIELDS, lineterminator="\n")
        if new_file:
            writer.writeheader()
        writer.writerow(
            {
                "timestamp": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "merchant": merchant,
                "domain": domain,
                "amount_usd": f"{amount:.2f}",
                "order_id": order_id,
                "status": status,
                "note": note,
            }
        )
