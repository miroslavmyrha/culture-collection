"""The register sheet as CSV (#171): its head, then the columns of the register sheet of decree
474/2002 Sb., Annex 3, in its order and words. Quantities as stored, never rounded."""

import csv
from collections.abc import Iterable
from typing import Any, Protocol

from .models import RegisterBook, RegisterBookKeeper, RegisterLine, RegisterSheet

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


GROUP = {"cz_vrat": "VRAT", "cz_rat": "RAT"}


def book_csv(
    out: Writable,
    book: RegisterBook,
    keepers: Iterable[RegisterBookKeeper],
    sheets: Iterable[tuple[RegisterSheet, Iterable[RegisterLine]]],
) -> None:
    """The whole book (#355), as SÚJB receives it when the permit ends (act 281/2002 Sb., § 16
    odst. 3): the opening page (decree 474/2002 Sb., § 5 odst. 3 a)), the list of registered
    agents with their sheets (b)), then every sheet with its lines (c), Annex 3). Names and
    addresses as the book keeps them."""
    writer = csv.writer(out)
    workplace = book.workplace
    writer.writerow(["Evidenční kniha", f"{GROUP.get(book.book, book.book)} {book.number}"])
    writer.writerow(["Pracoviště", f"{workplace.name}, {workplace.location}"])
    writer.writerow(["Obchodní firma nebo název", book.holder_name])
    writer.writerow(["Sídlo", book.holder_seat])
    writer.writerow(["IČO", book.holder_ico])
    writer.writerow(["Datum, od kdy se záznamy provádějí", _day(book.records_from)])
    writer.writerow(["Datum posledního záznamu", _day(book.last_record_on)])
    signed = book.statutory_signed_at
    writer.writerow(
        [
            "Statutární orgán",
            book.statutory_name,
            book.statutory_address,
            "" if signed is None else signed.isoformat(),
        ]
    )
    for keeper in keepers:
        writer.writerow(["Určená osoba", keeper.name, keeper.address, keeper.signed_at.isoformat()])
    writer.writerow(["Uzavřena", _day(book.closed_on), book.closed_by_name, book.close_reason])
    writer.writerow(["Uchovat do", _day(book.keep_until)])
    writer.writerow(["Odevzdána Úřadu", _day(book.handed_over_on), book.handover_reference])
    listed = list(sheets)
    writer.writerow([])
    writer.writerow(["Pořadové číslo", "Název biologického agens nebo toxinu", "Jednotka"])
    for sheet, _lines in listed:
        writer.writerow([sheet.ordinal, sheet.agent_name, sheet.get_unit_display()])
    for sheet, lines in listed:
        writer.writerow([])
        register_csv(out, sheet, lines)


def _day(value: object) -> str:
    return "" if value is None else str(value)
