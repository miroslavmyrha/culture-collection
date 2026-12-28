"""Development data to work with by hand: labs, users in every role, taxa, permits, strains
and storage.

    DEV_PASSWORD=... python manage.py seed_dev [--password ...] [--force]

Refused unless DEBUG is on and the settings module is the development one
(config.settings.local sets DEV_DATA_ALLOWED, production sets it off), so it
never runs against production. Refused also when the database holds a lab that
neither this command nor seed_e2e created (its lab_created event names another
actor): that database holds someone's data. --force adds the development data
next to it. Nothing the command did not create is changed, except that a lab
with one of its codes is used as found.

What it creates (seed_dev.json holds the box types, labs, storage, taxa, strains,
depositors, MTA templates and deposits):
- four labs (BAC, MYC, REG, ENV) with a manager, a curator, a technician and a
  viewer each (`bac-manager` and so on);
- dev-admin, staff and superuser, created through User.objects.create_superuser
  with a reason. dev-two-labs, curator in BAC and viewer in MYC. dev-no-lab, in
  no lab. dev-inactive, a technician of ENV who was deactivated. reg-deputy, a second
  manager of REG, who confirms the location grant of reg-manager (#267).
- the permits: MYC holds a valid ÚKZÚZ permit and an ended one, REG a valid
  SÚJB permit, ENV an expired SÚJB permit, so the gates can be tried in each;
- real taxa with their sources. No invented taxon: a strain names the official list entries of
  its organism by code (or one of four standard group 1 organisms), and the group, the entry it was
  read in, the basis and the restrictions are read out of the list data files by script (#211,
  biosafety.entry_seed; `python tools/seed_classification.py` shows what a code comes to). A
  pest of plants that annex 7 does not list is group 1 by the same script, in the collection's
  own words (#221);
- the regulated scenarios: the dual-use strains live only in REG, the one lab with a VRAT
  permit in force, because a dual-use agent there is also a VRAT one; its manager, curator and
  technician have a VRAT security training and are on the access list of its workplace
  (#329, #330). A Union quarantine pest
  (Fusarium circinatum, entry B.2.2) lives in MYC, which holds the ÚKZÚZ permit: one request
  for it went out to a station whose isolation facility is recorded, and one to a laboratory
  without it stays refused (R-DIST-16, #221);
- strains created through the strain services with the role of each lab's
  curator, some reclassified, some restricted (the entries' own restrictions, a GMO lab
  strain aside);
- each lab's list of media (names, and a DSMZ medium number where the DSMZ page names the
  medium), one retired, and growth conditions on a few strains and on the
  strain of MYC's deposit, which its passages take (#79);
- depositors (invented people at example.org), MTA versions (published by each
  lab's manager) and deposits in every intake state, three of them accepted, which
  makes their strains through the deposit services (the third, in BAC, a strain that is
  a RAT agent and goes out in two steps, #89);
- three box types and a storage tree per lab (freezers and LN2 tanks, racks,
  boxes), added through the storage services with the curator's role: REG has
  a box capped lower than its freezer, ENV a freezer out of service;
- batches of vials of the accepted deposits' strains, preserved by each lab's
  technician through the lineage services, most placed into a box in fill order,
  one from a subculture (passage 1), MYC's second grown on other conditions than its strain's;
  REG's strain from its deposit is regulated
  (Clostridium tetani, a RAT agent), so its vials' places are masked, and reg-manager holds
  the lab's location grant to reveal them.
- checks of those batches, recorded by each lab's technician (some consume the
  vial they name), and releases by the lab's curator: two BAC batches released,
  one freeze-dried BAC batch with a reduced viability check and nothing else yet,
  the RAT strain's batch released, and MYC's batch (a yeast) held by a
  failed purity check.
- requesters with their permits (invented institutions and references) and three requests
  waiting for a decision (#18): in BAC one a curator may approve and one whose use is on
  request to the depositor, so a manager approves it; in REG one blocked by a legal gate (a
  RAT to a laboratory that never notified SÚJB). In BAC also one approved
  by the curator, ready to ship (#88), and one of the RAT strain approved by
  bac-manager, ready for one person to prepare its shipment and another to confirm it (#89).
Every user gets the same password, and an authenticator app (TOTP, #176) with the secret
DEV_TOTP_SECRET (a fixed development value by default), so a sign-in and the walkthroughs
compute the second factor. Every write goes through the services in one
transaction, inside an audit context (channel command, actor kind system,
label command:seed_dev). A second run finds what exists and changes nothing.
Strains are never deleted, so a strain is found by its lab and name as received.
A depositor is found by its lab and contact name, an MTA version by its lab, code
and version, and a deposit by its lab and name as received; a deposit found is
never moved on. A storage unit is found by its lab, its parent and its name, and
is never changed again. A strain that has as many batches as the file lists gets
none, a batch that has as many checks as the file lists gets none, a release is
made only for a batch still pending its checks, and an open location grant is
kept as found.
"""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from config.env import env_secret, env_str
from cultures.audit.context import audit_context, audited_atomic
from cultures.audit.models import ActorKind, AuditEvent, Channel
from cultures.audit.registry import LAB_CREATED
from cultures.biosafety import entry_seed
from cultures.biosafety import seeding as seed_biosafety
from cultures.biosafety.models import (
    AuthorisationKind,
    DestructionMethod,
    GmoAuthorisation,
    QuantityUnit,
    RatNotice,
    RestrictionKind,
)
from cultures.biosafety.policy import permit_today
from cultures.deposits import seeding as seed_deposits
from cultures.deposits import services as deposits
from cultures.deposits.models import (
    AbsScope,
    Condition,
    Decision,
    Use,
)
from cultures.distribution import seeding
from cultures.distribution import services as distribution
from cultures.distribution.models import LegalForm, PermitKind
from cultures.growth import seeding as seed_growth
from cultures.labs import seeding as seed_labs
from cultures.labs.access import Access, access_for
from cultures.labs.models import Lab, Membership, Workplace
from cultures.labs.permissions import Perm, Role, role_has
from cultures.lineage import seeding as seed_lineage
from cultures.lineage.models import (
    CheckKind,
    CheckMethod,
    CheckResult,
    CheckStage,
    CheckUnit,
    Method,
    Purpose,
)
from cultures.storage import seeding as seed_storage
from cultures.storage.models import UnitKind, UnitStatus
from cultures.strains import seeding as seed_strains
from cultures.strains import services as strains
from cultures.strains.models import Pathogenicity
from cultures.taxonomy import seeding as seed_taxa
from cultures.taxonomy.models import Rank
from cultures.users import seeding as seed_users
from cultures.users import services as users
from cultures.users.models import User

