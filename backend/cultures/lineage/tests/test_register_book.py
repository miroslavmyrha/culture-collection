"""#355: the register book (decree 474/2002 Sb., § 4, § 5 odst. 3 a), b), odst. 5, § 6a; act
281/2002 Sb., § 16 odst. 3; Mirek's decisions of 2026-12-06).

A book of a workplace and group opens with its first sheet. A register keeper records its
opening page (holder, the day records start), a statutory representative of the lab signs it
for the statutory body and each keeper signs it, both with their permanent address. A keeper
closes it with every line signed (kept ten years) and records its handover to SÚJB. Names and
addresses stay on the book through an erasure. The triggers keep a closed book closed.
"""

import io
import time as clock
from datetime import date
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from model_bakery import baker

from cultures.audit.context import AuditContext, audit_context
from cultures.audit.models import AuditEvent, Channel
from cultures.biosafety.models import AuthorisationKind, LabAuthorisation
from cultures.biosafety.policy import permit_today
from cultures.core.testing import ViewsetContract, assert_problem, logged_in
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.labs.services import NotAMember
from cultures.lineage import services
from cultures.lineage.api.views import RegisterBookViewSet
from cultures.lineage.models import RegisterBook, RegisterBookKeeper, RegisterLine, RegisterSheet
from cultures.lineage.register_csv import book_csv
from cultures.lineage.services.register_book import book_keep_until
from cultures.overview import selectors as overview
from cultures.strains.models import Strain
from cultures.users import services as users
from cultures.users.models import User
from cultures.users.names import NameMissing
from cultures.users.signin import VERIFIED_AT

from .support import LAB_URL, preserve
from .test_register import (  # noqa: F401
    _RegisterReaders,
    box,
    passage0,
    register_keeper,
    sign,
    vrat,
    workplace,
)

pytestmark = pytest.mark.django_db

OPENING: dict[str, Any] = {
    "holder_name": "Example Institute (invented)",
    "holder_seat": "Vzorová 12, 602 00 Brno",
    "holder_ico": "00000001",
    "records_from": date(2026, 1, 5),
}
STATUTORY_ADDRESS = "Příkladná 3, 602 00 Brno"


def book_of(strain: Strain) -> RegisterBook:
    return RegisterBook.objects.get(lab_id=strain.lab_id, closed_on__isnull=True)


def as_keeper(user: User) -> Any:
    return audit_context(channel=Channel.API, actor=user, request_id="req-book", reason="Book.")


def opening(user: User, book: RegisterBook, **changes: Any) -> RegisterBook:
    with as_keeper(user):
        return services.register_book_opening(
            access=access_for(user), book=book, factor_at=clock.time(), **{**OPENING, **changes}
        )


def sign_book(user: User, book: RegisterBook, address: str = "Dlouhá 1, 602 00 Brno") -> Any:
    with as_keeper(user):
        return services.register_book_sign(
            access=access_for(user), book=book, address=address, factor_at=clock.time()
        )


def statutory(user: User, lab_id: int, admin: User) -> Any:
    with audit_context(channel=Channel.WEB, actor=admin, reason="Statutory body."):
        return services.statutory_designate(
            lab=Lab.objects.get(pk=lab_id), user=user, by=admin, reason="Director of the lab."
        )


def sign_statutory(
    user: User, book: RegisterBook, address: str = STATUTORY_ADDRESS, factor_at: Any = "now"
) -> RegisterBook:
    with as_keeper(user):
        return services.register_book_statutory_sign(
            access=access_for(user),
            book=book,
            address=address,
            factor_at=clock.time() if factor_at == "now" else factor_at,
        )


def close(user: User, book: RegisterBook, day: date | None = None) -> RegisterBook:
    with as_keeper(user):
        return services.register_book_close(
            access=access_for(user),
            book=book,
            closed_on=day or permit_today(),
            reason="The workplace stops handling VRAT.",
            factor_at=clock.time(),
        )


def sign_all(user: User, book: RegisterBook) -> None:
    for line in RegisterLine.objects.filter(sheet__register_book=book).order_by("sheet", "number"):
        sign(user, line)


