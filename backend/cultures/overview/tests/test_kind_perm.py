"""KIND_PERM is the one rule of who sees each kind (#69): every kind has an entry, and in a lab
a role sees the kind exactly when it holds that permission there. Each case makes one item of its
kind through the services and asks every role of the lab, and a person who holds every
permission elsewhere but only views here."""

from collections.abc import Callable
from datetime import date, timedelta

import pytest

from cultures.biosafety import services as biosafety
from cultures.biosafety.models import (
    AuthorisationKind,
    GmoAuthorisation,
    GmoOrganism,
    HealthNotice,
    LabGmo,
    RatNotice,
    RestrictionKind,
)
from cultures.biosafety.policy import permit_today
from cultures.deposits.tests.support import MakeDeposit
from cultures.distribution.models import PermitKind, Requester
from cultures.distribution.tests.support import (
    Regulated,
    Supply,
    accept_mtas,
    add_permit,
    approve,
    as_actor,
    submit,
)
from cultures.labs.access import access_for
from cultures.labs.models import Lab, Membership, TrainingKind, Workplace
from cultures.labs.permissions import RANK, ROLES, Role, role_has
from cultures.labs.tests.conftest import give_vrat_access, member_of, train
from cultures.lineage import services as lineage
from cultures.lineage.models import Batch, RegisterBook, VialStatus
from cultures.lineage.tests.support import destroy, mark_to_destroy, pass_all, vials_of
from cultures.overview.selectors import KIND_PERM, Kind
from cultures.strains.services import RestrictionInput
from cultures.strains.tests.conftest import make_permit
from cultures.taxonomy.models import Taxon
from cultures.users.models import User

from .support import waiting

pytestmark = pytest.mark.django_db

RAT = RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 1")
PEST = RestrictionInput(RestrictionKind.QUARANTINE_PEST, "B.2.2")
DIAGNOSTIC = RestrictionInput(RestrictionKind.CZ_RAT, "annex-2 I.II 1", diagnostic_culture=True)
GMO = RestrictionInput(RestrictionKind.GMO, "E. coli K-12 pUC19 (test GMO)", gmo_category=1)

Make = Callable[[], None]


def test_every_kind_has_a_permission() -> None:
    assert set(KIND_PERM) == set(Kind)


