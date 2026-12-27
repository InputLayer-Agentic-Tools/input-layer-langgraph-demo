"""The only place that does math. The model proposes the numbers, and code adds them."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")
DEPOSIT = Decimal("0.5")


def amount(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(CENT, ROUND_HALF_UP)


def with_totals(estimate: dict[str, Any]) -> dict[str, Any]:
    """The estimate of a specialist, with the total of each line and of the service."""
    items = [
        item
        | {"total": _text(Decimal(str(item["quantity"])) * amount(item["unit_price"]))}
        for item in estimate["items"]
    ]
    materials = sum((Decimal(item["total"]) for item in items), Decimal(0))
    labor = amount(Decimal(str(estimate["hours"])) * amount(estimate["hourly_rate"]))
    return estimate | {
        "items": items,
        "materials": _text(materials),
        "labor": _text(labor),
        "subtotal": _text(materials + labor),
    }


def quote(estimates: dict[str, dict], scope: list[str]) -> dict[str, Any]:
    """Only what is in the scope counts: older estimates stay saved."""
    subtotals = {service: estimates[service]["subtotal"] for service in scope}
    total = sum((Decimal(s) for s in subtotals.values()), Decimal(0))
    deposit = amount(total * DEPOSIT)
    return {
        "subtotals": subtotals,
        "total": _text(total),
        "deposit": _text(deposit),
        "balance": _text(total - deposit),
    }


def usd(value: str) -> str:
    """$1,820, or $1,820.50."""
    number = Decimal(value)
    return f"${number:,.0f}" if number == number.to_integral() else f"${number:,.2f}"


def _text(value: Decimal) -> str:
    return str(amount(value))
