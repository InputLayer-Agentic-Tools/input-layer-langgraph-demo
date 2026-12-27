"""The four interviews: what each person sees, and how their answers are read.

Each function returns the message for the inbox of the person and the arguments of
`create_interview_request`.
"""

import html
import os
import re
from datetime import date
from typing import Any

from app.calculator import usd
from app.proposal import parts, render, service_part, total_part
from app.state import REVIEWERS, SERVICES, State

COLORS = {"plumbing": "blue", "electrical": "orange", "painting": "green"}
SERVICE_KEYS = {name: service for service, name in SERVICES.items()}

APPROVE, ADJUST, REJECT = "Approve", "Ask for changes", "Reject"
ACCEPT, NOT_ACCEPT = "I accept the proposal and pay the deposit", "I do not accept"
CHANGE, DECLINE = "I want to change something first", "I decline the proposal"


NO_STRIPE = (
    "In this DEMO, the embedded payment screen will appear here as soon as you connect a "
    "Stripe account in test mode, with Stripe Connect, to your InputLayer workspace. "
    "Nothing will be charged, because it runs in sandbox mode."
)


def details(state: State) -> dict[str, Any]:
    """First interview: the customer chooses the services and gives the details."""
    services, facts = state["proposed"], state["facts"]
    size = {
        "type": "NUM",
        "label": "area_m2",
        "question": "What is the approximate size of the room, in square meters?",
        "required": True,
        "limInf": 5,
        "limSup": 100,
    }
    if 5 <= facts["area_m2"] <= 100:
        size["initial_value"] = facts["area_m2"]
    home = _choice(
        "home_type", "Is it a house or an apartment?", ["House", "Apartment"]
    )
    if facts["home_type"] in home["options"]:
        home["initial_value"] = facts["home_type"]
    general = [
        *_understood(state),
        size,
        home,
        {
            "type": "DATE",
            "label": "start_date",
            "question": "When would you like to start?",
            "required": False,
            "limInf": date.today().isoformat(),
        },
    ]
    blocks = [{"name": "Your room", "questions": general}]
    for service in services:
        questions = [
            *(
                _from_agent(service, i, q)
                for i, q in enumerate(state["questions"][service], 1)
            ),
            _photos(f"{service}_photos", "Can you send photos of this part?"),
        ]
        if len(services) > 1:
            include = f"include_{service}"
            gate = _yes_no(
                include, f"Do you want {SERVICES[service].lower()} in the quote?"
            )
            show = {"show_if": {"label": include, "value": True}}
            questions = [gate, *(q | show for q in questions)]
        blocks.append(
            {
                "name": SERVICES[service],
                "color": COLORS[service],
                "questions": questions,
            }
        )
    last = [
        _photos(
            "general_photos",
            "Would you like to attach photos of the room, or other images, such as a "
            "drawing of the project?",
        ),
        _long(
            "general_comment",
            "Is there anything else that you want to tell us?",
            required=False,
        )
        | {
            "description": "Write freely: a wish, a doubt, a limit, or something that we "
            "did not ask. The manager reads it."
        },
    ]
    blocks.append({"name": "Anything else?", "questions": last})
    return {
        "to": "customer",
        "subject": "Details of your renovation",
        "message": f"Hi {_first_name(state)}! From your request, we can help with "
        f"{_join(services)}. We need a few details to estimate the materials and the time. "
        "What you already told us is filled in. Photos are welcome.",
        "arguments": {
            "title": "Details of your renovation",
            "respondent": {"name": state["request"]["name"]},
            "blocks": blocks,
        },
    }


def technical(state: State, photos: list[str]) -> dict[str, Any]:
    """Second interview: is this the right work?"""
    pictures = [_message("photos", _pictures(photos))] if photos else []
    checks = [
        _yes_no("scope_ok", "Does this scope solve the request?"),
        _yes_no("hours_ok", "Are the materials and the hours reasonable?"),
        _yes_no("visit", "Is a visit needed before the work starts?"),
        _yes_no("dependency", "Does one service depend on another?"),
        _long("dependency_how", "How? The customer reads it in the proposal.")
        | {"show_if": {"label": "dependency", "value": True}},
    ]
    wrong = {
        "scope_ok": (False, "the scope does not solve the request"),
        "hours_ok": (False, "the materials or the hours are not reasonable"),
    }
    return _review(state, "technical", pictures, checks, wrong)