DATA = Path(__file__).with_name("seed_dev.json")
LABEL = "command:seed_dev"
# The second factor of every seeded user (#176): a public development value.
DEV_TOTP_SECRET = "JBSWY3DPEHPK3PXPDEVSEEDSECRET234"  # noqa: S105
# Labs these commands created are development data. Any other lab is somebody's.
SEED_LABELS = frozenset({LABEL, "command:seed_e2e"})
REASON = "development data"
LAB_ROLES = (Role.MANAGER, Role.CURATOR, Role.TECHNICIAN, Role.VIEWER)
ADMIN, TWO_LABS, NO_LAB, INACTIVE = "dev-admin", "dev-two-labs", "dev-no-lab", "dev-inactive"
# A second manager of REG: confirms the location grant reg-manager proposed for themselves (#267).
# It also confirms the managers' own trainings and VRAT access entries (#518), as a manager of
# their lab for that moment when it is not one (labs.seeding).
DEPUTY = "reg-deputy"
# (username, lab code, role)
EXTRA_MEMBERS = (
    (TWO_LABS, "BAC", Role.CURATOR),
    (TWO_LABS, "MYC", Role.VIEWER),
    (INACTIVE, "ENV", Role.TECHNICIAN),
    (DEPUTY, "REG", Role.MANAGER),
)


def refusal() -> str | None:
    """Why the settings forbid development data, or None. Checked before anything else."""
    if not settings.DEBUG:
        return "seed_dev creates users with a known password: it runs only with DEBUG on."
    if getattr(settings, "DEV_DATA_ALLOWED", False) is not True:
        return (
            "seed_dev runs only with the development settings (config.settings.local), "
            f"not {settings.SETTINGS_MODULE}."
        )
    return None


def load() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(DATA.read_text(encoding="utf-8"))
    return data


def lab_username(code: str, role: Role) -> str:
    return f"{code.lower()}-{role}"


def foreign_labs() -> list[Lab]:
    """Labs whose creation no seed command recorded."""
    created_by = dict(
        AuditEvent.objects.filter(event_type=LAB_CREATED.code).values_list(
            "subject_id", "actor_label"
        )
    )
    return [
        lab
        for lab in Lab.objects.order_by("code")
        if created_by.get(lab.public_id) not in SEED_LABELS
    ]


def _vrat_in_force(row: dict[str, Any]) -> bool:
    """The seed row holds a VRAT permit that has not expired (an ended one is never seeded)."""
    today = permit_today().isoformat()
    return any(
        permit["kind"] == AuthorisationKind.CZ_VRAT
        and (permit.get("expires_on") is None or permit["expires_on"] >= today)
        for permit in row["authorisations"]
    )


def staff(code: str, role: Role) -> Access:
    """The access of the lab's member in this role."""
    return access_for(User.objects.get(username=lab_username(code, role)))