@pytest.fixture
def admin() -> User:
    user: User = baker.make(User, username="admin", is_staff=True, is_superuser=True)
    return user


@pytest.fixture
def held(vrat: Strain, technician: User, as_technician: AuditContext) -> Strain:  # noqa: F811
    preserve(technician, passage0(vrat), vial_count=2)
    return vrat


@pytest.mark.rule("R-REG-07")
def test_the_first_sheet_opens_the_book_of_its_workplace_and_group(
    held: Strain,
    workplace: Any,  # noqa: F811
) -> None:
    book = book_of(held)
    sheet = RegisterSheet.objects.get(lab_id=held.lab_id)
    assert (sheet.register_book, sheet.ordinal) == (book, 1)
    assert (book.book, book.number, book.workplace, book.closed_on) == (
        "cz_vrat",
        1,
        workplace,
        None,
    )
    assert AuditEvent.objects.filter(event_type="register_book_opened").count() == 1


@pytest.mark.rule("R-REG-07")
def test_a_keeper_records_the_opening_page_and_signs_it_with_an_address(
    held: Strain,
    register_keeper: User,  # noqa: F811
) -> None:
    book = book_of(held)
    opening(register_keeper, book)
    signed = sign_book(register_keeper, book)
    book.refresh_from_db()
    assert (book.holder_ico, book.records_from) == ("00000001", date(2026, 1, 5))
    # Without the statutory body's signature the page stays incomplete; nothing is refused.
    assert not book.opening_complete
    assert (signed.name, signed.address) == (
        f"{register_keeper.first_name} {register_keeper.last_name}",
        "Dlouhá 1, 602 00 Brno",
    )
    with pytest.raises(services.RegisterBookSigned):
        sign_book(register_keeper, book)


@pytest.mark.rule("R-REG-07")
@pytest.mark.parametrize(
    ("changes", "attr", "detail"),
    [
        ({"holder_name": " "}, "holder_name", "Give the holder's name."),
        ({"holder_ico": "1234"}, "holder_ico", "An IČO has eight digits."),
        ({"holder_seat": ""}, "holder_seat", "Give the holder's seat."),
        ({"records_from": date(2999, 1, 1)}, "records_from", "The day is not in the future."),
    ],
)
def test_a_wrong_opening_page_is_refused_on_its_field(
    held: Strain,
    register_keeper: User,  # noqa: F811
    changes: dict[str, Any],
    attr: str,
    detail: str,
) -> None:
    with pytest.raises(services.InvalidRegisterBook) as refused:
        opening(register_keeper, book_of(held), **changes)
    assert (refused.value.attr, refused.value.detail) == (attr, detail)


@pytest.mark.rule("R-REG-07")
def test_only_a_keeper_with_a_fresh_factor_a_name_and_an_address_signs(
    held: Strain,
    register_keeper: User,  # noqa: F811
    technician: User,
) -> None:
    book = book_of(held)
    with as_keeper(technician), pytest.raises(services.NotARegisterKeeper):
        services.register_book_sign(
            access=access_for(technician), book=book, address="A 1", factor_at=clock.time()
        )
    with as_keeper(register_keeper), pytest.raises(services.StaleSecondFactor):
        services.register_book_sign(
            access=access_for(register_keeper), book=book, address="A 1", factor_at=None
        )
    with pytest.raises(services.InvalidRegisterBook) as refused:
        sign_book(register_keeper, book, address=" ")
    assert refused.value.detail == "Give your permanent address."
    User.objects.filter(pk=register_keeper.pk).update(first_name="")
    register_keeper.refresh_from_db()
    with pytest.raises(NameMissing):
        sign_book(register_keeper, book)
    assert not RegisterBookKeeper.objects.exists()