def commercial(state: State) -> dict[str, Any]:
    """Third interview, at the same time: is this the right price?"""
    total = _message("total", render(total_part(state["scope"], state["quote"])))
    checks = [
        _yes_no("prices_ok", "Are the prices acceptable?"),
        _yes_no(
            "duplicates",
            "Is anything charged twice, or already bought by the customer?",
        ),
        _yes_no(
            "terms_ok", "Are the terms correct: 50% now and 50% when the work ends?"
        ),
    ]
    wrong = {
        "prices_ok": (False, "the prices are not acceptable"),
        "duplicates": (True, "something is charged twice, or already bought"),
        "terms_ok": (False, "the terms are not correct"),
    }
    return _review(state, "commercial", [total], checks, wrong)


def proposal(
    state: State, charge: bool = False, no_stripe: bool = False
) -> dict[str, Any]:
    """Fourth interview: the customer reads, decides and pays in the same place.

    With `charge`, the last step is the payment screen of InputLayer, in test mode. With
    `no_stripe`, a notice says how to make that screen appear.
    """
    deposit = usd(state["quote"]["deposit"])
    accepts = {"label": "decision", "value": ACCEPT}
    refuses = {"label": "decision", "value": NOT_ACCEPT}
    messages = [
        _message(f"part_{i}", render(part)) for i, part in enumerate(parts(state), 1)
    ]
    decision = [_choice("decision", "What do you want to do?", [ACCEPT, NOT_ACCEPT])]
    text = (
        "This is a test payment: no real money moves. In the next step, use the card "
        "4242 4242 4242 4242, any future date and any security code."
        if charge
        else "This is a demonstration: no money is charged and no card is needed. "
        "Finishing this interview confirms the deposit."
    )
    notice = f"<p>{NO_STRIPE}</p>" if no_stripe else ""
    note = _message("deposit", f"<p><b>Deposit: {deposit}</b></p><p>{text}</p>{notice}")
    decision.append(note | {"show_if": accepts})
    decision += [
        _choice("next", "What do you prefer?", [CHANGE, DECLINE])
        | {"show_if": refuses},
        _long("change", "What should change?")
        | {"show_if": [refuses, {"label": "next", "value": CHANGE}]},
        _long("reason", "Can you tell us why?", required=False)
        | {"show_if": [refuses, {"label": "next", "value": DECLINE}]},
    ]
    arguments = {
        "title": f"Proposal no. {state['number']}",
        "respondent": {"name": state["request"]["name"]},
        "blocks": [
            {"name": "Proposal", "questions": messages},
            {"name": "Your decision", "color": "orange", "questions": decision},
        ],
    }
    if charge:
        arguments["payment"] = {
            "description": f"Proposal no. {state['number']}, deposit of 50%",
            "currency": "USD",
            "amount": float(state["quote"]["deposit"]),
            "allow_pay_later": False,
            "show_if": accepts,
        }
    return {
        "to": "customer",
        "subject": f"Proposal no. {state['number']}, version {state['version']}",
        "message": f"Hi {_first_name(state)}! Your proposal for {_join(state['scope'])} is "
        f"ready. The total is {usd(state['quote']['total'])}. To go ahead, accept it and pay "
        f"the deposit of {deposit}. You can also ask for a change, or decline.",
        "arguments": arguments,
    }


def sandbox_payment() -> bool:
    """Whether to ask InputLayer for its payment screen, in test mode."""
    return os.getenv("SANDBOX_PAYMENT", "true").strip().lower() != "false"