def day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


@dataclass
class Counts:
    created: int = 0
    found: int = 0

    def add_counts(self, counts: tuple[int, int]) -> None:
        self.created += counts[0]
        self.found += counts[1]

    def add(self, created: bool) -> None:
        if created:
            self.created += 1
        else:
            self.found += 1


class Command(BaseCommand):
    help = "Fill a development database with labs, users, taxa, permits, strains and storage."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--password",
            help="The password of every user (default: DEV_PASSWORD or DEV_PASSWORD_FILE).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Run although the database holds labs no seed command created.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        reason = refusal()
        if reason:
            raise CommandError(reason)
        password = options["password"] or env_secret("DEV_PASSWORD", "")
        if not password.strip():
            raise CommandError("Give the password in DEV_PASSWORD (or --password).")
        data = load()
        self.password = password
        with audit_context(
            channel=Channel.COMMAND, actor_kind=ActorKind.SYSTEM, actor_label=LABEL, reason=REASON
        ):
            foreign = foreign_labs()
            if foreign and not options["force"]:
                codes = ", ".join(lab.code for lab in foreign)
                raise CommandError(
                    f"The database holds labs no seed command created ({codes}). "
                    "Use a development database, or pass --force to add the data next to them."
                )
            with audited_atomic():
                self._reference(data)
                seed_users.superuser(ADMIN, password)
                lab_by_code = {row["code"]: self._lab(row, password) for row in data["labs"]}
                self._extra_users(lab_by_code, password)
                self._rat_trainings(lab_by_code)
                self._second_factors(lab_by_code)
                self._media(data, lab_by_code)
                self._strains(data, lab_by_code)
                self.deposits = Counts()
                self._intake(data, lab_by_code)
                self._deposit_growth(data, lab_by_code)
                self._storage(data, lab_by_code)
                self._batches(data, lab_by_code)
                self._checks(data, lab_by_code)
                self._releases(data, lab_by_code)
                self._location_grants(data, lab_by_code)
                self._distribution(data, lab_by_code)
        self._report(data)

    # Reference data, strains and the bench work on them.

    def _reference(self, data: dict[str, Any]) -> None:
        """Box types and taxa: shared data with no lab."""
        self.taxa = Counts()
        for row in data["box_types"]:
            seed_storage.box_type(row["name"], row["rows"], row["cols"])
        for row in data["taxa"]:
            self.taxa.add(seed_taxa.taxon(taxon(row)))

    def _strains(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        """The strains of each lab, entered with the curator's role, never changed afterwards."""
        self.strains = Counts()
        for row in data["strains"]:
            created = seed_strains.strain(
                staff(row["lab"], Role.CURATOR),
                staff(row["lab"], Role.MANAGER),
                lab_by_code[row["lab"]],
                seed_strain(row, data["taxa"]),
            )
            self.strains.add(created)

    def _storage(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        """Each lab's storage tree, added with the curator's role, never changed afterwards."""
        self.units = Counts()
        for row in data["labs"]:
            units = [unit(u) for u in row["storage"]]
            curator = staff(row["code"], Role.CURATOR)
            self.units.add_counts(seed_storage.tree(curator, lab_by_code[row["code"]], units))

    def _batches(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        """The batches of each accepted deposit's strain, by the lab's technician."""
        self.batches = Counts()
        for (code, deposit_name), rows in _by_deposit(data["batches"]).items():
            strain = seed_deposits.accepted_strain(lab_by_code[code], deposit_name)
            bench = staff(code, Role.TECHNICIAN)
            made = seed_lineage.batches(bench, strain, [batch(row) for row in rows])
            self.batches.add_counts(made)

    def _checks(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        """The checks of each batch, by the lab's technician."""
        self.checks = Counts()
        for (code, deposit_name, number), rows in _by_batch(data["checks"]).items():
            checked = seed_lineage.batch_of(lab_by_code[code], deposit_name, number)
            bench = staff(code, Role.TECHNICIAN)
            made = seed_lineage.checks(bench, checked, [check(row) for row in rows])
            self.checks.add_counts(made)

    def _releases(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        """The releases a curator decided, each with its reason."""
        for row in data["releases"]:
            released = seed_lineage.batch_of(lab_by_code[row["lab"]], row["deposit"], row["batch"])
            seed_lineage.release(staff(row["lab"], Role.CURATOR), released, row["reason"])

    def _location_grants(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        """The grants to see where a regulated strain is stored (ADR 0009), per person."""
        for row in data["location_grants"]:
            self._location_grant(lab_by_code[row["lab"]], row)

    # Growth media and the conditions a deposit's strain is grown under.

    def _media(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        self.media = Counts()
        for row in data["media"]:
            # Added with the curator's role, never changed afterwards.
            self.media.add(
                seed_growth.medium(
                    staff(row["lab"], Role.CURATOR), lab_by_code[row["lab"]], medium(row)
                )
            )

    def _deposit_growth(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        for row in data["deposits"]:
            if "growth" in row:
                # How the strain a deposit made is grown, before its passages are made.
                seed_strains.set_growth(
                    staff(row["lab"], Role.CURATOR),
                    seed_deposits.accepted_strain(lab_by_code[row["lab"]], row["name_as_received"]),
                    growth_step(row),
                )

    # Users and labs.

    def _notices(self, lab: Lab, row: dict[str, Any]) -> None:
        """The lab's notices and authorisations, each for one of its workplaces (#181, #182,
        #184)."""
        # #181: the lab's notices to SÚJB of the RAT it handles, one per workplace.
        for notice in row.get("rat_notices", []):
            seed_biosafety.rat_notice(
                lab,
                Workplace.objects.get(lab=lab, name=notice["workplace"]),
                reference=notice["reference"],
                notified_on=date.fromisoformat(notice["notified_on"]),
                agents=tuple(notice["agents"]),
            )
        # #184: the lab's notices to the public health authority, one per workplace.
        for notice in row.get("health_notices", []):
            seed_biosafety.health_notice(
                lab,
                Workplace.objects.get(lab=lab, name=notice["workplace"]),
                reference=notice["reference"],
                notified_on=date.fromisoformat(notice["notified_on"]),
                authority=notice["authority"],
                highest_group=notice["highest_group"],
            )
        # #182: the lab's authorisations for contained use of its GMOs, one per workplace.
        for gmo in row.get("gmo_authorisations", []):
            seed_biosafety.gmo_authorisation(
                lab,
                Workplace.objects.get(lab=lab, name=gmo["workplace"]),
                reference=gmo["reference"],
                kind=gmo["kind"],
                category=gmo["category"],
                filed_on=date.fromisoformat(gmo["filed_on"]),
                organisms=tuple((name, category) for name, category in gmo["organisms"]),
            )

    def _lab(self, row: dict[str, Any], password: str) -> Lab:
        lab = seed_labs.lab(row["name"], row["code"])
        for role in LAB_ROLES:
            seed_labs.member(lab, seed_users.user(lab_username(lab.code, role), password), role)
        for permit in row["authorisations"]:
            seed_biosafety.authorisation(lab, authorisation(permit))
        # #171: the workplaces of the lab's register and the member who keeps it, designated by
        # the lab's manager.
        for place in row.get("workplaces", []):
            seed_labs.workplace(lab, place["name"], place["location"])
        self._notices(lab, row)
        if "register_keeper" in row:
            keeper = User.objects.get(username=lab_username(lab.code, Role(row["register_keeper"])))
            # #351: the register, destruction records and the VRAT access list keep the names of
            # who signs, records, confirms and is listed, so the keeper, the manager and the
            # technician of a lab with a register get invented ones (the keeper's as #183 gave).
            keeper = seed_lineage.named(keeper, "Klára", "Příkladná")
            for role, (first, last) in (
                (Role.MANAGER, ("Martin", "Ukázkový")),
                (Role.TECHNICIAN, ("Tomáš", "Vzorový")),
            ):
                seed_lineage.named(
                    User.objects.get(username=lab_username(lab.code, role)), first, last
                )
            seed_labs.register_keeper(
                lab,
                keeper,
                by=User.objects.get(username=lab_username(lab.code, Role.MANAGER)),
                reason="Keeps the register of the lab (invented example).",
            )
            if _vrat_in_force(row):
                self._vrat_access(lab)
            # #354: who moves the lab's GMO or writes its diary holds a GMO training of the year.
            if GmoAuthorisation.objects.filter(lab=lab).exists():
                self._gmo_training(lab)
            # #183: the diary of each GMO authorisation, its handling described and one inspection
            # the keeper writes and signs.
            for gmo in GmoAuthorisation.objects.filter(lab=lab).order_by("pk"):
                seed_lineage.gmo_diary(
                    gmo,
                    keeper=keeper,
                    writer=keeper,
                    description=f"Contained use under {gmo.reference}.",
                )
        return lab

    def _deputy(self) -> User:
        """reg-deputy, who confirms a manager's own records (#518)."""
        found = User.objects.filter(username=DEPUTY).first()
        return found or seed_users.user(DEPUTY, self.password)

    def _gmo_training(self, lab: Lab) -> None:
        """#354: the manager, curator and technician of a lab with a GMO authorisation hold a GMO
        training that counts today, so they may move its GMO and write its diary."""
        manager = User.objects.get(username=lab_username(lab.code, Role.MANAGER))
        for role in (Role.MANAGER, Role.CURATOR, Role.TECHNICIAN):
            seed_labs.gmo_training(
                lab,
                User.objects.get(username=lab_username(lab.code, role)),
                by=manager,
                topic="Contained use of GMOs and the operating rules (invented example)",
                trainer="Expert adviser of the institute (invented example)",
                confirmed_by=self._deputy(),
            )

    def _rat_trainings(self, lab_by_code: dict[str, Lab]) -> None:
        """#397: every active member who handles the vials of a lab that notified a RAT (the extra
        members dev-two-labs and reg-deputy included) holds a RAT security training that counts
        today, so they may handle its RAT strains and Home lists nobody as stopped."""
        for lab in lab_by_code.values():
            if not RatNotice.objects.filter(lab=lab).exists():
                continue
            manager = User.objects.get(username=lab_username(lab.code, Role.MANAGER))
            handlers = Membership.objects.filter(
                lab=lab,
                role__in=[r for r in Role if role_has(r, Perm.HANDLE_VIALS)],
                user__is_active=True,
            ).order_by("pk")
            for membership in handlers.select_related("user"):
                # A training keeps the person's name (#351): an extra member without one gets an
                # invented name first.
                person = seed_lineage.named(membership.user, "Ilona", "Zkušební")
                seed_labs.rat_training(
                    lab,
                    person,
                    by=manager,
                    topic="Securing risky agents against misuse, theft and loss (invented example)",
                    trainer="Safety officer of the institute (invented example)",
                    confirmed_by=self._deputy(),
                )

    def _vrat_access(self, lab: Lab) -> None:
        """#329, #330: the manager, curator and technician of a lab with a VRAT permit in force
        have a VRAT security training and are on the access list of each of its workplaces, so
        they may handle its VRAT strains."""
        manager = User.objects.get(username=lab_username(lab.code, Role.MANAGER))
        for role in (Role.MANAGER, Role.CURATOR, Role.TECHNICIAN):
            person = User.objects.get(username=lab_username(lab.code, role))
            seed_labs.vrat_training(
                lab,
                person,
                by=manager,
                topic="Handling VRAT in the lab (invented example)",
                trainer="Safety officer of the institute (invented example)",
                confirmed_by=self._deputy(),
            )
            for place in Workplace.objects.filter(lab=lab).order_by("pk"):
                seed_labs.vrat_access(
                    lab,
                    person,
                    place,
                    by=manager,
                    reason="Works with the lab's VRAT (invented example).",
                    confirmed_by=self._deputy(),
                )

    def _second_factors(self, lab_by_code: dict[str, Lab]) -> None:
        """A known TOTP for every user this seed signs in with (#176), and no one else's."""
        secret = env_str("DEV_TOTP_SECRET", DEV_TOTP_SECRET)
        names = [lab_username(code, role) for code in lab_by_code for role in LAB_ROLES]
        for user in User.objects.filter(
            username__in=[*names, ADMIN, TWO_LABS, NO_LAB, DEPUTY], is_active=True
        ).order_by("pk"):
            seed_users.totp(user, secret)

    def _extra_users(self, lab_by_code: dict[str, Lab], password: str) -> None:
        seed_users.user(TWO_LABS, password)
        seed_users.user(NO_LAB, password)
        seed_users.user(DEPUTY, password)
        inactive = User.objects.filter(username=INACTIVE).first() or seed_users.user(
            INACTIVE, password
        )
        for username, code, role in EXTRA_MEMBERS:
            user = User.objects.get(username=username)
            missing = not Membership.objects.filter(lab=lab_by_code[code], user=user).exists()
            if missing and not user.is_active:
                user = users.user_activate(user=user)  # memberships need an active user
            seed_labs.member(lab_by_code[code], user, role)
        inactive.refresh_from_db()
        if inactive.is_active:
            users.user_deactivate(user=inactive)
        if not inactive.check_password(password):
            users.user_set_password(user=inactive, raw_password=password)

    # Depositors, MTA versions and deposits, through the deposit services.

    def _intake(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        for row in data["depositors"]:
            seed_deposits.depositor(
                staff(row["lab"], Role.CURATOR),
                lab_by_code[row["lab"]],
                deposits.ContactInput(row["name"], row["email"], row["postal_address"]),
                row["institution"],
            )
        for (code, mta_code), rows in _grouped(data["mta_templates"]).items():
            seed_deposits.mta_versions(
                staff(code, Role.MANAGER),
                lab_by_code[code],
                mta_code,
                [seed_deposits.SeedMta(row["title"], row["text"]) for row in rows],
            )
        for row in data["deposits"]:
            _, created = seed_deposits.deposit(
                staff(row["lab"], Role.CURATOR), lab_by_code[row["lab"]], deposit(row, data["taxa"])
            )
            self.deposits.add(created)

    def _location_grant(self, lab: Lab, row: dict[str, Any]) -> None:
        """ADR 0009: who may see where the lab's regulated strains are, proposed by its manager
        and confirmed by the second manager the row names (#267)."""
        seed_labs.location_grant(
            lab,
            User.objects.get(username=row["user"]),
            granted_by=User.objects.get(username=lab_username(lab.code, Role.MANAGER)),
            confirmed_by=User.objects.get(username=row["confirmed_by"]),
            reason=row["reason"],
        )

    def _distribution(self, data: dict[str, Any], lab_by_code: dict[str, Lab]) -> None:
        for row in data["requesters"]:
            self._requester(lab_by_code[row["lab"]], row)
        for row in data["requests"]:
            self._request(lab_by_code[row["lab"]], row)

    def _requester(self, lab: Lab, row: dict[str, Any]) -> None:
        """#18: an institution that may receive material, entered by the lab's curator."""
        curator = access_for(User.objects.get(username=lab_username(lab.code, Role.CURATOR)))
        scientist = row["scientist"]
        seeding.requester(
            curator,
            lab,
            seeding.SeedRequester(
                institution=row["institution"],
                country=row["country"],
                lab_evidence=row["lab_evidence"],
                scientist=distribution.ContactInput(
                    scientist["name"], scientist["email"], scientist["postal_address"]
                ),
                legal_form=LegalForm(row["legal_form"]),
                registration_number=row["registration_number"],
                seat=row["seat"],
                lab_confirmed_on=date.fromisoformat(row["lab_confirmed_on"]),
                permits=tuple(
                    seeding.SeedPermit(
                        kind=PermitKind(permit["kind"]),
                        issuer=permit["issuer"],
                        issuer_country=permit["issuer_country"],
                        reference=permit["reference"],
                        valid_from=date.fromisoformat(permit["valid_from"]),
                        covers=permit.get("covers", ""),
                        risk_group=permit.get("risk_group"),
                        gmo_category=permit.get("gmo_category"),
                        quantity_allowed=permit.get("quantity_allowed"),
                        sendings_allowed=permit.get("sendings_allowed"),
                        endorsement_reference=permit.get("endorsement_reference", ""),
                        endorsed_on=day(permit.get("endorsed_on")),
                    )
                    for permit in row["permits"]
                ),
            ),
        )

    def _request(self, lab: Lab, row: dict[str, Any]) -> None:
        """#18: a request as entered by the lab's curator, waiting for a decision, or approved by
        the curator and ready to ship (#88), or, regulated, approved by the manager with a reason
        and ready to prepare for a second person (#89); or shipped, in one step by the curator or
        prepared by `prepared_by` and confirmed by `confirmed_by`, with its documents (#90)."""
        curator = access_for(User.objects.get(username=lab_username(lab.code, Role.CURATOR)))

        def member(role: str | None) -> Access | None:
            if not role:
                return None
            return access_for(User.objects.get(username=lab_username(lab.code, Role(role))))

        approver = member(row.get("approved_by"))
        lines = []
        for line in row["lines"]:
            lines.append((seed_deposits.accepted_strain(lab, line["deposit"]), line["quantity"]))
        seeding.request(
            curator,
            lab,
            seeding.SeedRequest(
                institution=row["requester"],
                end_use=row["end_use"],
                use=Use(row["use"]),
                containment_level=row["containment_level"],
                lines=tuple(lines),
                accept=row["accept"],
                approve=row.get("approve", False),
                reason=row.get("reason", ""),
                ship=row.get("ship", False),
            ),
            approver=approver,
            shipper=member(row.get("prepared_by")),
            confirmer=member(row.get("confirmed_by")),
        )

    def _report(self, data: dict[str, Any]) -> None:
        out = self.stdout.write
        out(f"Taxa: {self.taxa.created} created, {self.taxa.found} found.")
        out(f"Strains: {self.strains.created} created, {self.strains.found} found.")
        out(f"Media: {self.media.created} created, {self.media.found} found.")
        out(f"Deposits: {self.deposits.created} created, {self.deposits.found} found.")
        out(f"Storage units: {self.units.created} created, {self.units.found} found.")
        out(f"Batches: {self.batches.created} created, {self.batches.found} found.")
        out(f"Checks: {self.checks.created} created, {self.checks.found} found.")
        out("Logins, all with the password you gave:")
        out(f"  {ADMIN:<16} staff and superuser (Django admin), in no lab")
        for row in data["labs"]:
            for role in LAB_ROLES:
                username = lab_username(row["code"], role)
                out(f"  {username:<16} {role} of {row['name']} ({row['code']})")
        out(f"  {TWO_LABS:<16} curator of BAC, viewer of MYC")
        out(f"  {NO_LAB:<16} in no lab")
        out(f"  {INACTIVE:<16} technician of ENV, deactivated: cannot sign in")


@dataclass(frozen=True)
class StrainFacts:
    classified: entry_seed.Classified
    animal: Pathogenicity
    plant: Pathogenicity


def accepted_entry(name: str, taxa: list[dict[str, Any]]) -> dict[str, Any]:
    """The data entry of a name, or of its accepted name when it is a synonym."""
    entry = next(t for t in taxa if t["name"] == name)
    if entry["accepted"]:
        return accepted_entry(entry["accepted"], taxa)
    return entry


def final_taxon(row: dict[str, Any]) -> str:
    """The taxon of the strain's last identification."""
    names: list[str] = [row["taxon"]]
    names += [s["reclassify"]["taxon"] for s in row.get("history", []) if "reclassify" in s]
    return names[-1]


def strain_facts(row: dict[str, Any], taxa: list[dict[str, Any]]) -> StrainFacts:
    """The group, its entry and its basis of a strain come out of the official list data files by
    the entry codes the row names (#211, biosafety.entry_seed): the row types no group, no
    restriction kind and no entry title. The classification is of the strain's final taxon, which
    the data entry of the taxon (accepted name) gives its pathogenicity.
    """
    taxon = accepted_entry(final_taxon(row), taxa)["name"]
    return StrainFacts(
        entry_seed.classify(row["classification"], taxon),
        Pathogenicity(row.get("animal_pathogenicity", Pathogenicity.UNKNOWN)),
        Pathogenicity(row.get("plant_pathogenicity", Pathogenicity.UNKNOWN)),
    )


def _by_deposit(rows: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Batch rows by lab and deposit, in the order of the file: that order is the batch order."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault((row["lab"], row["deposit"]), []).append(row)
    return groups


def _by_batch(rows: list[dict[str, Any]]) -> dict[tuple[str, str, int], list[dict[str, Any]]]:
    """Check rows by lab, deposit and batch number, in the order of the file."""
    groups: dict[tuple[str, str, int], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault((row["lab"], row["deposit"], row["batch"]), []).append(row)
    return groups


def _grouped(rows: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """MTA rows by lab and code, in the order of the file: that order is the version order."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault((row["lab"], row["code"]), []).append(row)
    return groups


def taxon(row: dict[str, Any]) -> seed_taxa.SeedTaxon:
    return seed_taxa.SeedTaxon(
        name=row["name"],
        authority=row["authority"],
        rank=Rank(row["rank"]),
        parent=row["parent"],
        accepted=row["accepted"],
        ncbi=row["ncbi"],
    )


def authorisation(row: dict[str, Any]) -> seed_biosafety.SeedAuthorisation:
    ended_on = day(row.get("ended_on"))
    return seed_biosafety.SeedAuthorisation(
        kind=AuthorisationKind(row["kind"]),
        permit_reference=row["permit_reference"],
        valid_from=date.fromisoformat(row["valid_from"]),
        expires_on=day(row["expires_on"]),
        ended_on=ended_on,
        end_reason=row["end_reason"] if ended_on is not None else "",
        destruction_method=(
            DestructionMethod(row["destruction_method"]) if row.get("destruction_method") else None
        ),
        agents=tuple(
            seed_biosafety.NewAgent(a["entry"], Decimal(a["quantity"]), QuantityUnit(a["unit"]))
            for a in row.get("agents", [])
        ),
    )


def facts(row: dict[str, Any], taxa: list[dict[str, Any]]) -> seed_strains.SeedFacts:
    known = strain_facts(row, taxa)
    return seed_strains.SeedFacts(
        taxon=row["taxon"],
        identified_on=date.fromisoformat(row["identified_on"]),
        identification_method=row["method"],
        classified=known.classified,
        animal_pathogenicity=known.animal,
        plant_pathogenicity=known.plant,
        isolation_source=row["isolation_source"],
        country_of_origin=row["country_of_origin"],
        isolation_date=row["isolation_date"],
        restrictions=tuple(restriction(r) for r in row.get("restrictions", [])),
    )


def seed_strain(row: dict[str, Any], taxa: list[dict[str, Any]]) -> seed_strains.SeedStrain:
    return seed_strains.SeedStrain(
        name_as_received=row["name_as_received"],
        facts=facts(row, taxa),
        history=tuple(step(s) for s in row.get("history", [])),
    )


def step(row: dict[str, Any]) -> seed_strains.Step:
    if "reclassify" in row:
        change = row["reclassify"]
        return seed_strains.Reclassify(
            taxon=change["taxon"],
            identified_on=date.fromisoformat(change["identified_on"]),
            method=change["method"],
            reason=change["reason"],
        )
    if "standard" in row:
        known = entry_seed.standard(row["standard"])
        assert known.risk_group is not None  # noqa: S101 (a standard organism states its group)
        return seed_strains.SetRiskGroup(
            risk_group=known.risk_group, basis=known.basis, reason=row["reason"]
        )
    if "restriction_add" in row:
        return seed_strains.AddRestriction(
            restriction=restriction(row["restriction_add"]), reason=row["reason"]
        )
    if "restriction_end" in row:
        ending = row["restriction_end"]
        return seed_strains.EndRestriction(
            kind=ending["kind"], reference=ending["reference"], reason=row["reason"]
        )
    if "growth" in row:
        return growth_step(row)
    raise CommandError(f"Unknown step in {DATA.name}: {sorted(row)}")


def seed_growth_of(row: dict[str, Any]) -> seed_growth.SeedGrowth:
    return seed_growth.SeedGrowth(
        medium=row.get("medium"),
        temperature_low_c=row.get("temperature_low_c"),
        temperature_high_c=row.get("temperature_high_c"),
        atmosphere=row.get("atmosphere", ""),
    )


def growth_step(row: dict[str, Any]) -> seed_strains.SetGrowth:
    return seed_strains.SetGrowth(growth=seed_growth_of(row["growth"]), reason=row["reason"])


def medium(row: dict[str, Any]) -> seed_growth.SeedMedium:
    return seed_growth.SeedMedium(
        name=row["name"],
        composition_reference=row.get("composition_reference", ""),
        retire_reason=row.get("retire_reason", ""),
    )


def deposit(row: dict[str, Any], taxa: list[dict[str, Any]]) -> seed_deposits.SeedDeposit:
    terms = row["terms"]
    accepted = row["state"] == "accepted"
    return seed_deposits.SeedDeposit(
        name_as_received=row["name_as_received"],
        depositor=row["depositor"],
        received_on=date.fromisoformat(row["received_on"]),
        condition=Condition(row["condition"]),
        condition_note=row.get("condition_note", ""),
        depositor_passages=row.get("depositor_passages"),
        terms=seed_deposits.SeedTerms(
            abs_scope=AbsScope(terms["abs_scope"]),
            uses=tuple((Use(u), Decision(d)) for u, d in terms["uses"].items()),
            mta=(row["mta"][0], row["mta"][1]) if row["mta"] else None,
            country_of_origin=terms.get("country_of_origin", ""),
            collection_date=terms.get("collection_date", ""),
            pic_reference=terms.get("pic_reference", ""),
            mat_reference=terms.get("mat_reference", ""),
            permit_reference=terms.get("permit_reference", ""),
        ),
        state=row["state"],
        rejection_reason=row["rejection_reason"] if row["state"] == "rejected" else "",
        strain=facts(
            {**row["strain"], "history": [], "name_as_received": row["name_as_received"]}, taxa
        )
        if accepted
        else None,
    )


def unit(row: dict[str, Any]) -> seed_storage.SeedUnit:
    return seed_storage.SeedUnit(
        kind=UnitKind(row["kind"]),
        name=row["name"],
        slot=row.get("slot"),
        barcode=row.get("barcode", ""),
        temperature_c=row.get("temperature_c"),
        max_risk_group=row.get("max_risk_group"),
        box_type=row.get("box_type"),
        status=UnitStatus(row["status"]) if "status" in row else None,
        reason=row["reason"] if "status" in row else "",
        children=tuple(unit(child) for child in row.get("children", [])),
    )


def batch(row: dict[str, Any]) -> seed_lineage.SeedBatch:
    return seed_lineage.SeedBatch(
        method=Method(row["method"]),
        purpose=Purpose(row["purpose"]),
        preserved_on=date.fromisoformat(row["preserved_on"]),
        vial_count=row["vial_count"],
        cryoprotectant=row["cryoprotectant"],
        passage=row["passage"],
        box=tuple(row["box"]) if row["box"] else (),
        growth=seed_growth_of(row["growth"]) if "growth" in row else None,
    )


def check(row: dict[str, Any]) -> seed_lineage.SeedCheck:
    return seed_lineage.SeedCheck(
        kind=CheckKind(row["kind"]),
        stage=CheckStage(row["stage"]),
        checked_on=date.fromisoformat(row["checked_on"]),
        method=CheckMethod(row["method"]),
        result=CheckResult(row["result"]),
        method_detail=row["method_detail"],
        value=None if row["value"] is None else Decimal(row["value"]),
        unit=None if row["unit"] is None else CheckUnit(row["unit"]),
        vial=row["vial"] or None,
        note=row["note"],
    )


def restriction(row: dict[str, Any]) -> strains.RestrictionInput:
    return strains.RestrictionInput(
        kind=RestrictionKind(row["kind"]),
        reference=row["reference"],
        act=row.get("act", ""),
        gmo_category=row.get("gmo_category"),
    )