@pytest.mark.rule("R-REG-07")
def test_the_statutory_representative_signs_once_and_home_asks_until_then(
    held: Strain,
    register_keeper: User,  # noqa: F811
    manager: User,
    admin: User,
) -> None:
    book = book_of(held)
    opening(register_keeper, book)
    sign_book(register_keeper, book)

    def kinds() -> set[overview.Kind]:
        return {g.kind for g in overview.waiting(access=access_for(manager))}

    assert overview.Kind.REGISTER_BOOK_STATUTORY_TO_SIGN not in kinds()
    statutory(manager, held.lab_id, admin)
    assert overview.Kind.REGISTER_BOOK_STATUTORY_TO_SIGN in kinds()
    signed = sign_statutory(manager, book)
    assert (signed.statutory_name, signed.statutory_address, signed.statutory_by) == (
        f"{manager.first_name} {manager.last_name}",
        STATUTORY_ADDRESS,
        manager,
    )
    assert signed.opening_complete
    assert overview.Kind.REGISTER_BOOK_STATUTORY_TO_SIGN not in kinds()
    assert AuditEvent.objects.filter(event_type="register_book_statutory_signed").count() == 1
    with pytest.raises(services.RegisterBookStatutorySigned):
        sign_statutory(manager, book)
    # The trigger: the signature is written once, whoever writes it.
    with pytest.raises(IntegrityError, match="statutory"), transaction.atomic():
        RegisterBook.objects.filter(pk=book.pk).update(statutory_address="Another 1")


@pytest.mark.rule("R-REG-07")
def test_only_a_statutory_representative_with_a_fresh_factor_a_name_and_an_address_signs(
    held: Strain,
    register_keeper: User,  # noqa: F811
    manager: User,
    admin: User,
) -> None:
    book = book_of(held)
    with pytest.raises(services.NotAStatutoryRepresentative):
        sign_statutory(register_keeper, book)
    statutory(manager, held.lab_id, admin)
    with pytest.raises(services.StaleSecondFactor):
        sign_statutory(manager, book, factor_at=None)
    with pytest.raises(services.InvalidRegisterBook) as refused:
        sign_statutory(manager, book, address=" ")
    assert refused.value.detail == "Give your permanent address."
    User.objects.filter(pk=manager.pk).update(last_name="")
    manager.refresh_from_db()
    with pytest.raises(NameMissing):
        sign_statutory(manager, book)
    book.refresh_from_db()
    assert book.statutory_signed_at is None


@pytest.mark.rule("R-REG-07")
def test_a_statutory_representative_is_an_active_member_once_and_ends_once(
    held: Strain,
    manager: User,
    admin: User,
    outsider: User,
) -> None:
    with pytest.raises(NotAMember):
        statutory(outsider, held.lab_id, admin)
    made = statutory(manager, held.lab_id, admin)
    with pytest.raises(services.AlreadyStatutory):
        statutory(manager, held.lab_id, admin)
    with audit_context(channel=Channel.WEB, actor=admin, reason="Left the post."):
        services.statutory_end(representative=made, reason="Left the post.")
    with (
        audit_context(channel=Channel.WEB, actor=admin, reason="Again."),
        pytest.raises(services.StatutoryEnded),
    ):
        services.statutory_end(representative=made, reason="Again.")
    with pytest.raises(services.NotAStatutoryRepresentative):
        sign_statutory(manager, book_of(held))
    with pytest.raises(IntegrityError, match="never deleted"), transaction.atomic():
        made.delete()


@pytest.mark.rule("R-REG-08")
def test_a_book_closes_with_every_line_signed_and_takes_no_record_after(
    held: Strain,
    register_keeper: User,  # noqa: F811
    technician: User,
    as_technician: AuditContext,
) -> None:
    book = book_of(held)
    with pytest.raises(services.InvalidRegisterBook) as refused:
        close(register_keeper, book)
    assert refused.value.detail == "Sign every line of the book's sheets before it closes."
    sign_all(register_keeper, book)
    closed = close(register_keeper, book)
    today = permit_today()
    assert (closed.closed_on, closed.last_record_on, closed.keep_until) == (
        today,
        today,
        book_keep_until(today),
    )
    sheet = RegisterSheet.objects.get(register_book=book)
    # The trigger: a closed book takes no line, whoever writes it.
    with (
        pytest.raises(IntegrityError, match="a closed register book takes no new record"),
        transaction.atomic(),
    ):
        RegisterLine.objects.create(
            lab_id=sheet.lab_id,
            sheet=sheet,
            number=3,
            kind="receipt",
            entered_on=today,
            vials=1,
        )
    with pytest.raises(IntegrityError, match="changes only once more"), transaction.atomic():
        RegisterBook.objects.filter(pk=book.pk).update(holder_name="Another")
    # The next movement opens the next book, its first sheet numbered 1 again.
    preserve(technician, passage0(held), vial_count=1)
    second = book_of(held)
    assert second.number == 2
    assert RegisterSheet.objects.get(register_book=second).ordinal == 1