def read_details(result: dict[str, Any], proposed: list[str]) -> dict[str, Any]:
    """The services that the customer wants, and what they said about each one."""
    answers = {a["label"]: a for a in result["answers"]}
    scope = [
        s
        for s in proposed
        if len(proposed) == 1 or answers.get(f"include_{s}", {}).get("answer") is True
    ]
    by_topic: dict[str, list[dict]] = {topic: [] for topic in ("general", *scope)}
    files: dict[str, list[dict]] = {}
    comment = ""
    for label, answer in answers.items():
        if label.startswith("include_"):
            continue
        prefix = label.split("_")[0]
        topic = prefix if prefix in SERVICES else "general"
        if topic not in by_topic:
            continue
        written = answer["type"] == "LT"
        said = plain(answer["text"] or "") if written else answer["text"]
        if label == "general_comment":
            comment = said
        if answer["type"] == "FILE":
            files[topic] = answer["answer"]
        elif said or not written:
            by_topic[topic].append(
                {
                    "question": answer["question"],
                    # A number alone lets a model choose the unit.
                    "answer": f"{answer['text']} m²" if label == "area_m2" else said,
                }
            )
    declined = [s for s in proposed if s not in scope]
    return {
        "scope": scope,
        "declined": declined,
        "answers": by_topic,
        "files": files,
        "comment": comment,
    }


def read_review(result: dict[str, Any]) -> dict[str, Any]:
    answers = _values(result)
    return {
        "decision": _first(answers.get("decision")),
        "comment": plain(answers.get("comment", "")),
        # With only one service, there is nothing to choose.
        # Only a hint for the manager. An older interview can have a name that changed.
        "services": [
            SERVICE_KEYS[name]
            for name in answers.get("services", [])
            if name in SERVICE_KEYS
        ],
        "visit": answers.get("visit") is True,
        "dependency": plain(answers.get("dependency_how", "")),
        "notes": [plain(a) for label, a in answers.items() if label.endswith("_why")],
    }


def read_proposal(result: dict[str, Any]) -> dict[str, Any]:
    answers = _values(result)
    return {
        "decision": _first(answers.get("next")) or _first(answers.get("decision")),
        "comment": plain(answers.get("change") or answers.get("reason") or ""),
    }


def plain(text: str) -> str:
    """A long text comes as HTML from the editor of the interview."""
    without_tags = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()


def _understood(state: State) -> list[dict[str, Any]]:
    """How the manager divided the project, before the customer chooses."""
    work = state.get("work", {})
    if not work:
        return []
    lines = "".join(
        f"<li><b>{SERVICES[s]}:</b> {html.escape(work[s])}</li>"
        for s in state["proposed"]
    )
    content = f"<p><b>What we can do</b></p><ul>{lines}</ul>"
    if outside := state.get("outside"):
        others = html.escape(", ".join(outside))
        content += f"<p><b>You need another company for:</b> {others}</p>"
    return [_message("understood", content)]


def _review(
    state: State,
    kind: str,
    extra: list[dict],
    checks: list[dict],
    wrong: dict[str, tuple[bool, str]],
) -> dict[str, Any]:
    """`wrong` has, for each check, the answer that is a problem and what it means."""
    name, version = REVIEWERS[kind], state["version"]
    request = (
        f"<p><b>{html.escape(state['request']['name'])} wrote:</b></p>"
        + _paragraph(state["request"]["description"])
    )
    messages = [_message("request", request + _changes(state))]
    messages += [
        _message(f"estimate_{s}", render(service_part(s, state["estimates"][s])))
        for s in state["scope"]
    ]
    messages += extra
    if state["overlaps"]:
        notes = "".join(f"<li>{html.escape(note)}</li>" for note in state["overlaps"])
        messages.append(
            _message("notes", f"<p><b>Please check</b></p><ul>{notes}</ul>")
        )
    # All of them, because what is wrong can be that one is missing.
    services = _choice("services", "Which services?", list(SERVICES.values())) | {
        "required": False,
        "allowMultipleItems": True,
        "description": "Optional: the manager reads your comment and decides who has to "
        "work. You can also choose a service that is missing in the quote.",
    }
    comments = [_long("comment", "What is wrong, and what should change?"), services]
    show = {"show_if": {"label": "decision", "value": [ADJUST, REJECT]}}
    approves = {"label": "decision", "value": APPROVE}
    # Approving what they said is wrong can be right, but not by accident.
    reasons = [
        _long(f"{label}_why", f"You approve, but you said that {what}. Why go ahead?")
        | {"show_if": [approves, {"label": label, "value": answer}]}
        for label, (answer, what) in wrong.items()
    ]
    decision = _choice("decision", "Your decision", [APPROVE, ADJUST, REJECT]) | {
        "description": "If something above is not right, ask for changes. "
        "Reject closes the request."
    }
    title = (
        f"{kind.capitalize()} review of quote no. {state['number']}, version {version}"
    )
    return {
        "to": kind,
        "subject": f"{kind.capitalize()} review, version {version}",
        "message": f"Hi {name}! The estimates for {_join(state['scope'])} are ready. The "
        "proposal only goes to the customer after you and your colleague approve.",
        "arguments": {
            "title": title,
            "respondent": {"name": name},
            "blocks": [
                {"name": "Estimates", "questions": messages},
                {
                    "name": "Your review",
                    "color": "orange",
                    "questions": [
                        *checks,
                        decision,
                        *reasons,
                        *(c | show for c in comments),
                    ],
                },
            ],
        },
    }