# The lowest role each kind waits for, as the owner decided it (#69). Spelled out, so a change of
# KIND_PERM that lets another role see a kind fails here, not only where the table is read.
LOWEST: dict[Kind, Role] = {
    Kind.LOSS_TO_REPORT: Role.MANAGER,
    # #184: the managers notify an escape and the public health authority.
    Kind.ESCAPE_TO_NOTIFY: Role.MANAGER,
    # #172: the managers notify SÚJB of a VRAT or RAT that crossed the border.
    Kind.BORDER_NOTICE_OWED: Role.MANAGER,
    Kind.HEALTH_NOTICE_MISSING: Role.MANAGER,
    # #162: the managers tell ÚKZÚZ of the end of the quarantine activity.
    Kind.QUARANTINE_END_TO_NOTIFY: Role.MANAGER,
    Kind.DEPOSIT_RECEIVED: Role.CURATOR,
    Kind.DEPOSIT_CHECKING: Role.CURATOR,
    Kind.BATCH_CHECKS_MISSING: Role.TECHNICIAN,
    Kind.BATCH_TO_RELEASE: Role.CURATOR,
    Kind.BATCH_ON_HOLD: Role.CURATOR,
    Kind.REQUEST_TO_DECIDE: Role.CURATOR,
    Kind.SHIPMENT_TO_CONFIRM: Role.CURATOR,
    Kind.REQUEST_TO_SHIP: Role.CURATOR,
    Kind.RECIPIENT_PERMIT_EXPIRING: Role.MANAGER,
    Kind.LAB_PERMIT_EXPIRING: Role.MANAGER,
    # #170: the managers answer to the authority for what a permit covers and after its end.
    Kind.LAB_PERMIT_AGENTS_MISSING: Role.MANAGER,
    Kind.VIALS_UNDER_ENDED_PERMIT: Role.MANAGER,
    Kind.RAT_WITHOUT_NOTICE: Role.MANAGER,
    Kind.DIAGNOSTIC_CULTURE_DUE: Role.MANAGER,
    Kind.GMO_WITHOUT_AUTHORISATION: Role.MANAGER,
    Kind.GMO_PERMIT_EXPIRING: Role.MANAGER,
    Kind.VIALS_TO_DESTROY: Role.CURATOR,
    Kind.DESTRUCTION_TO_CONFIRM: Role.MANAGER,
    # #171: the register's readers; its lines wait only for the lab's keepers, a person and not a
    # role (lineage/tests/test_register.py::test_home_shows_a_keeper_each_sheet_with_lines_to_sign).
    Kind.REGISTER_TO_SIGN: Role.CURATOR,
    # #355: a book's opening page waits only for the lab's keepers
    # (lineage/tests/test_register_book.py::test_home_asks_a_keeper_to_complete_the_opening_page);
    # its handover to SÚJB for the managers, who answer to SÚJB.
    Kind.REGISTER_BOOK_TO_COMPLETE: Role.CURATOR,
    Kind.REGISTER_BOOK_TO_HAND_OVER: Role.MANAGER,
    # #355: waits for the lab's statutory representatives, a person and not a role
    # (lineage/tests/test_register_book.py::test_the_statutory_representative_signs_once).
    Kind.REGISTER_BOOK_STATUTORY_TO_SIGN: Role.CURATOR,
    # #183: the GMO diary's readers and writers; its entries wait only for the lab's keepers
    # (lineage/tests/test_gmo_diary.py::test_home_shows_a_keeper_the_diary_to_sign_and_to_describe).
    Kind.GMO_DIARY_TO_SIGN: Role.TECHNICIAN,
    # #183: the managers, who manage the members, see who moves no GMO for lack of a name.
    Kind.GMO_HANDLER_WITHOUT_NAME: Role.MANAGER,
    # #330: the managers keep the VRAT access lists and the trainings.
    Kind.VRAT_TRAINING_RUNS_OUT: Role.MANAGER,
    Kind.VRAT_ACCESS_STOPPED: Role.MANAGER,
    # #354: the managers answer for the final report and record the GMO trainings.
    Kind.GMO_FINAL_REPORT_DUE: Role.MANAGER,
    Kind.GMO_TRAINING_RUNS_OUT: Role.MANAGER,
    Kind.GMO_WORK_STOPPED: Role.MANAGER,
    # #397: the managers record the RAT security trainings.
    Kind.RAT_TRAINING_RUNS_OUT: Role.MANAGER,
    Kind.RAT_WORK_STOPPED: Role.MANAGER,
}
# Kinds that wait for a person the lab designated, not for a role.
BY_PERSON = {
    Kind.REGISTER_TO_SIGN,
    Kind.GMO_DIARY_TO_SIGN,
    Kind.REGISTER_BOOK_TO_COMPLETE,
    Kind.REGISTER_BOOK_STATUTORY_TO_SIGN,
}


@pytest.mark.parametrize("kind", list(Kind))
def test_each_kind_waits_for_the_roles_the_owner_named(kind: Kind) -> None:
    for role in ROLES:
        assert role_has(role, KIND_PERM[kind]) == (RANK[role] >= RANK[LOWEST[kind]]), role