@pytest.mark.rule("R-REG-08")
def test_a_book_is_kept_ten_years_and_a_close_on_29_february_to_1_march() -> None:
    assert book_keep_until(date(2026, 12, 7)) == date(2036, 12, 7)
    assert book_keep_until(date(2028, 2, 29)) == date(2038, 3, 1)


@pytest.mark.rule("R-REG-08")
def test_a_close_before_the_last_record_is_refused(
    held: Strain,
    register_keeper: User,  # noqa: F811
) -> None:
    book = book_of(held)
    sign_all(register_keeper, book)
    with pytest.raises(services.InvalidRegisterBook) as refused:
        close(register_keeper, book, date(2020, 1, 1))
    assert refused.value.attr == "closed_on"
    assert refused.value.detail.startswith("The book's last record is of ")


@pytest.mark.rule("R-REG-09")
def test_a_closed_vrat_book_is_handed_over_once_and_home_asks_for_it(
    held: Strain,
    register_keeper: User,  # noqa: F811
    manager: User,
) -> None:
    book = book_of(held)

    def kinds() -> set[overview.Kind]:
        return {g.kind for g in overview.waiting(access=access_for(manager))}

    assert overview.Kind.REGISTER_BOOK_TO_HAND_OVER not in kinds()
    LabAuthorisation.objects.filter(lab_id=held.lab_id, kind=AuthorisationKind.CZ_VRAT).update(
        ended_on=date(2026, 1, 2), end_reason="Ended."
    )
    assert overview.Kind.REGISTER_BOOK_TO_HAND_OVER in kinds()
    with as_keeper(register_keeper), pytest.raises(services.InvalidRegisterBook):
        services.register_book_handover(
            access=access_for(register_keeper),
            book=book,
            handed_over_on=permit_today(),
            reference="SÚJB/1",
            factor_at=clock.time(),
        )
    sign_all(register_keeper, book)
    close(register_keeper, book)
    with as_keeper(register_keeper):
        handed = services.register_book_handover(
            access=access_for(register_keeper),
            book=book,
            handed_over_on=permit_today(),
            reference="SÚJB/1",
            factor_at=clock.time(),
        )
    assert (handed.handed_over_on, handed.handover_reference) == (permit_today(), "SÚJB/1")
    assert overview.Kind.REGISTER_BOOK_TO_HAND_OVER not in kinds()
    with as_keeper(register_keeper), pytest.raises(services.RegisterBookHandedOver):
        services.register_book_handover(
            access=access_for(register_keeper),
            book=book,
            handed_over_on=permit_today(),
            reference="SÚJB/2",
            factor_at=clock.time(),
        )


@pytest.mark.rule("R-REG-07")
def test_home_asks_a_keeper_to_complete_the_opening_page(
    held: Strain,
    register_keeper: User,  # noqa: F811
) -> None:
    def kinds() -> set[overview.Kind]:
        return {g.kind for g in overview.waiting(access=access_for(register_keeper))}

    assert overview.Kind.REGISTER_BOOK_TO_COMPLETE in kinds()
    book = book_of(held)
    opening(register_keeper, book)
    assert overview.Kind.REGISTER_BOOK_TO_COMPLETE in kinds()
    sign_book(register_keeper, book)
    assert overview.Kind.REGISTER_BOOK_TO_COMPLETE not in kinds()


