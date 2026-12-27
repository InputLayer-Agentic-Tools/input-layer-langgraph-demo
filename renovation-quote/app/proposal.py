"""The proposal, in Markdown.

The page shows all of it, and the interview shows one message for each part. Both come from
the same text, so they cannot show different numbers.
"""

import re
from typing import Any

from markdown_it import MarkdownIt

from app.calculator import usd
from app.state import SERVICES, State

# What people and models write is only text: no HTML, links or images.
MARKDOWN = (
    MarkdownIt("commonmark", {"html": False})
    .enable("table")
    .disable(["image", "link", "autolink"])
)


def render(markdown: str) -> str:
    return MARKDOWN.render(markdown)


def parts(state: State) -> list[str]:
    request, plan = state["request"], state["plan"]
    services = [service_part(s, state["estimates"][s]) for s in state["scope"]]
    return [
        f"## Proposal no. {state['number']} · Version {state['version']}\n\n"
        f"For {text(request['name'])}, {text(request['location'])}. "
        "This is a simulation with illustrative prices.\n\n"
        f"Services: {', '.join(SERVICES[s] for s in state['scope'])}.",
        *services,
        "### Schedule and conditions\n\n"
        f"Estimated time: **{plan['working_days']} working "
        f"{'day' if plan['working_days'] == 1 else 'days'}**.\n\n"
        + "\n".join(f"{i}. {text(s)}" for i, s in enumerate(plan["sequence"], 1))
        + _list("Conditions", plan["conditions"])
        + _list("Done by other companies", state.get("outside", [])),
        total_part(state["scope"], state["quote"]),
    ]


def service_part(service: str, estimate: dict[str, Any]) -> str:
    rows = [
        (
            text(item["name"]),
            f"{item['quantity']:g} {text(item['unit'])}",
            usd(item["unit_price"]),
            usd(item["total"]),
        )
        for item in estimate["items"]
    ]
    rows.append(
        (
            "Labor",
            f"{estimate['hours']:g} h",
            usd(estimate["hourly_rate"]),
            usd(estimate["labor"]),
        )
    )
    rows.append(("**Subtotal**", "", "", f"**{usd(estimate['subtotal'])}**"))
    return (
        f"### {SERVICES[service]}\n\n{text(estimate['description'])}\n\n"
        + _table(("Item", "Quantity", "Price", "Total"), rows)
        + _list("We assume", estimate["assumptions"])
        + _list("Not included", estimate["exclusions"])
        + _list("To confirm at the site", estimate["to_confirm"])
    )


def total_part(scope: list[str], quote: dict[str, Any]) -> str:
    rows = [(SERVICES[s], usd(quote["subtotals"][s])) for s in scope]
    rows += [
        ("**Total**", f"**{usd(quote['total'])}**"),
        ("**Deposit to pay now (50%)**", f"**{usd(quote['deposit'])}**"),
        ("Balance, when the work ends", usd(quote["balance"])),
    ]
    return "### Total\n\n" + _table(("Service", "Amount"), rows)


def text(value: Any) -> str:
    """One line, with the marks of Markdown escaped."""
    line = re.sub(r"\s+", " ", str(value)).strip()
    return re.sub(r"([\\`*_\[\]|#<>~])", r"\\\1", line)


def _table(header: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
    align = ["---", *["---:"] * (len(header) - 1)]
    lines = [header, align, *rows]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def _list(title: str, lines: list[str]) -> str:
    if not lines:
        return ""
    return f"\n\n**{title}**\n\n" + "\n".join(f"- {text(line)}" for line in lines)
