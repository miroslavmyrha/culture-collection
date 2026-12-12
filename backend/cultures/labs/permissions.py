"""Lab roles and what each may do, in code (ADR 0006).

Roles are ordered: viewer < technician < curator < manager. Each role has the
permissions of every role below it plus its own, so the map is cumulative by
construction: GRANTS lists only what a role adds.

Enforced today: view the lab and its members, manage members (#9), view strains
and manage them (#11), view and manage depositors and deposits, publish MTA
versions (#10, #12), view and manage storage (#14), handle vials (#16), release
and hold batches (#17), read, enter and decide requests (#18), read the lab's permits (#82),
deaccession strains (#20), read who revealed regulated locations (#83), read the lab's vials
by state (#81), confirm the destruction of a regulated strain's vials (#160), confirm a lower
risk group (#174), see where a classification disagrees with the official lists (#169).
The others are named now so later features plug into the same map instead of inventing their
own checks.
"""

from enum import StrEnum

from django.db import models


class Role(models.TextChoices):
    VIEWER = "viewer"
    TECHNICIAN = "technician"
    CURATOR = "curator"
    MANAGER = "manager"


# Lowest first. The order is the rank: a role outranks every role before it.
ROLES: tuple[Role, ...] = (Role.VIEWER, Role.TECHNICIAN, Role.CURATOR, Role.MANAGER)
RANK: dict[Role, int] = {role: rank for rank, role in enumerate(ROLES)}


class Perm(StrEnum):
    # #9: labs and members
    VIEW_LAB = "labs.view_lab"
    VIEW_MEMBERS = "labs.view_members"
    MANAGE_MEMBERS = "labs.manage_members"
    # #11: strains. Viewing them and their restrictions; creating, reclassifying, changing
    # the risk group or the restrictions.
    VIEW_STRAINS = "strains.view"
    # #79: the lab's list of growth media. Everyone who sees strains reads it; curators add,
    # rename and retire media, because a medium names what the strains are grown on.
    MANAGE_MEDIA = "growth.manage_media"
    # Later features check these through the same map.
    HANDLE_VIALS = "vials.handle"
    # #14: storage. Viewing the units; adding, changing, moving and retiring them. The tree
    # carries the risk group caps of ADR 0009, so it is the curators' (vials are placed in it
    # by technicians, #15).
    VIEW_STORAGE = "storage.view"
    MANAGE_STORAGE = "storage.manage"
    MANAGE_STRAINS = "strains.manage"  # #11
    # #105: confirming that a restriction ends, which another person proposed. Ending one takes
    # a strain out of the rules of a regulated agent (ADR 0009), so it is a manager's, like
    # approving a regulated line.
    CONFIRM_RESTRICTION_END = "strains.confirm_restriction_end"
    # #20: confirming the deaccession of a regulated strain, which another person proposed. It
    # ends the strain's requests and marks its vials for destruction, and removing a regulated
    # agent from the inventory takes two people (WHO Laboratory biosecurity guidance, 2024,
    # p. 31): a manager's, like confirming the end of a restriction. A strain that is not
    # regulated is deaccessioned by one person who manages strains (curator and up).
    CONFIRM_DEACCESSION = "strains.confirm_deaccession"
    # #174: confirming a lower risk group, which another person proposed. A lower group relaxes
    # the shipment class, the containment the requester must declare and the box a vial may sit
    # in (ADR 0009), so it is a manager's, like the end of a restriction. It has its own code and
    # does not come with strains.confirm_restriction_end: the two confirmations are different
    # acts, and the refusal says which one.
    CONFIRM_RISK_GROUP = "strains.confirm_risk_group"
    # #160: confirming the destruction record of a regulated strain, which another person
    # recorded: its vials are destroyed only then (ADR 0009, decision Q2 of the destruction study:
    # "a manager other than the one who recorded it, as the deaccession"). Recording a
    # destruction is bench work (HANDLE_VIALS).
    CONFIRM_DESTRUCTION = "vials.confirm_destruction"
    # #10 and #12: depositors (with their contacts), deposits and their terms. Reading them
    # shows personal contacts, so it is not a viewer's permission (ADR 0008, 2026-10-19).
    VIEW_DEPOSITS = "deposits.view"
    # #19: a strain's terms of use, every version, with its MTA by code and version. They name
    # no person and decide what a strain may be used for, which every role that sees the strain
    # asks (#78): a viewer's permission, apart from the deposit and its depositor.
    VIEW_TERMS = "deposits.view_terms"
    MANAGE_DEPOSITS = "deposits.manage"
    # Publishing an MTA template version: a legal text the lab signs up to.
    MANAGE_MTA = "deposits.manage_mta"
    # #18: requests, their lines, findings and reserved vials (no place, no person); the
    # requesters with their contacts, permits and documents (they reach people); entering
    # requests and requesters and deciding on them; approving over a finding that needs a
    # manager, a regulated line above all (ADR 0009).
    VIEW_DISTRIBUTION = "distribution.view"
    VIEW_REQUESTERS = "distribution.view_requesters"
    MANAGE_DISTRIBUTION = "distribution.manage"
    APPROVE_REGULATED = "distribution.approve_regulated"
    # #17: releasing a batch for use, or holding it. Recording its checks is bench work
    # (HANDLE_VIALS); deciding on them is the curators' (ADR 0008, D16).
    RELEASE_BATCHES = "batches.release"
    # #82: reading the lab's permits (biosafety.LabAuthorisation) and when they expire. Staff
    # record and end them in Django admin; managers answer to the authority for them, as they do
    # for a regulated approval, so the list is theirs.
    VIEW_LAB_PERMITS = "biosafety.view_permits"
    # #83: reading the lab's reveals of regulated locations (vial_location_revealed): who, which
    # vial, when, never the place. Managers grant and revoke the location grant
    # (labs.manage_members), so they read what the holders did with it. Holding the grant does
    # not give this, and this does not give the grant (ADR 0009).
    VIEW_REVEALS = "vials.view_reveals"
    # #81: the lab's vials by state on Home. Managers answer for the stock of the lab, so the
    # figures are theirs; every role that sees strains already reads the lab's batches by status
    # and the vials available there (VIEW_STRAINS). A count names no place.
    VIEW_LAB_FIGURES = "labs.view_figures"
    # #169: reading which strains of the lab are classified otherwise than the official
    # lists say. Managers answer to the authority for the classification, as they do for the
    # lab's permits, and only a person settles a disagreement, so the list is theirs. It
    # reads strains every role already sees, gathered into a question.
    VIEW_LIST_DISAGREEMENTS = "strains.view_list_disagreements"
    # #70: importing an existing catalogue, many strains at once with a reason. Managers answer
    # for what enters the collection in bulk; each row still passes the curators' own gates.
    IMPORT_CATALOGUE = "strains.import_catalogue"
    # #171: reading the lab's VRAT and RAT register, its sheets and lines. Curators and managers
    # answer for the stock; a register keeper of any role reads it too, to sign (the keeper is
    # a person, never a role, like the location grant).
    VIEW_REGISTER = "vials.view_register"