@pytest.mark.rule("R-REG-07", "R-REG-09")
def test_names_and_addresses_stay_on_the_book_and_its_export_after_an_erasure(
    held: Strain,
    register_keeper: User,  # noqa: F811
    manager: User,
    curator: User,
    admin: User,
) -> None:
    book = book_of(held)
    opening(register_keeper, book)
    sign_book(register_keeper, book)
    statutory(curator, held.lab_id, admin)
    sign_statutory(curator, book)
    director = f"{curator.first_name} {curator.last_name}"
    sign_all(register_keeper, book)
    close(register_keeper, book)
    name = f"{register_keeper.first_name} {register_keeper.last_name}"
    with audit_context(channel=Channel.COMMAND, actor=manager, reason="Erasure on request."):
        users.user_erase(user=register_keeper, reason="Erasure on request.")
    with audit_context(channel=Channel.COMMAND, actor=admin, reason="Erasure on request."):
        users.user_erase(user=curator, reason="Erasure on request.")
    book.refresh_from_db()
    assert (book.statutory_name, book.statutory_address) == (director, STATUTORY_ADDRESS)
    keeper = RegisterBookKeeper.objects.get(register_book=book)
    assert (keeper.name, keeper.address, book.closed_by_name, book.recorded_by_name) == (
        name,
        "Dlouhá 1, 602 00 Brno",
        name,
        name,
    )
    out = io.StringIO()
    sheets = [
        (sheet, RegisterLine.objects.filter(sheet=sheet).order_by("number"))
        for sheet in RegisterSheet.objects.filter(register_book=book)
    ]
    book_csv(out, book, book.keepers.all(), sheets)
    text = out.getvalue()
    assert name in text
    assert "Dlouhá 1, 602 00 Brno" in text
    statutory_row = next(r for r in text.splitlines() if r.startswith("Statutární orgán,"))
    assert book.statutory_signed_at is not None
    assert statutory_row == (
        f'Statutární orgán,{director},"{STATUTORY_ADDRESS}",{book.statutory_signed_at.isoformat()}'
    )
    assert "erased-" not in text


@pytest.mark.rule("R-REG-07")
def test_the_api_records_signs_and_exports_a_book(
    held: Strain,
    register_keeper: User,  # noqa: F811
    lab: Lab,
) -> None:
    client = logged_in(register_keeper)
    session = client.session
    session[VERIFIED_AT] = clock.time()
    session.save()
    book = book_of(held)
    url = f"{LAB_URL}/register-books/{book.public_id}/"
    body = {**OPENING, "records_from": OPENING["records_from"].isoformat()}
    response = client.post(f"{url}opening/", body, content_type="application/json")
    assert response.status_code == 200, response.content
    assert response.json()["opening_complete"] is False
    signed = client.post(f"{url}sign/", {"address": "Dlouhá 1"}, content_type="application/json")
    assert signed.status_code == 201, signed.content
    read = client.get(url).json()
    assert (read["opening_complete"], read["can_sign_statutory"]) == (False, False)
    assert_problem(
        client.post(f"{url}statutory-sign/", {"address": "A 1"}, content_type="application/json"),
        403,
        "not_a_statutory_representative",
    )
    assert [k["address"] for k in read["keepers"]] == ["Dlouhá 1"]
    assert read["statutory_signed_at"] is None
    assert [s["ordinal"] for s in read["sheets"]] == [1]
    exported = client.get(f"{url}export/")
    assert exported["Content-Type"].startswith("text/csv")
    assert "Dlouhá 1" in exported.content.decode()
    assert_problem(
        client.post(f"{url}sign/", {"address": "Dlouhá 1"}, content_type="application/json"),
        422,
        "register_book_signed",
    )


class TestRegisterBookContract(_RegisterReaders, ViewsetContract):
    viewset = RegisterBookViewSet
    url = f"{LAB_URL}/register-books/"

    @pytest.fixture
    def obj(self, held: Strain) -> RegisterBook:
        return book_of(held)
