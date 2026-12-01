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
                line.signed_by.username if line.signed_by else "",
                line.signed_at.isoformat() if line.signed_at else "",
                _note(line),
            ]
        )


def _quantity(value: object) -> str:
    return "" if value is None else str(value)


def _note(line: RegisterLine) -> str:
    if line.corrects is not None:
        return f"Oprava záznamu {line.corrects.number}: {line.note}"
    return line.note
