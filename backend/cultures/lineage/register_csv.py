"""The register sheet as CSV (#171): its head, then the columns of the register sheet of decree
474/2002 Sb., Annex 3, in its order and words. Quantities as stored, never rounded."""

import csv
from collections.abc import Iterable
from typing import Any, Protocol

from .models import RegisterLine, RegisterSheet

COLUMNS = (
    "Číslo záznamu",
    "Datum zápisu",
    "Příjem (množství)",
    "Výdej (množství)",
    "Zásoba (množství)",
    "Dodavatel - Příjemce (název, sídlo, IČO)",
    "Druh a číslo dokladu",
    "Podpis určené osoby",
    "Datum podpisu",
    "Poznámka",
)


class Writable(Protocol):
    def write(self, data: Any, /) -> Any: ...


NOT_RECORDED = "(name not recorded)"


def register_csv(out: Writable, sheet: RegisterSheet, lines: Iterable[RegisterLine]) -> None:
    writer = csv.writer(out)
    workplace = sheet.workplace
    writer.writerow(
        [
            "Název a umístění pracoviště",
            f"{workplace.name}, {workplace.location}" if workplace else "",
        ]
    )
    writer.writerow(["Název biologického agens (toxinu)", sheet.agent_name])
    writer.writerow(["Pořadové číslo", sheet.ordinal])
    writer.writerow(["Jednotka evidovaného množství", sheet.get_unit_display()])
    writer.writerow(COLUMNS)
    for line in lines:
        writer.writerow(
            [
                line.number,
                line.entered_on.isoformat(),
                _quantity(line.received),
                _quantity(line.issued),
                _quantity(line.stock),
                line.counterparty,
                line.document,
                _signer(line),
                line.signed_at.isoformat() if line.signed_at else "",
                _note(line),
            ]
        )


def _signer(line: RegisterLine) -> str:
    """The signer's first and last name kept on the line (#351, decree 474/2002 Sb. § 5(3) a) 5),
    never the username: an erasure leaves it. A line signed before #351 by a person with no name
    recorded says so."""
    if line.signed_by_id is None:
        return ""
    return line.signed_by_name or NOT_RECORDED


def _quantity(value: object) -> str:
    return "" if value is None else str(value)


def _note(line: RegisterLine) -> str:
    if line.corrects is not None:
        return f"Oprava záznamu {line.corrects.number}: {line.note}"
    return line.note
