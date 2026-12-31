"""What the model can ask for: an interview, or the registration of a supplier."""

from typing import Literal

from langchain.tools import tool
from pydantic import BaseModel, Field


class Question(BaseModel):
    label: str = Field(description="Unique snake_case name of the answer: tax_id.")
    question: str = Field(description="The question, as the person will read it.")
    type: Literal["ST", "LT", "NUM", "DATE", "YN", "MUL"] = Field(
        description="ST: short text. LT: long text. NUM: number. DATE: date. "
        "YN: yes or no. MUL: multiple choice."
    )
    options: list[str] = Field(
        default_factory=list,
        description="Only for MUL, where it is required: 2 or more. Else empty.",
    )


class RequestInterview(BaseModel):
    """Asks a person outside this conversation for information you do not have.

    It pauses you until the person answers, which can take days. You are then resumed with
    the answers. Ask everything you need in one interview. If `status` is `expired`, the
    person did not finish in time. If it is `canceled`, the interview was called off.
    """

    title: str = Field(description="Short title of the interview.")
    respondent_name: str = Field(description="Person or company that will answer.")
    questions: list[Question] = Field(description="The questions, in order.")


@tool
def register_supplier(name: str, tax_id: str, contact_email: str) -> dict[str, str]:
    """Registers a supplier. Call it only with data the user or the supplier gave.

    Args:
        name: Name of the supplier.
        tax_id: Tax ID of the supplier.
        contact_email: E-mail address that receives the purchase orders.
    """
    # Here you would write to your supplier database.
    return {"status": "registered", "name": name}