# What each role adds to the roles below it.
GRANTS: dict[Role, frozenset[Perm]] = {
    Role.VIEWER: frozenset(
        {
            Perm.VIEW_LAB,
            Perm.VIEW_MEMBERS,
            Perm.VIEW_STRAINS,
            Perm.VIEW_STORAGE,
            Perm.VIEW_DISTRIBUTION,
            Perm.VIEW_TERMS,
        }
    ),
    Role.TECHNICIAN: frozenset({Perm.HANDLE_VIALS}),
    Role.CURATOR: frozenset(
        {
            Perm.MANAGE_STRAINS,
            Perm.MANAGE_MEDIA,
            Perm.MANAGE_STORAGE,
            Perm.VIEW_DEPOSITS,
            Perm.MANAGE_DEPOSITS,
            Perm.VIEW_REQUESTERS,
            Perm.MANAGE_DISTRIBUTION,
            Perm.RELEASE_BATCHES,
            Perm.VIEW_REGISTER,
        }
    ),
    Role.MANAGER: frozenset(
        {
            Perm.MANAGE_MEMBERS,
            Perm.MANAGE_MTA,
            Perm.APPROVE_REGULATED,
            Perm.CONFIRM_RESTRICTION_END,
            Perm.CONFIRM_DEACCESSION,
            Perm.CONFIRM_RISK_GROUP,
            Perm.CONFIRM_DESTRUCTION,
            Perm.VIEW_LAB_PERMITS,
            Perm.VIEW_REVEALS,
            Perm.VIEW_LAB_FIGURES,
            Perm.VIEW_LIST_DISAGREEMENTS,
            Perm.IMPORT_CATALOGUE,
        }
    ),
}


def _cumulative() -> dict[Role, frozenset[Perm]]:
    perms: dict[Role, frozenset[Perm]] = {}
    held: frozenset[Perm] = frozenset()
    for role in ROLES:
        held |= GRANTS[role]
        perms[role] = held
    return perms


ROLE_PERMS: dict[Role, frozenset[Perm]] = _cumulative()


def role_has(role: Role, perm: Perm) -> bool:
    return perm in ROLE_PERMS[role]


def outranks(role: Role, other: Role) -> bool:
    """True when role is strictly above other."""
    return RANK[role] > RANK[other]


def may_grant(granter: Role, role: Role) -> bool:
    """A member manager grants at most their own role, never above it."""
    return role_has(granter, Perm.MANAGE_MEMBERS) and not outranks(role, granter)