def _changes(state: State) -> str:
    """Why there is a new version, so that the reviewer does not start from zero."""
    if not state["feedback"]:
        return ""
    lines = "".join(
        f"<li>{html.escape(f['from'])}: {html.escape(f['comment'])}</li>"
        for f in state["feedback"]
    )
    return f"<p><b>Why there is a version {state['version']}</b></p><ul>{lines}</ul>"


def _from_agent(service: str, number: int, asked: dict[str, Any]) -> dict[str, Any]:
    """A question written by a specialist, corrected where InputLayer would refuse it."""
    kind, known = asked["type"], asked["known_answer"].strip()
    options = list(dict.fromkeys(o.strip() for o in asked["options"] if o.strip()))
    if kind == "MUL" and len(options) < 2:
        kind = "ST"
    question = {
        "type": kind,
        "label": f"{service}_{number}",
        "question": html.escape(asked["question"], quote=False),
        "required": True,
    }
    if kind == "MUL":
        question["options"] = options
    initial = _initial_value(kind, known, options)
    return question if initial is None else question | {"initial_value": initial}


def _initial_value(kind: str, known: str, options: list[str]) -> Any:
    if not known:
        return None
    if kind == "YN":
        return {"yes": True, "no": False}.get(known.lower())
    if kind == "NUM":
        return float(known) if re.fullmatch(r"\d{1,9}(\.\d+)?", known) else None
    if kind == "MUL":
        return known if known in options else None
    return known


def _choice(label: str, question: str, options: list[str]) -> dict[str, Any]:
    return {
        "type": "MUL",
        "label": label,
        "question": question,
        "required": True,
        "options": options,
    }


def _yes_no(label: str, question: str) -> dict[str, Any]:
    return {"type": "YN", "label": label, "question": question, "required": True}


def _long(label: str, question: str, required: bool = True) -> dict[str, Any]:
    return {"type": "LT", "label": label, "question": question, "required": required}


def _photos(label: str, question: str) -> dict[str, Any]:
    return {
        "type": "FILE",
        "label": label,
        "question": question,
        "required": False,
        "allowLooping": True,
        # The interview lets the person go on during an upload, and then loses the photo.
        "description": "Wait until each photo is uploaded before you go on.",
    }


def _message(label: str, content: str) -> dict[str, Any]:
    return {"type": "MSG", "label": label, "question": content}


def _pictures(urls: list[str]) -> str:
    images = "".join(
        f'<p><img src="{html.escape(url)}" alt="Photo of the customer" width="480"></p>'
        for url in urls
    )
    return f"<p><b>Photos of the customer</b></p>{images}"


def _paragraph(text: str) -> str:
    return f"<p>{html.escape(text).replace(chr(10), '<br>')}</p>"


def _values(result: dict[str, Any]) -> dict[str, Any]:
    return {a["label"]: a["answer"] for a in result["answers"]}


def _first(answer: list[str] | None) -> str | None:
    """A choice comes as a list, also when only one option is allowed."""
    return answer[0] if answer else None


def _first_name(state: State) -> str:
    return state["request"]["name"].split()[0]


def _join(services: list[str]) -> str:
    names = [SERVICES[s].lower() for s in services]
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