@pytest.fixture
def make_one(
    *,
    make_deposit: MakeDeposit,
    supply: Supply,
    mockia: Taxon,
    regulated: Regulated,
    requester: Requester,
    lab: Lab,
    curator: User,
    approver: User,
) -> dict[Kind, Make]:
    """One item of each kind in `lab`, made through the services."""
    today = permit_today()

    def batch() -> Batch:
        return Batch.objects.get(strain=supply(release=False))

    def unnamed_handler() -> None:
        member_of(lab, Role.TECHNICIAN, "unnamed-handler", first_name="", last_name="")

    def released() -> None:
        with as_actor(curator):
            pass_all(curator, batch())

    def held() -> None:
        made = Batch.objects.get(strain=supply())
        with as_actor(curator):
            lineage.batch_hold(access=access_for(curator), batch=made, reason="Mould.")

    def to_ship() -> None:
        request = submit(curator, lab, requester, [(supply(), 1)])
        accept_mtas(curator, request)
        approve(curator, request)

    def to_destroy() -> None:
        vial = vials_of(batch())[0]
        with as_actor(curator):
            lineage.vial_transition(
                access=access_for(curator),
                vial=vial,
                status=VialStatus.TO_DESTROY,
                reason="Cracked.",
            )

    def to_confirm() -> None:
        """A RAT's vial to destroy, its destruction recorded by the curator (#160)."""
        strain = supply(mockia, restrictions=[RAT], release=False)
        vial = vials_of(Batch.objects.get(strain=strain))[0]
        mark_to_destroy(curator, [vial])
        destroy(curator, [vial])

    def lost() -> None:
        strain = supply(mockia, restrictions=[RAT], release=False)
        with as_actor(curator):
            lineage.vial_transition(
                access=access_for(curator),
                vial=vials_of(Batch.objects.get(strain=strain))[0],
                status=VialStatus.LOST,
                reason="Not in its box.",
            )

    def under_ended() -> None:
        """A quarantine pest's vials, its one permit ended today (#170)."""
        permit = make_permit(lab, AuthorisationKind.QUARANTINE_PEST, covers=["B.2.2"])
        supply(mockia, restrictions=[PEST], release=False)
        with as_actor(curator):
            biosafety.authorisation_end(authorisation=permit, ended_on=today, reason="Ended.")

    def no_notice() -> None:
        """A RAT's vial, the lab's notice to SÚJB ended today (#181)."""
        supply(mockia, restrictions=[RAT], release=False)
        with as_actor(curator):
            for notice in RatNotice.objects.filter(lab=lab):
                biosafety.rat_notice_end(notice=notice, ended_on=today, reason="Ended.")

    def diagnostic_due() -> None:
        """A diagnostic culture received 25 days ago, without a notice (#181)."""
        with as_actor(curator):
            for notice in RatNotice.objects.filter(lab=lab):
                biosafety.rat_notice_end(notice=notice, ended_on=today, reason="Ended.")
            biosafety.diagnostic_designation_create(
                lab=lab,
                workplace=Workplace.objects.get(lab=lab),
                basis="Reference laboratory",
                valid_from=today - timedelta(days=30),
            )
        supply(
            mockia,
            restrictions=[DIAGNOSTIC],
            release=False,
            received_on=today - timedelta(days=25),
        )

    soon = today + timedelta(days=5)
    return {
        Kind.LOSS_TO_REPORT: lost,
        Kind.ESCAPE_TO_NOTIFY: lambda: escape(supply, mockia, curator),
        # #172: a RAT deposited from Austria, its notice to SÚJB not recorded.
        Kind.BORDER_NOTICE_OWED: lambda: void(supply(mockia, restrictions=[RAT], sent_from="AT")),
        Kind.QUARANTINE_END_TO_NOTIFY: lambda: void(
            make_permit(
                lab,
                AuthorisationKind.QUARANTINE_PEST,
                permit_reference="end-permit",
                expires_on=soon,
            )
        ),
        Kind.DEPOSIT_RECEIVED: lambda: void(make_deposit()),
        Kind.DEPOSIT_CHECKING: lambda: void(make_deposit("checking")),
        Kind.BATCH_CHECKS_MISSING: lambda: void(batch()),
        Kind.BATCH_TO_RELEASE: released,
        Kind.BATCH_ON_HOLD: held,
        Kind.REQUEST_TO_DECIDE: lambda: void(submit(curator, lab, requester, [(supply(), 1)])),
        # Approved and prepared by the approver: every other holder of the permission confirms.
        Kind.SHIPMENT_TO_CONFIRM: lambda: void(regulated(prepared_by=approver)),
        Kind.REQUEST_TO_SHIP: to_ship,
        Kind.RECIPIENT_PERMIT_EXPIRING: lambda: void(
            add_permit(
                curator,
                requester,
                PermitKind.SUJB_RAT_NOTICE,
                valid_from=today - timedelta(days=9),
                expires_on=soon,
            )
        ),
        Kind.LAB_PERMIT_EXPIRING: lambda: void(
            make_permit(lab, AuthorisationKind.CZ_VRAT, expires_on=soon)
        ),
        Kind.LAB_PERMIT_AGENTS_MISSING: lambda: void(
            make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[])
        ),
        Kind.VIALS_UNDER_ENDED_PERMIT: under_ended,
        Kind.RAT_WITHOUT_NOTICE: no_notice,
        Kind.HEALTH_NOTICE_MISSING: lambda: no_health_notice(supply, mockia, lab, curator),
        Kind.DIAGNOSTIC_CULTURE_DUE: diagnostic_due,
        Kind.GMO_WITHOUT_AUTHORISATION: lambda: no_gmo_authorisation(supply, mockia, lab, curator),
        Kind.GMO_PERMIT_EXPIRING: lambda: gmo_permit_expiring(lab),
        Kind.VIALS_TO_DESTROY: to_destroy,
        Kind.DESTRUCTION_TO_CONFIRM: to_confirm,
        # #183: the test lab holds a GMO permit; a technician without a name handles its vials.
        Kind.GMO_HANDLER_WITHOUT_NAME: unnamed_handler,
        Kind.VRAT_TRAINING_RUNS_OUT: lambda: training_runs_out(lab),
        Kind.VRAT_ACCESS_STOPPED: lambda: access_stopped(lab),
        Kind.GMO_FINAL_REPORT_DUE: lambda: gmo_use_ended(lab),
        Kind.GMO_TRAINING_RUNS_OUT: lambda: gmo_training_runs_out(lab),
        Kind.GMO_WORK_STOPPED: lambda: void(
            member_of(lab, Role.TECHNICIAN, "gmo-untrained", gmo_trained=False)
        ),
        # #397: a RAT strain of the lab and a handler whose RAT training counts 15 days more, or
        # who holds none.
        Kind.RAT_TRAINING_RUNS_OUT: lambda: rat_handler(
            supply, mockia, lab, "rat-runs-out", today - timedelta(days=350)
        ),
        Kind.RAT_WORK_STOPPED: lambda: rat_handler(supply, mockia, lab, "rat-untrained", None),
        # #355: a VRAT book of the lab, its one VRAT permit ended today.
        Kind.REGISTER_BOOK_TO_HAND_OVER: lambda: book_to_hand_over(lab, curator),
    }


