"""The notice to ÚKZÚZ of the end of the activity with quarantine material (#162)."""

from datetime import date

from django.db.models import Q
from django.utils import timezone

from cultures.audit.context import audited_atomic
from cultures.audit.events import Change, record_event
from cultures.audit.registry import QUARANTINE_END_NOTIFIED
from cultures.biosafety.models import AuthorisationKind, LabAuthorisation
from cultures.biosafety.policy import permit_today
from cultures.core.constraints import save_arbitrated
from cultures.labs.access import Access
from cultures.labs.locks import lock_lab, require_committed
from cultures.labs.permissions import Perm
from cultures.strains.models import Strain
from cultures.users.names import signing_name

from ..models import (
    QUARANTINE_END_NOTICE_OF_AUTHORISATION,
    QUARANTINE_END_NOTICE_OF_STRAIN,
    QuarantineEndNotice,
    QuarantineEndOccasion,
)
from ..quarantine_end import EndDue, end_notices_due
from ._shared import _check_reason, normalised
from .errors import EndNoticeNotDue, EndNoticeRecorded, InvalidEndNotice

AUTHORISATION = "lab_authorisation"
REFERENCE_LENGTH = 100


def _reference(reference: str) -> str:
    """ÚKZÚZ's reference names the notice by its number, never a person: a value without a
    digit is refused (R-QEND-03)."""
    reference = normalised(reference)
    if not reference:
        raise InvalidEndNotice("Give the reference ÚKZÚZ gave the notice.", attr="reference")
    if len(reference) > REFERENCE_LENGTH:
        raise InvalidEndNotice(
            f"At most {REFERENCE_LENGTH} characters.", code="max_length", attr="reference"
        )
    if not any(c.isdigit() for c in reference):
        raise InvalidEndNotice(
            "Give ÚKZÚZ's reference of the notice: it carries a number and names no person.",
            attr="reference",
        )
    return reference


def _due(authorisation: LabAuthorisation, strain: Strain | None, today: date) -> EndDue:
    recorded = QuarantineEndNotice.objects.filter(
        Q(occasion=QuarantineEndOccasion.LAST_MATERIAL, strain=strain)
        if strain is not None
        else Q(occasion=QuarantineEndOccasion.AUTHORISATION_ENDS, authorisation=authorisation)
    )
    if recorded.exists():
        raise EndNoticeRecorded
    wanted = (authorisation.pk, strain.pk if strain is not None else None)
    for due in end_notices_due([authorisation.lab_id], today):
        if _key(due) == wanted:
            return due
    raise EndNoticeNotDue


def _key(due: EndDue) -> tuple[int, int | None]:
    return due.authorisation.pk, due.strain.pk if due.strain is not None else None


def quarantine_end_notice_record(
    *,
    access: Access,
    authorisation: LabAuthorisation,
    strain: Strain | None,
    notified_on: date,
    reference: str,
    reason: str,
) -> QuarantineEndNotice:
    """Records that ÚKZÚZ was told of the end of the activity with quarantine material (the
    ÚKZÚZ guide for confinement facilities, 2022: "oznámit ukončení činnosti alespoň 1 měsíc před
    plánovaným termínem ukončení"): of the permit's activity, or with `strain` once its last
    material was destroyed. Only a notice Home asks for (quarantine_end.end_notices_due); once."""
    reason = _check_reason(reason)
    if authorisation.kind != AuthorisationKind.QUARANTINE_PEST:
        raise InvalidEndNotice("Choose a quarantine pest permit of the lab.", attr="authorisation")
    if strain is not None and strain.lab_id != authorisation.lab_id:
        raise InvalidEndNotice("Choose a strain of this lab.", attr="strain")
    reference = _reference(reference)
    today = permit_today()
    if notified_on > today:
        raise InvalidEndNotice("This date is in the future.", attr="notified_on")
    with audited_atomic():
        lock_lab(authorisation.lab_id)
        require_committed(access, authorisation.lab_id, Perm.APPROVE_REGULATED)
        name = signing_name(access.user)
        due = _due(authorisation, strain, today)
        notice = QuarantineEndNotice(
            lab_id=authorisation.lab_id,
            occasion=due.occasion,
            authorisation=authorisation,
            strain=strain,
            notified_on=notified_on,
            reference=reference,
            recorded_by=access.user,
            recorded_by_name=name,
            recorded_at=timezone.now(),
        )
        save_arbitrated(
            notice,
            {
                QUARANTINE_END_NOTICE_OF_AUTHORISATION: EndNoticeRecorded(),
                QUARANTINE_END_NOTICE_OF_STRAIN: EndNoticeRecorded(),
            },
        )
        record_event(
            QUARANTINE_END_NOTIFIED,
            Change(
                AUTHORISATION,
                authorisation.public_id,
                {
                    "end_notice": [None, str(notice.public_id)],
                    "occasion": [None, due.occasion.value],
                    "ends_on": [None, due.ends_on.isoformat()],
                    "notified_on": [None, notified_on.isoformat()],
                    "reference": [None, reference],
                },
                lab_id=authorisation.lab_id,
                strain_id=strain.public_id if strain is not None else None,
            ),
            reason=reason,
        )
    return notice
