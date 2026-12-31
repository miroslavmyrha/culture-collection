"""Registries of the audit trail: event types and the tables the row trigger watches.

This module imports no models, so models.py can build its constraints from it.

Event types: every code a service may record, with a timeline template. A code
registered twice raises at import. The types that need a reason are also a
check constraint on AuditEvent: adding one changes that constraint, and
`makemigrations --check` in check.sh fails until the migration exists. On a
large audit table write that migration as NOT VALID plus VALIDATE (RunSQL in
SeparateDatabaseAndState), because a plain AddConstraint scans the table under
an ACCESS EXCLUSIVE lock.

Row-audited tables: every regulated table, each column classified as audited,
excluded, secret or personal. The table's own migration attaches the triggers
with the same label, pk and classes (cultures.audit.operations.attach_row_audit).
The invariants in tests/test_invariants.py compare this dict with pg_trigger and
with the real tables and columns, so the three cannot drift apart.

No personal value enters an append-only row (ADR 0005, update of 2026-10-18):
personal columns are stored as a marker, service events record that a personal
field changed, never its value, and a user actor is labelled by its public id.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class EventType:
    code: str
    template: str  # how a timeline renders it
    reason_required: bool = False


EVENT_TYPES: dict[str, EventType] = {}


def register(event_type: EventType) -> EventType:
    if event_type.code in EVENT_TYPES:
        raise ValueError(f"audit event type {event_type.code!r} is registered twice")
    EVENT_TYPES[event_type.code] = event_type
    return event_type


def reason_required_codes() -> list[str]:
    return sorted(code for code, kind in EVENT_TYPES.items() if kind.reason_required)


USER_DEACTIVATED = register(
    EventType("user_deactivated", "{actor} deactivated {subject}", reason_required=True)
)
USERS_DEACTIVATED = register(
    EventType("users_deactivated", "{actor} deactivated {count} users", reason_required=True)
)
# The second factor (ADR 0009, #176). Events say which kind of factor and its public id,
# never a secret, a code or a key.
SECOND_FACTOR_ADDED = register(
    EventType("second_factor_added", "{actor} added a second factor for {subject}")
)
SECOND_FACTOR_REMOVED = register(
    EventType("second_factor_removed", "{actor} removed a second factor of {subject}")
)
RECOVERY_CODES_ISSUED = register(
    EventType("recovery_codes_issued", "{actor} issued new recovery codes for {subject}")
)
RECOVERY_CODE_USED = register(
    EventType("recovery_code_used", "{actor} signed in with a recovery code")
)
# #70: an existing catalogue imported at once, with the file's hash, its row count and why.
CATALOGUE_IMPORTED = register(
    EventType(
        "catalogue_imported",
        "{actor} imported a catalogue into {subject}",
        reason_required=True,
    )
)
ENROLMENT_CODE_ISSUED = register(
    EventType(
        "enrolment_code_issued",
        "{actor} issued an enrolment code for {subject}",
        reason_required=True,
    )
)
ENROLMENT_CODE_USED = register(EventType("enrolment_code_used", "{actor} used an enrolment code"))
FACTOR_RESET_PROPOSED = register(
    EventType(
        "factor_reset_proposed",
        "{actor} proposed to reset the second factor of {subject}",
        reason_required=True,
    )
)
FACTOR_RESET_CONFIRMED = register(
    EventType(
        "factor_reset_confirmed",
        "{actor} confirmed the reset of the second factor of {subject}",
        reason_required=True,
    )
)
FACTOR_RESET_WITHDRAWN = register(
    EventType(
        "factor_reset_withdrawn",
        "{actor} withdrew the reset of the second factor of {subject}",
        reason_required=True,
    )
)
LAB_CREATED = register(EventType("lab_created", "{actor} created lab {subject}"))
LAB_UPDATED = register(EventType("lab_updated", "{actor} changed lab {subject}"))
MEMBER_ADDED = register(EventType("member_added", "{actor} added {user} as {role}"))
MEMBER_ROLE_CHANGED = register(
    EventType("member_role_changed", "{actor} changed the role of {user} to {role}")
)
MEMBER_REMOVED = register(EventType("member_removed", "{actor} removed {user}"))
USER_CREATED = register(EventType("user_created", "{actor} created {subject}"))
USER_CHANGED = register(EventType("user_changed", "{actor} changed {subject}"))
USER_ACTIVATED = register(
    EventType("user_activated", "{actor} activated {subject}", reason_required=True)
)
USER_STAFF_CHANGED = register(
    EventType(
        "user_staff_changed", "{actor} changed staff status of {subject}", reason_required=True
    )
)
USER_SUPERUSER_CHANGED = register(
    EventType(
        "user_superuser_changed",
        "{actor} changed superuser status of {subject}",
        reason_required=True,
    )
)
USER_PASSWORD_CHANGED = register(
    EventType("user_password_changed", "{actor} changed the password of {subject}")
)
# Sign-in and sign-out (#461): the user, the channel and the request, never a session key, a
# password or a code. A failed attempt is the login_failed log line (ADR 0007), not an event.
USER_SIGNED_IN = register(EventType("user_signed_in", "{actor} signed in"))
USER_SIGNED_OUT = register(EventType("user_signed_out", "{actor} signed out"))
# The app ended a signed-in session itself; `cause` in the changes says why.
USER_SESSION_ENDED = register(
    EventType("user_session_ended", "{actor} ended a session of {subject}")
)
# Recorded by the login limits (system actor) when failures from many addresses reach
# LOGIN_ACCOUNT_MAX_FAILURES: until the window ends only known browsers may sign in.
LOGIN_ACCOUNT_UNDER_ATTACK = register(
    EventType(
        "login_account_under_attack",
        "{subject} is under a password attack: only browsers used before may sign in",
    )
)
USER_LOGIN_LIMITS_CLEARED = register(
    EventType(
        "user_login_limits_cleared",
        "{actor} cleared the login limits of {subject}",
        reason_required=True,
    )
)
# The person's values are gone from the user row, which stays as a tombstone (#37).
USER_ERASED = register(EventType("user_erased", "{actor} erased {subject}", reason_required=True))

# Taxonomy (ADR 0008, D4): global, changed by staff, no lab and no strain.
TAXON_CREATED = register(EventType("taxon_created", "{actor} added taxon {subject}"))
TAXON_CHANGED = register(EventType("taxon_changed", "{actor} changed taxon {subject}"))
TAXON_IDENTIFIER_ADDED = register(
    EventType("taxon_identifier_added", "{actor} added an external id to {taxon}")
)
TAXON_IDENTIFIER_REMOVED = register(
    EventType("taxon_identifier_removed", "{actor} removed an external id of {taxon}")
)

# Lab authorisations (ADR 0009): permits staff record for a lab. Ended, never deleted.
# #169: one event per reading of an official list loaded into the app, with the version, the
# version date, the fetch date and both checksums. The rows themselves are not row-audited
# (NOT_ROW_AUDITED below): nothing ever changes one.
REGULATORY_LIST_LOADED = register(
    EventType("regulatory_list_loaded", "{actor} loaded the list {code} {version}")
)

LAB_AUTHORISATION_ADDED = register(
    EventType("lab_authorisation_added", "{actor} recorded permit {permit_reference}")
)
# #170: the agents a permit covers and the quantity of each, recorded with the permit or once
# after it for a permit recorded before #170.
LAB_AUTHORISATION_AGENTS_RECORDED = register(
    EventType("lab_authorisation_agents_recorded", "{actor} recorded the agents of a permit")
)
LAB_AUTHORISATION_ENDED = register(
    EventType("lab_authorisation_ended", "{actor} ended a permit", reason_required=True)
)
# #181: a lab's notice to SÚJB that it will first handle a RAT, for a workplace, and its end;
# a lab designated a reference or diagnostic laboratory (act 281/2002 Sb., § 17a(4) b)).
RAT_NOTICE_ADDED = register(EventType("rat_notice_added", "{actor} recorded a RAT notice"))
RAT_NOTICE_ENDED = register(
    EventType("rat_notice_ended", "{actor} ended a RAT notice", reason_required=True)
)
DIAGNOSTIC_DESIGNATION_ADDED = register(
    EventType("diagnostic_designation_added", "{actor} recorded a diagnostic designation")
)
DIAGNOSTIC_DESIGNATION_ENDED = register(
    EventType(
        "diagnostic_designation_ended",
        "{actor} ended a diagnostic designation",
        reason_required=True,
    )
)
# #184: a lab's notice to the regional public health authority that a workplace will first use
# agents of risk groups 2 to 4 (act 258/2000 Sb., § 41(1)), and its end; the notice of an escape:
# a lost VRAT or RAT vial to SÚJB (act 281/2002 Sb., § 13 l), § 17c(1) c), #397), a lost quarantine
# pest vial to ÚKZÚZ (Regulation (EU) 2019/829, Art. 8(b)).
HEALTH_NOTICE_ADDED = register(
    EventType("health_notice_added", "{actor} recorded a public health notice")
)
HEALTH_NOTICE_ENDED = register(
    EventType("health_notice_ended", "{actor} ended a public health notice", reason_required=True)
)
# #172: a notice of a border crossing: to the ministry before a GMO leaves (act 78/2004 Sb.,
# § 25(5)), to SÚJB after a VRAT or RAT left or entered (act 281/2002 Sb., § 14(5), § 17b(1)).
BORDER_NOTICE_RECORDED = register(
    EventType("border_notice_recorded", "{actor} recorded the notice of a border crossing")
)
DEPOSIT_BORDER_NOTICE_RECORDED = register(
    EventType(
        "deposit_border_notice_recorded",
        "{actor} recorded the notice of a deposit that came from abroad",
    )
)
VIAL_ESCAPE_NOTIFIED = register(
    EventType(
        "vial_escape_notified", "{actor} recorded the notice of an escape", reason_required=True
    )
)
# #162: ÚKZÚZ told of the end of the activity with quarantine material (the ÚKZÚZ guide for
# confinement facilities, 2022), recorded by a manager with a reason.
QUARANTINE_END_NOTIFIED = register(
    EventType(
        "quarantine_end_notified",
        "{actor} recorded the notice of the end of the quarantine activity",
        reason_required=True,
    )
)
# #182: a lab's authorisation for contained use of GMOs at a workplace (act 78/2004 Sb., § 4(2)),
# a GMO a notified workplace takes by a risk assessment (§ 16a(4)), and a permit's renewal
# (§ 16c(4)).
GMO_AUTHORISATION_ADDED = register(
    EventType("gmo_authorisation_added", "{actor} recorded a GMO authorisation")
)
GMO_AUTHORISATION_ENDED = register(
    EventType("gmo_authorisation_ended", "{actor} ended a GMO authorisation", reason_required=True)
)
GMO_ORGANISM_ADDED = register(
    EventType("gmo_organism_added", "{actor} added a GMO to an authorisation")
)
GMO_PERMIT_RENEWAL_REQUESTED = register(
    EventType("gmo_permit_renewal_requested", "{actor} recorded a GMO permit renewal request")
)
GMO_PERMIT_RENEWAL_DECIDED = register(
    EventType("gmo_permit_renewal_decided", "{actor} recorded a GMO permit renewal decision")
)

# #354: the final report on a contained use sent to the ministry (act 78/2004 Sb., § 19 d)).
GMO_FINAL_REPORT_SENT = register(
    EventType("gmo_final_report_sent", "{actor} recorded the final report sent to the ministry")
)

# Strains (#11). Every event names its strain in strain_id (ADR 0008, D13).
STRAIN_CREATED = register(EventType("strain_created", "{actor} accessioned {accession_number}"))
STRAIN_RECLASSIFIED = register(
    EventType("strain_reclassified", "{actor} identified the strain anew", reason_required=True)
)
STRAIN_RISK_GROUP_CHANGED = register(
    EventType(
        "strain_risk_group_changed",
        "{actor} changed the risk group to {risk_group}",
        reason_required=True,
    )
)
# #174: a lower risk group takes two people. The proposal carries the basis and the reason; the
# confirmation is strain_risk_group_changed, by a manager other than the proposer, with both
# people and both times.
STRAIN_RISK_GROUP_LOWER_PROPOSED = register(
    EventType(
        "strain_risk_group_lower_proposed",
        "{actor} proposed to lower the risk group",
        reason_required=True,
    )
)
STRAIN_RISK_GROUP_LOWER_WITHDRAWN = register(
    EventType(
        "strain_risk_group_lower_withdrawn",
        "{actor} withdrew a proposal to lower the risk group",
        reason_required=True,
    )
)
STRAIN_RESTRICTION_ADDED = register(
    EventType("strain_restriction_added", "{actor} added a restriction", reason_required=True)
)
# #105: a restriction ends in two steps. The proposal carries the reason; the confirmation is
# strain_restriction_ended, by a manager other than the proposer, with both people and both
# times.
STRAIN_RESTRICTION_END_PROPOSED = register(
    EventType(
        "strain_restriction_end_proposed",
        "{actor} proposed to end a restriction",
        reason_required=True,
    )
)
STRAIN_RESTRICTION_END_WITHDRAWN = register(
    EventType(
        "strain_restriction_end_withdrawn",
        "{actor} withdrew a proposal to end a restriction",
        reason_required=True,
    )
)
STRAIN_RESTRICTION_ENDED = register(
    EventType("strain_restriction_ended", "{actor} ended a restriction", reason_required=True)
)
# #20: a strain leaves the collection. One person deaccessions a strain that is not regulated; a
# regulated one is proposed, and a manager other than the proposer confirms it, which is
# strain_deaccessioned with both people and both times. The vials it marks for destruction are
# one batch: one vial_status_changed each and vials_marked_for_destruction.
STRAIN_DEACCESSIONED = register(
    EventType("strain_deaccessioned", "{actor} deaccessioned the strain", reason_required=True)
)
STRAIN_DEACCESSION_PROPOSED = register(
    EventType(
        "strain_deaccession_proposed",
        "{actor} proposed to deaccession the strain",
        reason_required=True,
    )
)
STRAIN_DEACCESSION_WITHDRAWN = register(
    EventType(
        "strain_deaccession_withdrawn",
        "{actor} withdrew a proposal to deaccession the strain",
        reason_required=True,
    )
)
VIALS_MARKED_FOR_DESTRUCTION = register(
    EventType(
        "vials_marked_for_destruction",
        "{actor} marked {count} vials for destruction",
        reason_required=True,
    )
)
# #79: how a strain is grown, and the lab's list of media. A medium is retired, never deleted.
STRAIN_GROWTH_CHANGED = register(
    EventType(
        "strain_growth_changed", "{actor} changed how the strain is grown", reason_required=True
    )
)
MEDIUM_CREATED = register(EventType("medium_created", "{actor} added medium {name}"))
MEDIUM_CHANGED = register(EventType("medium_changed", "{actor} changed a medium"))
MEDIUM_RETIRED = register(
    EventType("medium_retired", "{actor} retired a medium", reason_required=True)
)

# Depositors, MTA templates and deposits (#10, #12). A depositor event records a field of
# its contact as "changed" (PERSONAL_FIELDS). Deposit events name the strain from acceptance
# on (ADR 0008, D13).
DEPOSITOR_CREATED = register(EventType("depositor_created", "{actor} added a depositor"))
DEPOSITOR_CHANGED = register(EventType("depositor_changed", "{actor} changed a depositor"))
CONTACT_ERASED = register(
    EventType("contact_erased", "{actor} erased a contact", reason_required=True)
)
MTA_TEMPLATE_PUBLISHED = register(
    EventType("mta_template_published", "{actor} published MTA {code} version {version}")
)
DEPOSIT_RECEIVED = register(EventType("deposit_received", "{actor} received a deposit"))
DEPOSIT_TERMS_REPLACED = register(
    EventType("deposit_terms_replaced", "{actor} changed the terms", reason_required=True)
)
DEPOSIT_CHECK_STARTED = register(
    EventType("deposit_check_started", "{actor} started checking a deposit")
)
DEPOSIT_ACCEPTED = register(EventType("deposit_accepted", "{actor} accepted a deposit"))
DEPOSIT_REJECTED = register(
    EventType("deposit_rejected", "{actor} rejected a deposit", reason_required=True)
)
PASSAGE_CREATED = register(EventType("passage_created", "{actor} recorded passage {number}"))
# Storage (#14, ADR 0008, D14). Units hold no strains yet, so their events name none. A move
# records the parent and the path before and after: with the parent as the current pointer,
# these events are the units' location history (D5).
BOX_TYPE_CREATED = register(EventType("box_type_created", "{actor} added box type {name}"))
BOX_TYPE_CHANGED = register(EventType("box_type_changed", "{actor} renamed a box type"))
STORAGE_UNIT_CREATED = register(EventType("storage_unit_created", "{actor} added {kind} {name}"))
STORAGE_UNIT_CHANGED = register(EventType("storage_unit_changed", "{actor} changed {subject}"))
STORAGE_UNIT_MOVED = register(EventType("storage_unit_moved", "{actor} moved {subject}"))
STORAGE_UNIT_STATUS_CHANGED = register(
    EventType(
        "storage_unit_status_changed", "{actor} set {subject} to {status}", reason_required=True
    )
)

# Location grants (ADR 0009, amendment of 2026-10-19): who may see where a lab's regulated
# strains are stored. Per person, with a reason each step. One manager proposes, another
# confirms (#267); a grant reveals nothing before the confirmation.
LOCATION_GRANT_ADDED = register(
    EventType(
        "location_grant_added",
        "{actor} proposed that {user} see regulated locations",
        reason_required=True,
    )
)
LOCATION_GRANT_CONFIRMED = register(
    EventType(
        "location_grant_confirmed",
        "{actor} confirmed that {user} may see regulated locations",
        reason_required=True,
    )
)
LOCATION_GRANT_REVOKED = register(
    EventType(
        "location_grant_revoked",
        "{actor} revoked the regulated locations of {user}",
        reason_required=True,
    )
)
# The VRAT access list (act 281/2002 Sb., § 14a(4), ADR 0009 amendment of 2026-11-03): who has
# access to the lab's highly risky agents. Per person, with a reason both ways; the event holds the
# person's public id only.
VRAT_ACCESS_GRANTED = register(
    EventType(
        "vrat_access_granted",
        "{actor} put {user} on the VRAT access list",
        reason_required=True,
    )
)
# #518: a manager's own entry counts once a second manager of the lab confirmed it.
VRAT_ACCESS_CONFIRMED = register(
    EventType(
        "vrat_access_confirmed",
        "{actor} confirmed {user} on the VRAT access list",
        reason_required=True,
    )
)
VRAT_ACCESS_ENDED = register(
    EventType(
        "vrat_access_ended",
        "{actor} took {user} off the VRAT access list",
        reason_required=True,
    )
)
# #329: the migration that keeps the list per workplace (labs 0016) placed an open entry of a lab
# with one workplace on that workplace's list; the event explains the row change.
VRAT_ACCESS_PLACED = register(
    EventType("vrat_access_placed", "{actor} placed {user} on the VRAT access list of a workplace")
)
# The fills of labs 0013 and lineage 0022 (#351, #365): a retained record got the names its
# people held then, one event per record so audit_reconcile reads the change as the migration's.
RECORD_NAMES_KEPT = register(
    EventType("record_names_kept", "{actor} kept the names on a retained record")
)
# Retention (#356): after the period the law keeps a record, an administrator replaces its names
# and addresses with a marker, with a reason; the record and its trail stay (ADR 0005).
RECORD_ANONYMISED = register(
    EventType(
        "record_anonymised",
        "{actor} anonymised a record whose keeping period is over",
        reason_required=True,
    )
)
# Trainings (#330): act 281/2002 Sb., § 14a(6) and act 78/2004 Sb., § 19 g). Recorded with the
# day, topic and trainer; withdrawn once, with a reason, when recorded in error.
TRAINING_RECORDED = register(
    EventType("training_recorded", "{actor} recorded a training of {user}")
)
# #518: a manager's own record counts once a second manager of the lab confirmed it.
TRAINING_CONFIRMED = register(
    EventType(
        "training_confirmed",
        "{actor} confirmed a training of {user}",
        reason_required=True,
    )
)
TRAINING_WITHDRAWN = register(
    EventType(
        "training_withdrawn",
        "{actor} withdrew a training of {user}",
        reason_required=True,
    )
)
# Preservation, batches and vials (#16, ADR 0008 amendment of 2026-10-19). Every event names
# the strain. A placement event holds the box and position; the timeline (#19) masks them
# for a regulated strain. A reveal holds no location at all.
BATCH_CREATED = register(EventType("batch_created", "{actor} preserved batch {number}"))
VIAL_CREATED = register(EventType("vial_created", "{actor} added vial {seq}"))
VIALS_CREATED = register(EventType("vials_created", "{actor} added {count} vials"))
VIAL_PLACED = register(EventType("vial_placed", "{actor} placed {subject}"))
VIALS_PLACED = register(EventType("vials_placed", "{actor} placed {count} vials"))
VIAL_MOVED = register(EventType("vial_moved", "{actor} moved {subject}"))
VIAL_STATUS_CHANGED = register(
    EventType("vial_status_changed", "{actor} set {subject} to {status}", reason_required=True)
)
VIAL_BARCODE_SET = register(EventType("vial_barcode_set", "{actor} set the barcode of {subject}"))
VIAL_LOCATION_REVEALED = register(
    EventType("vial_location_revealed", "{actor} revealed where {subject} is stored")
)
# #159: the loss of a VRAT or RAT vial was reported to the police (act 281/2002 Sb., § 5(5)).
# The event holds the report's id, the loss, the day and the police reference, which names no
# person.
VIAL_LOSS_REPORTED = register(
    EventType(
        "vial_loss_reported",
        "{actor} recorded that the loss of {subject} was reported to the police",
        reason_required=True,
    )
)
# #160: the destruction of a strain's vials, one record per strain per destruction. The strain is
# the subject; the event holds the record's id and number, the day, the method code, the vials
# and for a VRAT the witness by public id. The firm's name is left out: a sole trader's name
# names a person. Each vial records its own vial_status_changed with the record's reason, and the
# batch's summary is vials_destroyed.
DESTRUCTION_RECORDED = register(
    EventType(
        "destruction_recorded",
        "{actor} recorded the destruction of vials of the strain",
        reason_required=True,
    )
)
DESTRUCTION_CONFIRMED = register(
    EventType(
        "destruction_confirmed",
        "{actor} confirmed the destruction of vials of the strain",
        reason_required=True,
    )
)
DESTRUCTION_ENTERED_IN_ERROR = register(
    EventType(
        "destruction_entered_in_error",
        "{actor} entered a destruction record in error",
        reason_required=True,
    )
)
VIALS_DESTROYED = register(
    EventType("vials_destroyed", "{actor} destroyed {count} vials", reason_required=True)
)
# #171: the VRAT and RAT register. A workplace, a storage unit's workplace and a register
# keeper are set in the admin; a movement of vials writes a line on the sheet of its agent and
# workplace, and a keeper signs it. Line events hold the sheet, number, kind, quantities and
# vials, never the counterparty (it may name a person).
WORKPLACE_CREATED = register(EventType("workplace_created", "{actor} recorded a workplace"))
STORAGE_UNIT_WORKPLACE_SET = register(
    EventType("storage_unit_workplace_set", "{actor} set the workplace of {subject}")
)
REGISTER_KEEPER_DESIGNATED = register(
    EventType("register_keeper_designated", "{actor} designated {user} to keep the register")
)
REGISTER_KEEPER_ENDED = register(
    EventType("register_keeper_ended", "{actor} ended {user} keeping the register")
)
REGISTER_SHEET_OPENED = register(
    EventType("register_sheet_opened", "{actor} opened a register sheet")
)
REGISTER_SHEET_CLOSED = register(
    EventType("register_sheet_closed", "{actor} closed a register sheet")
)
REGISTER_LINE_WRITTEN = register(
    EventType("register_line_written", "{actor} wrote a register line")
)
REGISTER_LINE_SIGNED = register(EventType("register_line_signed", "{actor} signed a register line"))
# #355. A register book: opened with its first sheet, its opening page recorded, signed by a
# designated person, closed once, handed over to SÚJB once.
REGISTER_BOOK_OPENED = register(EventType("register_book_opened", "{actor} opened a register book"))
REGISTER_BOOK_OPENING_RECORDED = register(
    EventType("register_book_opening_recorded", "{actor} recorded a register book's opening page")
)
REGISTER_BOOK_SIGNED = register(
    EventType("register_book_signed", "{actor} signed a register book's opening page")
)
REGISTER_BOOK_STATUTORY_SIGNED = register(
    EventType(
        "register_book_statutory_signed",
        "{actor} signed a register book's opening page for the statutory body",
    )
)
STATUTORY_DESIGNATED = register(
    EventType("statutory_designated", "{actor} recorded a statutory representative")
)
STATUTORY_ENDED = register(EventType("statutory_ended", "{actor} ended a statutory representative"))
REGISTER_BOOK_CLOSED = register(EventType("register_book_closed", "{actor} closed a register book"))
REGISTER_BOOK_HANDED_OVER = register(
    EventType("register_book_handed_over", "{actor} recorded a register book's handover to SÚJB")
)
# #183. The GMO operating diary of an authorisation: opened, described once, entries written by
# a movement or by a person, signed by a register keeper, closed once with the final report.
GMO_DIARY_OPENED = register(EventType("gmo_diary_opened", "{actor} opened a GMO diary"))
GMO_DIARY_DESCRIBED = register(
    EventType("gmo_diary_described", "{actor} described the handling of a GMO diary")
)
GMO_DIARY_CLOSED = register(EventType("gmo_diary_closed", "{actor} closed a GMO diary"))
GMO_DIARY_ENTRY_WRITTEN = register(
    EventType("gmo_diary_entry_written", "{actor} wrote a GMO diary entry")
)
GMO_DIARY_ENTRY_SIGNED = register(
    EventType("gmo_diary_entry_signed", "{actor} signed a GMO diary entry")
)
# Checks of a batch and its release (#17, ADR 0008, D16). Every event names the strain. A batch
# moved by a check records its status change with the check's words as the reason.
BATCH_CHECK_RECORDED = register(
    EventType("batch_check_recorded", "{actor} recorded a {kind} check of {subject}")
)
BATCH_CHECK_ENTERED_IN_ERROR = register(
    EventType(
        "batch_check_entered_in_error",
        "{actor} entered a check of {subject} in error",
        reason_required=True,
    )
)
BATCH_STATUS_CHANGED = register(
    EventType("batch_status_changed", "{actor} set {subject} to {status}", reason_required=True)
)

# Distribution (#18, part A). A requester's and a signer's personal fields are recorded as
# "changed" (PERSONAL_FIELDS). A request spans strains, so its own events name none; each line
# event names its strain (ADR 0008, D13), and so does every vial event it causes.
REQUESTER_CREATED = register(EventType("requester_created", "{actor} added a requester"))
REQUESTER_CHANGED = register(EventType("requester_changed", "{actor} changed a requester"))
RECIPIENT_PERMIT_ADDED = register(
    EventType("recipient_permit_added", "{actor} recorded a recipient's {kind} {reference}")
)
RECIPIENT_PERMIT_ENDED = register(
    EventType("recipient_permit_ended", "{actor} ended a recipient's permit", reason_required=True)
)
REQUEST_SUBMITTED = register(EventType("request_submitted", "{actor} entered request {number}"))
REQUEST_LINE_ADDED = register(EventType("request_line_added", "{actor} asked for {quantity} vials"))
MTA_ACCEPTANCE_RECORDED = register(
    EventType("mta_acceptance_recorded", "{actor} recorded an acceptance of the MTA")
)
# #144: on the request line (its strain); a no also rejects the request (request_rejected).
DEPOSITOR_ANSWER_RECORDED = register(
    EventType("depositor_answer_recorded", "{actor} recorded the depositor's answer")
)
REQUEST_APPROVED = register(EventType("request_approved", "{actor} approved {subject}"))
# A manager approves again for findings that arose after the approval (#263, R-DIST-03).
REQUEST_APPROVED_AGAIN = register(
    EventType("request_approved_again", "{actor} approved {subject} again", reason_required=True)
)
REQUEST_LINE_RESERVED = register(
    EventType("request_line_reserved", "{actor} reserved vials for a request")
)
REQUEST_REJECTED = register(
    EventType("request_rejected", "{actor} rejected {subject}", reason_required=True)
)
REQUEST_CANCELLED = register(
    EventType("request_cancelled", "{actor} cancelled {subject}", reason_required=True)
)
REQUEST_LINE_RELEASED = register(
    EventType("request_line_released", "{actor} released the vials of a request")
)
# #88: the shipment's facts are on the request's event (the responsible person as "changed"),
# the vials it sent on each line's.
REQUEST_SHIPPED = register(EventType("request_shipped", "{actor} shipped {subject}"))
REQUEST_LINE_SHIPPED = register(
    EventType("request_line_shipped", "{actor} shipped the vials of a request")
)
# #89: a regulated request leaves in two steps. The preparation's facts are on its event (the
# responsible person as "changed"); the confirmation is request_shipped with both people and
# both times.
REQUEST_SHIPMENT_PREPARED = register(
    EventType("request_shipment_prepared", "{actor} prepared the shipment of {subject}")
)
REQUEST_SHIPMENT_WITHDRAWN = register(
    EventType(
        "request_shipment_withdrawn",
        "{actor} withdrew the prepared shipment of {subject}",
        reason_required=True,
    )
)
# #90: a document of a shipment, written as it ships. The event holds its id, kind and SHA-256,
# never the text: the text names the responsible person (ADR 0009).
SHIPMENT_DOCUMENT_GENERATED = register(
    EventType("shipment_document_generated", "{actor} generated the {kind} of a shipment")
)


@dataclass(frozen=True)
class RowAudit:
    """How the row trigger treats one table. Every column is in exactly one class.

    label: the stable name stored on every RowChange, kept when the table is renamed.
    pk: the primary key columns, stored as text (a JSON array when there are several).
    exclude: noise, never stored, in no INSERT, UPDATE or DELETE row.
    secret: values never stored either, but an UPDATE that changes one records
    the column with the marker SECRET_MARKER as its old and new value, so a
    password change leaves a row without the hash (audit migration 0006).
    personal: values that name or reach a person (names, email, username). Every
    INSERT, UPDATE and DELETE row stores the marker PERSONAL_MARKER in their
    place, so the trail shows that the column was set or changed, and erasing a
    person never needs to touch an audit row (audit migration 0010, #37).
    audited: the other columns, listed so that a new column fails the
    classification invariant until someone decides which list it belongs to.
    """

    label: str
    audited: tuple[str, ...]
    exclude: tuple[str, ...] = ()
    pk: tuple[str, ...] = ("id",)
    secret: tuple[str, ...] = ()
    personal: tuple[str, ...] = ()


# The value the row trigger stores for a changed secret column. Not a password (S105).
SECRET_MARKER = "redacted"  # noqa: S105
# The value the row trigger stores for a personal column, in every row that has the column.
PERSONAL_MARKER = "personal"


ROW_AUDITED_TABLES: dict[str, RowAudit] = {
    "users_user": RowAudit(
        label="users.user",
        # Ids, privilege flags and the join date say what happened to the account, not who
        # it is. They stay readable, and stay after an erasure.
        audited=(
            "id",
            "is_staff",
            "is_active",
            "is_superuser",
            "date_joined",
            "public_id",
            "erased_at",
        ),
        exclude=("last_login",),  # noise on every login
        secret=("password",),
        # The username is often a person's name or email address, so it is personal too.
        personal=("username", "first_name", "last_name", "email"),
    ),
    "labs_lab": RowAudit(
        label="labs.lab",
        # name and code name an organisational unit, not a person: the trail keeps their
        # values so old labels stay traceable. A lab is named after its field or unit;
        # a lab named after a person keeps that name in its history (ADR 0005, 2026-10-18).
        audited=("id", "public_id", "created_at", "updated_at", "name", "code"),
    ),
    "labs_membership": RowAudit(
        label="labs.membership",
        # Internal ids and a role: the person is reached only through users_user.
        audited=("id", "public_id", "created_at", "updated_at", "user_id", "lab_id", "role"),
    ),
    "taxonomy_taxon": RowAudit(
        label="taxonomy.taxon",
        # authority is a nomenclatural citation ("(Ehrenberg 1835) Cohn 1872"), part of the
        # published name, not a record about a person: its values stay in the trail.
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "name",
            "authority",
            "rank",
            "parent_id",
            "status",
            "accepted_id",
        ),
    ),
    "taxonomy_taxonidentifier": RowAudit(
        label="taxonomy.taxonidentifier",
        audited=("id", "public_id", "created_at", "updated_at", "taxon_id", "system", "value"),
    ),
    "strains_strain": RowAudit(
        label="strains.strain",
        # name_as_received, isolation_source: free text about the material, naming nobody.
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "accession_number",
            "accession_seq",
            "status",
            "name_as_received",
            "taxon_id",
            "risk_group",
            "animal_pathogenicity",
            "plant_pathogenicity",
            "isolation_source",
            "country_of_origin",
            "isolation_date",
            # #70: the number in the catalogue it was imported from, when it had another form.
            "former_number",
            # #174: what the current risk group rests on, free text naming nobody, and when it
            # was set. #169: the entry of annex 7 of government order 361/2007 Sb. the basis was
            # read in, where it was read in one.
            "risk_group_basis",
            "risk_group_set_at",
            "risk_group_entry_id",
            "growth_medium_id",
            "growth_temperature_low_c",
            "growth_temperature_high_c",
            "growth_atmosphere",
            # #20: the deaccession. The reason is free text that names nobody; the person is a
            # user id.
            "deaccessioned_at",
            "deaccessioned_by_id",
            "deaccession_cause",
            "deaccession_reason",
            "final_use",
        ),
    ),
    # #79. The name and the reference of a medium name no person.
    "growth_growthmedium": RowAudit(
        label="growth.growthmedium",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "name",
            "composition_reference",
            "retired_at",
        ),
    ),
    # A counter changed outside the accession service would hand out a number twice.
    "strains_straincounter": RowAudit(
        label="strains.straincounter", audited=("lab_id", "last_seq"), pk=("lab_id",)
    ),
    "strains_strainidentification": RowAudit(
        label="strains.strainidentification",
        # method and reason: free text that names nobody.
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "strain_id",
            "taxon_id",
            "identified_on",
            "method",
            "reason",
            "is_current",
        ),
    ),
    "strains_strainrestriction": RowAudit(
        label="strains.strainrestriction",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "strain_id",
            "kind",
            "reference",
            # #169: the entry of the official list the reference names, where a list has it.
            "list_entry_id",
            "act",
            "gmo_category",
            "ended_at",
            "end_reason",
            # #181: a RAT culture from a diagnostic sample, held without a notice.
            "diagnostic_culture",
            # #182: the GMO of the lab's list a GMO restriction points to.
            "gmo_id",
        ),
    ),
    # #105. The reasons are free text that names nobody; the people are user ids.
    "strains_restrictionendproposal": RowAudit(
        label="strains.restrictionendproposal",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "restriction_id",
            "reason",
            "proposed_by_id",
            "proposed_at",
            "confirmed_by_id",
            "confirmed_at",
            "withdrawn_by_id",
            "withdrawn_at",
            "withdraw_reason",
        ),
    ),
    # #174. The basis and the reasons are free text that names nobody; the people are user ids.
    "strains_riskgroupproposal": RowAudit(
        label="strains.riskgroupproposal",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "strain_id",
            "risk_group",
            "from_risk_group",
            "basis",
            # #169: the entry of annex 7 the basis was read in, where it was read in one.
            "basis_entry_id",
            "reason",
            "proposed_by_id",
            "proposed_at",
            "confirmed_by_id",
            "confirmed_at",
            "withdrawn_by_id",
            "withdrawn_at",
            "withdraw_reason",
        ),
    ),
    # #20. The reasons are free text that names nobody; the people are user ids.
    "strains_straindeaccessionproposal": RowAudit(
        label="strains.straindeaccessionproposal",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "strain_id",
            "cause",
            "reason",
            "final_use",
            "proposed_by_id",
            "proposed_at",
            "confirmed_by_id",
            "confirmed_at",
            "withdrawn_by_id",
            "withdrawn_at",
            "withdraw_reason",
        ),
    ),
    "storage_boxtype": RowAudit(
        label="storage.boxtype",
        audited=("id", "public_id", "created_at", "updated_at", "name", "rows", "cols"),
    ),
    "storage_storageunit": RowAudit(
        label="storage.storageunit",
        # path is derived from parent_id by the trigger, but a move shows in it: kept.
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "kind",
            "name",
            "parent_id",
            "slot",
            "barcode",
            "status",
            "retired_at",
            "box_type_id",
            "rows",
            "cols",
            "temperature_c",
            "max_risk_group",
            "path",
            "workplace_id",
        ),
    ),
    "biosafety_labauthorisation": RowAudit(
        label="biosafety.labauthorisation",
        # end_reason is free text that names nobody, like every reason (ADR 0005, 2026-10-18).
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "kind",
            "issuer",
            "permit_reference",
            "valid_from",
            "expires_on",
            "ended_on",
            "end_reason",
            "destruction_method",
        ),
    ),
    "biosafety_permitagent": RowAudit(
        label="biosafety.permitagent",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "authorisation_id",
            "list_entry_id",
            "quantity",
            "unit",
        ),
    ),
    # #181: RAT notices, their agents and diagnostic designations. Reasons name nobody.
    "biosafety_ratnotice": RowAudit(
        label="biosafety.ratnotice",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "workplace_id",
            "notified_on",
            "reference",
            "ended_on",
            "end_reason",
        ),
    ),
    "biosafety_healthnotice": RowAudit(
        label="biosafety.healthnotice",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "workplace_id",
            "notified_on",
            "reference",
            "authority",
            "highest_group",
            "ended_on",
            "end_reason",
        ),
    ),
    "biosafety_ratnoticeagent": RowAudit(
        label="biosafety.ratnoticeagent",
        audited=("id", "public_id", "created_at", "updated_at", "notice_id", "list_entry_id"),
    ),
    "biosafety_diagnosticdesignation": RowAudit(
        label="biosafety.diagnosticdesignation",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "workplace_id",
            "basis",
            "valid_from",
            "ended_on",
            "end_reason",
        ),
    ),
    # #182: GMO authorisations, their GMOs and a permit's renewals. Reasons name nobody.
    "biosafety_labgmo": RowAudit(
        label="biosafety.labgmo",
        audited=("id", "public_id", "created_at", "updated_at", "lab_id", "name"),
    ),
    "biosafety_gmoauthorisation": RowAudit(
        label="biosafety.gmoauthorisation",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "workplace_id",
            "kind",
            "category",
            "reference",
            "filed_on",
            "consent_on",
            "effective_on",
            "expires_on",
            "ended_on",
            "end_reason",
        ),
    ),
    "biosafety_gmoorganism": RowAudit(
        label="biosafety.gmoorganism",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "authorisation_id",
            "gmo_id",
            "category",
            "added_on",
            "risk_assessment",
        ),
    ),
    "biosafety_gmopermitrenewal": RowAudit(
        label="biosafety.gmopermitrenewal",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "authorisation_id",
            "requested_on",
            "decided_on",
            "renewed_until",
        ),
    ),
    # #354: the final report sent to the ministry; the name of who recorded it is personal.
    "biosafety_gmofinalreport": RowAudit(
        label="biosafety.gmofinalreport",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "authorisation_id",
            "sent_on",
            "reference",
            "recorded_by_id",
        ),
        personal=("recorded_by_name",),
    ),
    # Deposits (#10, #12). The depositor holds ids and its institution, an organisation; the
    # person is in deposits_contact (NOT_ROW_AUDITED). Notes and reasons name nobody.
    "deposits_depositor": RowAudit(
        label="deposits.depositor",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "contact_id",
            "institution",
        ),
    ),
    "deposits_mtatemplate": RowAudit(
        label="deposits.mtatemplate",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "code",
            "version",
            "title",
            "text",
            "text_sha256",
        ),
    ),
    "deposits_deposit": RowAudit(
        label="deposits.deposit",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "depositor_id",
            "status",
            "received_on",
            "condition",
            "condition_note",
            "name_as_received",
            "depositor_passages",
            "strain_id",
            "decided_at",
            "rejection_reason",
            "sent_from",
            "restrictions_stated",
            "stated_vrat_id",
            "stated_quarantine_pest_id",
        ),
    ),
    "deposits_depositterms": RowAudit(
        label="deposits.depositterms",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "deposit_id",
            "version",
            "is_active",
            "mta_id",
            "abs_scope",
            "country_of_origin",
            "collection_date",
            "pic_reference",
            "mat_reference",
            "ircc",
            "permit_reference",
            "mat_uses",
            "reason",
        ),
    ),
    "deposits_termsuse": RowAudit(
        label="deposits.termsuse", audited=("id", "terms_id", "use", "decision")
    ),
    "lineage_passage": RowAudit(
        label="lineage.passage",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "strain_id",
            "number",
            "source_deposit_id",
            "source_passage_id",
            "source_vial_id",
            "growth_medium_id",
            "growth_temperature_low_c",
            "growth_temperature_high_c",
            "growth_atmosphere",
        ),
    ),
    # #16. Free text (the protectant) names nobody; placed_by and removed_by are internal
    # user ids, the person is reached only through users_user.
    "lineage_batch": RowAudit(
        label="lineage.batch",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "strain_id",
            "passage_id",
            "number",
            "method",
            "cryoprotectant",
            "preserved_on",
            "vial_count_created",
            "purpose",
            "status",
            "status_reason",
            "status_changed_at",
        ),
    ),
    # #17. Method details, notes and reasons are free text that names nobody; performed_by is
    # an internal user id, the person is reached only through users_user.
    "lineage_batchcheck": RowAudit(
        label="lineage.batchcheck",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "batch_id",
            "kind",
            "stage",
            "checked_on",
            "performed_by_id",
            "method",
            "method_detail",
            "result",
            "value",
            "unit",
            "vial_id",
            "note",
            "status",
            "supersedes_id",
            "reason",
        ),
    ),
    "lineage_vial": RowAudit(
        label="lineage.vial",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "batch_id",
            "seq",
            "barcode",
            "status",
            "status_changed_at",
        ),
    ),
    "lineage_vialplacement": RowAudit(
        label="lineage.vialplacement",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "vial_id",
            "box_id",
            "row",
            "col",
            "placed_at",
            "placed_by_id",
            "removed_at",
            "removed_by_id",
            "removal_reason",
        ),
    ),
    # #159. The police reference names no person; recorded_by is an internal user id, the
    # person is reached only through users_user.
    "lineage_vialescapenotice": RowAudit(
        label="lineage.vialescapenotice",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "vial_id",
            "lost_at",
            "authority",
            "notified_on",
            "reference",
            "recorded_by_id",
            "recorded_at",
        ),
    ),
    # #162. ÚKZÚZ's reference names no person; the recorder's name is personal (#351).
    # #162: the day the notices of the end start, written once by lineage 0028.
    "lineage_quarantineendwatch": RowAudit(
        label="lineage.quarantineendwatch",
        audited=("id", "since"),
    ),
    "lineage_quarantineendnotice": RowAudit(
        label="lineage.quarantineendnotice",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "occasion",
            "authorisation_id",
            "strain_id",
            "notified_on",
            "reference",
            "recorded_by_id",
            "recorded_at",
        ),
        personal=("recorded_by_name",),
    ),
    "lineage_viallossreport": RowAudit(
        label="lineage.viallossreport",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "vial_id",
            "lost_at",
            "reported_on",
            "reference",
            "recorded_by_id",
            "recorded_at",
        ),
    ),
    # #160. Users are internal ids. The firm's name may be a sole trader's, so it is personal;
    # the method, verification, run, handover document and reasons name nobody.
    "lineage_destructionrecord": RowAudit(
        label="lineage.destructionrecord",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "strain_id",
            "year",
            "number",
            "destroyed_on",
            "method",
            "method_detail",
            "verification",
            "handover_document",
            "inactivated_in_lab",
            "run",
            "reason",
            "witness_id",
            "authorisation_id",
            "recorded_by_id",
            "recorded_at",
            "confirmed_by_id",
            "confirmed_at",
            "completed_at",
            "status",
            "error_reason",
            "entered_in_error_by_id",
            "entered_in_error_at",
        ),
        personal=(
            "contractor",
            "recorded_by_name",
            "witness_name",
            "confirmed_by_name",
            "entered_in_error_by_name",
        ),
    ),
    "lineage_destructionvial": RowAudit(
        label="lineage.destructionvial", audited=("id", "lab_id", "record_id", "vial_id")
    ),
    # ADR 0009: who may see regulated locations. Ids, times and reasons that name nobody.
    # The second factor (#176). The key material and the codes are secret columns: a change
    # leaves a marker, never a value.
    # The sign count, the last use and updated_at change with every key sign-in, like a TOTP
    # device's last step: noise, excluded (#333). A key's guard (users 0009) keeps the count from
    # going down; its enrolment, rename and removal keep their rows and events.
    "users_securitykey": RowAudit(
        label="users.securitykey",
        audited=(
            "id",
            "public_id",
            "created_at",
            "user_id",
            "transports",
            "name",
        ),
        exclude=("sign_count", "last_used_at", "updated_at"),
        secret=("credential_id", "public_key"),
    ),
    "users_totpdevice": RowAudit(
        label="users.totpdevice",
        audited=("id", "user_id", "created_at"),
        exclude=("last_step", "last_used_at"),
        secret=("secret",),
    ),
    "users_recoverycode": RowAudit(
        label="users.recoverycode",
        audited=("id", "user_id", "created_at", "used_at"),
        secret=("code_hash",),
    ),
    "users_enrolmentcode": RowAudit(
        label="users.enrolmentcode",
        audited=(
            "id",
            "user_id",
            "lab_id",
            "issued_by_id",
            "reason",
            "created_at",
            "expires_at",
            "used_at",
        ),
        secret=("code_hash",),
    ),
    "users_factorreset": RowAudit(
        label="users.factorreset",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "user_id",
            "lab_id",
            "proposed_by_id",
            "reason",
            "confirmed_by_id",
            "confirmed_at",
            "confirm_reason",
            "withdrawn_by_id",
            "withdrawn_at",
            "withdraw_reason",
        ),
    ),
    "labs_locationgrant": RowAudit(
        label="labs.locationgrant",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "user_id",
            "granted_by_id",
            "reason",
            "confirmed_at",
            "confirmed_by_id",
            "revoked_at",
            "revoked_by_id",
            "revoke_reason",
        ),
    ),
    # ADR 0009 amendment of 2026-11-03: who is on the VRAT access list. Ids, times and reasons
    # that name nobody; the person is reached only through users_user.
    # #171. A workplace names a place, never a person; a register keeper is a user id and a
    # reason that names nobody, like a VRAT access entry.
    "labs_workplace": RowAudit(
        label="labs.workplace",
        audited=("id", "public_id", "created_at", "updated_at", "lab_id", "name", "location"),
    ),
    "labs_registerkeeper": RowAudit(
        label="labs.registerkeeper",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "user_id",
            "designated_by_id",
            "reason",
            "ended_at",
            "ended_by_id",
            "end_reason",
        ),
    ),
    # #171. The register: sheets and their lines. The counterparty of a line may be a natural
    # person who requested material (a requester of legal form "natural person"): personal.
    "lineage_registersheet": RowAudit(
        label="lineage.registersheet",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "workplace_id",
            "book",
            "list_entry_id",
            "agent_key",
            "agent_name",
            "unit",
            "ordinal",
            "closed_at",
            "register_book_id",
        ),
    ),
    # #355. The register books: the opening page, the close, the handover; the designated
    # persons who signed a book. Names and addresses are personal (#351).
    "lineage_registerbook": RowAudit(
        label="lineage.registerbook",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "workplace_id",
            "book",
            "number",
            "holder_name",
            "holder_seat",
            "holder_ico",
            "records_from",
            "recorded_by_id",
            "closed_on",
            "close_reason",
            "last_record_on",
            "closed_by_id",
            "keep_until",
            "handed_over_on",
            "handover_reference",
            "handed_over_by_id",
            "statutory_by_id",
            "statutory_signed_at",
        ),
        personal=(
            "statutory_name",
            "statutory_address",
            "recorded_by_name",
            "closed_by_name",
            "handed_over_by_name",
        ),
    ),
    "lineage_statutoryrepresentative": RowAudit(
        label="lineage.statutoryrepresentative",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "user_id",
            "designated_by_id",
            "reason",
            "ended_at",
            "ended_by_id",
            "end_reason",
        ),
    ),
    "lineage_registerbookkeeper": RowAudit(
        label="lineage.registerbookkeeper",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "register_book_id",
            "user_id",
            "signed_at",
        ),
        personal=("name", "address"),
    ),
    # #183. The GMO operating diary and its entries.
    "lineage_gmodiary": RowAudit(
        label="lineage.gmodiary",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "authorisation_id",
            "description",
            "described_by_id",
            "closed_on",
            "final_report",
            "assessment",
            "closed_by_id",
            "keep_until",
        ),
        personal=("described_by_name", "closed_by_name"),
    ),
    "lineage_gmodiaryentry": RowAudit(
        label="lineage.gmodiaryentry",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "diary_id",
            "number",
            "kind",
            "entered_on",
            "text",
            "result",
            "reason",
            "occurred_on",
            "strain_id",
            "gmo_id",
            "vials",
            "received",
            "corrects_id",
            "decided_by_id",
            "written_by_id",
            "signed_by_id",
            "signed_at",
        ),
        personal=("decided_by_name", "written_by_name", "signed_by_name"),
    ),
    "lineage_registerline": RowAudit(
        label="lineage.registerline",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "sheet_id",
            "number",
            "kind",
            "entered_on",
            "received",
            "issued",
            "stock",
            "vials",
            "document",
            "note",
            "corrects_id",
            "written_by_id",
            "signed_by_id",
            "signed_at",
        ),
        personal=("counterparty", "written_by_name", "signed_by_name"),
    ),
    "labs_vrataccess": RowAudit(
        label="labs.vrataccess",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "workplace_id",
            "user_id",
            "granted_by_id",
            "reason",
            "ended_at",
            "ended_by_id",
            "end_reason",
            "confirmed_at",
            "confirmed_by_id",
        ),
        personal=(
            "person_name",
            "granted_by_name",
            "ended_by_name",
        ),
    ),
    # #330. A training names its person and who recorded and withdrew it, kept as they were.
    "labs_training": RowAudit(
        label="labs.training",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "user_id",
            "kind",
            "trained_on",
            "topic",
            "recorded_by_id",
            "withdrawn_at",
            "withdrawn_by_id",
            "withdraw_reason",
            "confirmed_at",
            "confirmed_by_id",
        ),
        personal=("person_name", "trainer", "recorded_by_name", "withdrawn_by_name"),
    ),
    # #18. The requester holds ids and its institution, an organisation, with the institution's
    # registered office (seat, #90) as the business register publishes it; the responsible
    # scientist and the delivery address are its contact (NOT_ROW_AUDITED). Evidence, end use,
    # covers and reasons are free text that names nobody; user ids reach people only through
    # users_user.
    "distribution_requester": RowAudit(
        label="distribution.requester",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "contact_id",
            "institution",
            "legal_form",
            "registration_number",
            "seat",
            "country",
            "lab_evidence",
            "lab_confirmed_on",
        ),
    ),
    "distribution_document": RowAudit(
        label="distribution.document",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "content_type",
            "size_bytes",
            "sha256",
        ),
        # The file itself: its SHA-256 is audited, the bytes would flood the trail.
        exclude=("content",),
    ),
    "distribution_recipientpermit": RowAudit(
        label="distribution.recipientpermit",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "requester_id",
            "kind",
            "issuer",
            "issuer_country",
            "reference",
            "valid_from",
            "expires_on",
            "covers",
            "quantity_allowed",
            "sendings_allowed",
            "endorsement_reference",
            "endorsed_on",
            "gmo_category",
            "risk_group",
            "document_id",
            "ended_on",
            "end_reason",
        ),
    ),
    "distribution_distributionrequest": RowAudit(
        label="distribution.distributionrequest",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "year",
            "number",
            "requester_id",
            "destination_country",
            "use",
            "end_use",
            "containment_level",
            "status",
            "submitted_by_id",
            "decided_by_id",
            "decided_at",
            "decision_reason",
            "cancelled_by_id",
            "cancelled_at",
            "cancel_reason",
        ),
    ),
    # A counter changed outside the services would hand out a request number twice.
    "distribution_requestcounter": RowAudit(
        label="distribution.requestcounter", audited=("id", "lab_id", "year", "last_number")
    ),
    "distribution_requestline": RowAudit(
        label="distribution.requestline",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "request_id",
            "strain_id",
            "quantity",
            "terms_id",
            "mta_id",
        ),
    ),
    "distribution_linepermit": RowAudit(
        label="distribution.linepermit", audited=("id", "line_id", "permit_id")
    ),
    "distribution_findingdecision": RowAudit(
        label="distribution.findingdecision",
        audited=("id", "request_id", "key", "decided_by_id", "decided_at", "reason"),
    ),
    "distribution_mtaacceptance": RowAudit(
        label="distribution.mtaacceptance",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "request_id",
            "mta_id",
            "signer_id",
            "signer_role",
            "authorised_signatory",
            "accepted_on",
            "document_id",
        ),
    ),
    # #144: what the depositor answered for a use on request. The note names nobody; the file
    # is a distribution_document (its bytes excluded there).
    "distribution_depositoranswer": RowAudit(
        label="distribution.depositoranswer",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "line_id",
            "agreed",
            "answered_on",
            "note",
            "document_id",
            "recorded_by_id",
            "recorded_at",
        ),
    ),
    "distribution_vialreservation": RowAudit(
        label="distribution.vialreservation",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "line_id",
            "vial_id",
            "reserved_at",
            "reserved_by_id",
            "ended_at",
            "ended_by_id",
            "end_reason",
        ),
    ),
    # #88. The responsible person and the phone are its contact (NOT_ROW_AUDITED); the basis
    # note is free text that names nobody; carrier and tracking number name no person.
    "distribution_shipment": RowAudit(
        label="distribution.shipment",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "request_id",
            "transport_class",
            "classification_basis",
            "basis_note",
            "classified_by_id",
            "classified_at",
            "packing_instruction",
            "coolant",
            "coolant_kg",
            "responsible_id",
            "carrier",
            "tracking_number",
            "shipped_by_id",
            "shipped_at",
            "preparation_id",
        ),
    ),
    # #89. The responsible person is its contact (NOT_ROW_AUDITED); the basis note and the
    # withdrawal reason are free text that names nobody.
    "distribution_shipmentpreparation": RowAudit(
        label="distribution.shipmentpreparation",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "request_id",
            "transport_class",
            "classification_basis",
            "basis_note",
            "packing_instruction",
            "coolant",
            "coolant_kg",
            "responsible_id",
            "carrier",
            "tracking_number",
            "prepared_by_id",
            "prepared_at",
            "withdrawn_by_id",
            "withdrawn_at",
            "withdraw_reason",
            "carrier_informed_on",
            "carrier_information",
        ),
    ),
    # #172: the notice of a border crossing; the recorder's name is personal (#351).
    "distribution_bordernotice": RowAudit(
        label="distribution.bordernotice",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "kind",
            "request_id",
            "deposit_id",
            "notified_on",
            "reference",
            "content",
            "last_day",
            "late",
            "recorded_by_id",
            "recorded_at",
        ),
        personal=("recorded_by_name",),
    ),
    "distribution_shipmentvial": RowAudit(
        label="distribution.shipmentvial", audited=("id", "shipment_id", "line_id", "vial_id")
    ),
    # #90. The text names the responsible person and the delivery address: personal, so the
    # trail holds the marker and the SHA-256, never the text.
    "distribution_shipmentdocument": RowAudit(
        label="distribution.shipmentdocument",
        audited=(
            "id",
            "public_id",
            "created_at",
            "updated_at",
            "lab_id",
            "shipment_id",
            "kind",
            "line_id",
            "text_sha256",
        ),
        personal=("text",),
    ),
}


# The columns of deposits_contact: all of them name or reach a person.
CONTACT_PERSONAL = ("name", "email", "postal_address", "phone")
# What a service event records for a personal field that was set or changed, never the value.
PERSONAL_CHANGED = "changed"
# The personal fields of each event subject type. record_event() and record_batch() write
# PERSONAL_CHANGED in their place, whatever the service passed (cultures.audit.events).
PERSONAL_FIELDS: dict[str, tuple[str, ...]] = {
    "user": ROW_AUDITED_TABLES["users_user"].personal,
    # A contact's values, also in the events of the depositor that holds it (ADR 0008, D11).
    "contact": CONTACT_PERSONAL,
    "depositor": CONTACT_PERSONAL,
    # A requester's responsible scientist and delivery address, an MTA's signer (#18), the
    # responsible person of a shipment (#88) and of a prepared one (#89).
    "requester": CONTACT_PERSONAL,
    "mta_acceptance": ("signer",),
    "distribution_request": ("responsible",),
}


# Tables of the project's apps that the row trigger does not watch, each with the reason.
# tests/test_invariants.py walks every table of the project's models: each one is in
# ROW_AUDITED_TABLES or here, so a new table needs a decision before it ships.
NOT_ROW_AUDITED: dict[str, str] = {
    "audit_auditevent": "the service events themselves: append-only, never changed",
    "audit_rowchange": "the row changes themselves: written only by the row trigger",
    "audit_chainanchor": (
        "the stamped heads of the hash chains (ADR 0009, #175): a row id, a hash, a time and "
        "the authority's token, written only by audit_chain_anchor_record and never changed. "
        "Nothing about a person can reach it"
    ),
    "users_user_groups": (
        "Django groups grant nothing here: rights come from lab roles (ADR 0006), and the "
        "user admin offers no groups"
    ),
    "users_user_user_permissions": (
        "per-user Django permissions are not used and the user admin offers none"
    ),
    "users_session": (
        "the session store (#460): a key, the signed session data, its expiry and the signed-in "
        "user, written at sign-in and on many requests after it. An erasure and a factor reset "
        "end a user's sessions and record how many in their own events"
    ),
    "users_loginfailures": (
        "login failure counters: HMAC keys, windows and counts, no record of anyone. A row "
        "change per failed login would flood the trail. Staff clears are service events"
    ),
    "biosafety_regulatorylist": (
        "a reading of an official list (#169): loaded from a data file whose SHA-256 the row "
        "carries, never edited, never deleted (the guards of biosafety 0005). The load is a "
        "service event (regulatory_list_loaded), and the one update a row takes is losing "
        "is_current to its successor"
    ),
    "biosafety_regulatorylistentry": (
        "the entries of such a reading (#169): inserted with their list, never updated, never "
        "deleted. A row change per entry would put a thousand rows in the trail for every "
        "load and say nothing the list row's checksum does not"
    ),
    "biosafety_categoryaentry": (
        "what the ADR table of Category A says of each of its entries (#401): inserted with its "
        "entry, never updated, never deleted (biosafety 0019), covered by the list row's "
        "checksum like the entries"
    ),
    "deposits_contact": (
        "names, e-mail and postal addresses of people (ADR 0008, D11): kept out of every "
        "append-only row, so an erasure needs no audit row changed. Its services record "
        "events with the fields as changed"
    ),
}