def gmo_use_ended(lab: Lab) -> None:
    """The test lab's GMO permit ended five days ago: its final report is due (#354)."""
    GmoAuthorisation.objects.filter(lab=lab).update(
        ended_on=permit_today() - timedelta(days=5), end_reason="ended"
    )


def gmo_training_runs_out(lab: Lab) -> None:
    """A handler of the lab's GMO whose GMO training counts 15 days more (#354)."""
    person = member_of(lab, Role.TECHNICIAN, "gmo-runs-out", gmo_trained=False)
    train(lab, person, permit_today() - timedelta(days=350), kind=TrainingKind.GMO)


def training_runs_out(lab: Lab) -> None:
    """On the VRAT access list with a training that counts 15 days more (#330)."""
    person = member_of(lab, Role.TECHNICIAN, "training-runs-out", vrat_access=False)
    train(lab, person, permit_today() - timedelta(days=350))
    give_vrat_access(lab, person, trained=False)


def access_stopped(lab: Lab) -> None:
    """On the VRAT access list with no training: the access counts for nothing (#330)."""
    person = member_of(lab, Role.TECHNICIAN, "access-stopped", vrat_access=False)
    give_vrat_access(lab, person, trained=False)


def escape(supply: Supply, mockia: Taxon, curator: User) -> None:
    """A quarantine pest's vial lost: an escape ÚKZÚZ is told of (#184)."""
    strain = supply(mockia, restrictions=[PEST], release=False)
    with as_actor(curator):
        lineage.vial_transition(
            access=access_for(curator),
            vial=vials_of(Batch.objects.get(strain=strain))[0],
            status=VialStatus.LOST,
            reason="Not in its box.",
        )


def no_health_notice(supply: Supply, mockia: Taxon, lab: Lab, curator: User) -> None:
    """A group 2 strain's vial, the lab's notice to the public health authority ended today
    (#184)."""
    supply(mockia, release=False, risk_group=2)
    with as_actor(curator):
        for notice in HealthNotice.objects.filter(lab=lab):
            biosafety.health_notice_end(notice=notice, ended_on=permit_today(), reason="Ended.")


def no_gmo_authorisation(supply: Supply, mockia: Taxon, lab: Lab, curator: User) -> None:
    """A GMO's vial, the lab's GMO permit ended today (#182)."""
    supply(mockia, restrictions=[GMO], release=False)
    with as_actor(curator):
        for made in GmoAuthorisation.objects.filter(lab=lab):
            biosafety.gmo_authorisation_end(
                authorisation=made, ended_on=permit_today(), reason="Ended."
            )


def gmo_permit_expiring(lab: Lab) -> None:
    """A GMO permit whose last day is 80 days ahead, no renewal asked (#182)."""
    today = permit_today()
    permit = GmoAuthorisation.objects.create(
        lab=lab,
        workplace=Workplace.objects.get(lab=lab),
        kind="permit",
        category=3,
        reference="MŽP/expiring",
        filed_on=today - timedelta(days=400),
        effective_on=today - timedelta(days=300),
        expires_on=today + timedelta(days=80),
    )
    GmoOrganism.objects.create(
        authorisation=permit,
        gmo=LabGmo.objects.create(lab=lab, name="Expiring GMO"),
        category=3,
        added_on=permit.filed_on,
    )


def book_to_hand_over(lab: Lab, curator: User) -> None:
    """A VRAT book of the lab, its one VRAT permit ended today (#355)."""
    permit = make_permit(lab, AuthorisationKind.CZ_VRAT, covers=[])
    with as_actor(curator):
        biosafety.authorisation_end(authorisation=permit, ended_on=permit_today(), reason="Ended.")
        RegisterBook.objects.create(
            lab=lab, workplace=Workplace.objects.get(lab=lab), book="cz_vrat", number=1
        )


def rat_handler(
    supply: Supply, mockia: Taxon, lab: Lab, username: str, trained_on: date | None
) -> None:
    """A RAT strain of the lab and a technician with a RAT security training of `trained_on`, or
    none (#397)."""
    supply(mockia, restrictions=[RAT], release=False)
    person = member_of(lab, Role.TECHNICIAN, username, rat_trained=False)
    if trained_on is not None:
        train(lab, person, trained_on, kind=TrainingKind.RAT_SECURITY)


def void(_: object) -> None:
    """Drops what a maker returns."""


@pytest.mark.parametrize("kind", [k for k in Kind if k not in BY_PERSON])
def test_a_role_sees_a_kind_exactly_when_it_holds_its_permission_in_that_lab(
    kind: Kind, make_one: dict[Kind, Make], team: dict[Role, User], lab: Lab, other_lab: Lab
) -> None:
    elsewhere = member_of(other_lab, Role.MANAGER, "manager-elsewhere")
    Membership.objects.create(user=elsewhere, lab=lab, role=Role.VIEWER)
    make_one[kind]()
    for role, user in team.items():
        assert (kind in waiting(user)) == role_has(role, KIND_PERM[kind]), role
    assert kind not in waiting(elsewhere)
