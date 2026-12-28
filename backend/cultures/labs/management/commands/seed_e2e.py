"""The data the Playwright tests use, locally and in CI. Refused unless DEBUG is on.

    E2E_PASSWORD=... python manage.py seed_e2e

Brings the database to this state, whatever it was before:
- E2E_USERNAME (default e2e-user), active, with the password from E2E_PASSWORD
  (or E2E_PASSWORD_FILE);
- e2e-colleague, active, without a usable password and in no lab: the e2e test
  adds it as a member, changes its role and removes it again;
- the lab "E2E lab" (code E2E) with the e2e user as its manager, its one workplace "E2E
  workplace" and e2e-curator as its register keeper (#171); e2e-technician has a VRAT security
  training that counts today, recorded again when none does (#330); e2e-user, e2e-curator and
  e2e-technician hold a GMO training (#354) and a RAT security training (#397) the same way;
- e2e-curator, e2e-technician and e2e-viewer, members of the lab in those roles, with the
  same password: the strain tests create strains as the curator and check what a viewer may
  not do, the box grid tests move vials as the technician;
- e2e-manager, active, with the same password and in no lab: made a manager of the lab only
  for the moment it confirms the e2e user's location grant (#267) and the e2e user's own GMO and
  RAT security trainings (#518), and approves a regulated
  request (here for the one below, in distribution.spec.ts for the one that test enters), then
  removed again, so the e2e user, who did not approve it,
  may confirm its shipment (#89), and stays the lab's only manager (labs.spec.ts refuses to
  remove the last one);
- e2e-deputy, active, with the same password and in no lab: reveals.spec.ts makes it a manager
  of the lab for the moment it confirms a location grant (#267), then removes it again;
- every user with the password above gets an authenticator app (TOTP, #176) with the secret
  E2E_TOTP_SECRET (a fixed test value by default), so auth.setup.ts computes the second factor;
  e2e-signin, with the same password and in no lab, is the one login.spec.ts signs in with the
  form, so no other user takes a code twice in a time step; e2e-key, with the same password,
  a viewer of "E2E other lab" and without any factor (reset each run), is the one that enrols a
  security key in security-key.spec.ts, with a fresh enrolment code E2E_ENROLMENT_CODE (a fixed
  test value by default) from e2e-other-manager each run;
- the lab "E2E solo lab" (code E2S) with the e2e user as its one member, reset to that each
  run: labs.spec.ts checks there that the last manager stays (#267). It holds an invented SÚJB
  permit for VRAT, valid, that covers one agent (#170), and the depositor below:
  permit-scope.spec.ts reads the permit and has a VRAT strain outside it refused;
- the lab "E2E other lab" (code E2O), with e2e-outsider as its viewer (the same password) and
  e2e-other-manager as its manager (no usable password): the search test (#76) shows that a
  viewer finds nothing of a lab they are not in;
- a few taxa for the strain form: three genera, a species in each with its NCBI id, and a
  synonym of each of two species (its basionym). Every taxon is real and every strain's group,
  entry and restrictions are read out of the official list data files by entry code
  (biosafety.entry_seed, #211): the seed types no group and no list reference. The lab holds no
  valid permit, so a VRAT strain is refused there: its one permit, an invented SÚJB permit
  for VRAT, ended in 2025 (the permits screen of #82 shows it as ended);
- for the deposit tests: a depositor (an invented person at example.org), the lab's MTA
  "STD" version 1, and two deposits accepted: a Bacillus subtilis strain (168, a standard
  organism recorded at group 1, with a basis in words that annex 7 does not list it) and an
  Escherichia coli strain (K-12, group 1, whose basis says annex 7 lists E. coli except
  non-pathogenic strains), so the
  strain pages have a row before any test adds one. The depositor and the MTA are found by
  name and code, the deposit by its name as received;
- two box types, and a small storage tree that never changes (E2E freezer > Rack 1 > Box 1),
  added by e2e-curator: the keyboard walk and the focus ring checks need a tree to stand on.
  The storage tests build their own freezers, racks and boxes next to it;
- for the vial tests (#16): a second accepted deposit, Clostridium tetani (annex 7 entry 1.56,
  group 2, and the RAT restriction of decree 474/2002 Sb.), whose two vials lie in
  E2E freezer > Rack 1 > Box R, so their places are masked; the e2e user holds the lab's
  location grant and reveals them, e2e-curator does not. The batch is made once, found by its
  strain.
- for the check tests (#17): a released batch of the seeded B. subtilis strain, two vials of
  distribution stock, with a passed identity, purity and viability check recorded by
  e2e-technician on its first vial and released by e2e-curator. Made once, found by its status.
- for the distribution tests (#18): two strains that may go out, each from a deposit
  whose terms name MTA STD, with a released batch of distribution stock (topped up with a new
  batch when fewer than ten vials are free): Bacillus subtilis e2e supply (168, group 1, no
  restriction) and Clostridium perfringens e2e supply (entry 1.55, group 2, a RAT, so a
  manager approves it). No dual-use strain is seeded here: every dual-use organism of annex 7
  is also on decree 474/2002 Sb. as VRAT, and the lab holds no valid VRAT authorisation.
  Two requesters, invented institutions: E2E Institute of Microbiology, which holds an
  invented § 17a notice and has an invented registered office, and E2E Unnotified
  Laboratory, which holds none and whose registered office is not known. Four
  requests, found by their end use: one a curator may approve, one a manager must approve, one
  blocked by a legal gate (a RAT to the unnotified laboratory), and one approved, ready to ship
  (#88; shipped once, it stays shipped). A fifth, of the RAT strain, approved by
  e2e-manager and ready to prepare (#89): entered again by a run that finds none approved, as
  the test prepares and confirms it each run.
Strains and storage units the tests created stay: numbers are never reused, and neither a
strain nor a unit is ever deleted.
A second run changes nothing. Every user, lab and membership write goes
through the services with their audit events (channel command, actor kind
system).
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from config.env import env_secret, env_str
from cultures.audit.context import audit_context
from cultures.audit.models import ActorKind, Channel
from cultures.biosafety import entry_seed
from cultures.biosafety import seeding as seed_biosafety
from cultures.biosafety.models import AuthorisationKind, QuantityUnit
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
from cultures.distribution.models import DistributionRequest, PermitKind, RequestStatus
from cultures.labs import seeding as seed_labs
from cultures.labs.access import access_for
from cultures.labs.models import Lab
from cultures.labs.permissions import Role
from cultures.labs.services import holds_location_grant
from cultures.lineage import seeding as seed_lineage
from cultures.lineage.distributable import distributable
from cultures.lineage.models import (
    Batch,
    BatchStatus,
    Method,
    Purpose,
    Vial,
)
from cultures.storage import seeding as seed_storage
from cultures.storage.models import StorageUnit, UnitKind
from cultures.strains.models import Strain
from cultures.strains.seeding import SeedFacts
from cultures.taxonomy import seeding as seed_taxa
from cultures.taxonomy.models import Rank
from cultures.taxonomy.seeding import SeedTaxon
from cultures.users import seeding as seed_users
from cultures.users.models import User

LAB_NAME, LAB_CODE = "E2E lab", "E2E"
COLLEAGUE = "e2e-colleague"
DEPOSITOR = deposits.ContactInput("E2E Depositor", "e2e.depositor@example.org", "Example street 1")
SEEDED_DEPOSIT = "B. subtilis e2e seed"
COLI_DEPOSIT = "E. coli K-12 e2e seed"
REGULATED_DEPOSIT = "Clostridium tetani e2e regulated"
REGULATED_BOX = "Box R"
CURATOR, TECHNICIAN, VIEWER = "e2e-curator", "e2e-technician", "e2e-viewer"
APPROVER = "e2e-manager"
# A manager only while reveals.spec.ts confirms a location grant (#267); apart from APPROVER, so
# that spec and distribution.spec.ts never add and remove the same member at once.
DEPUTY = "e2e-deputy"
OTHER_LAB_NAME, OTHER_LAB_CODE = "E2E other lab", "E2O"
# The e2e user is its one manager, and no spec adds another: labs.spec.ts checks there that the
# last manager stays, which a temporary second manager of E2E lab (e2e-manager, e2e-deputy) would
# otherwise let through.
SOLO_LAB_NAME, SOLO_LAB_CODE = "E2E solo lab", "E2S"
# #171: the workplace of E2E lab whose register the specs write, and the reason e2e-curator keeps
# it.
E2E_WORKPLACE = "E2E workplace"
E2E_GMO_TRAINING_TOPIC = "Contained use of GMOs in the E2E lab (invented example)"
E2E_TRAINING_TOPIC = "Handling VRAT in the BSL-3 suite (invented example)"
E2E_RAT_TRAINING_TOPIC = "Securing RAT against misuse, theft and loss (invented example)"
KEEPER_REASON = "Keeps the register of the e2e lab (invented example)."
STATUTORY_REASON = "Represents the statutory body of the e2e lab (invented example)."
# The second factor (#176): the users who sign in with the form get this TOTP secret.
# A public test value like the e2e password default of frontend/e2e/support.ts: seed_e2e runs
# with DEBUG only, and CI may pass its own E2E_TOTP_SECRET.
E2E_TOTP_SECRET = "JBSWY3DPEHPK3PXPE2ETESTSECRET234"  # noqa: S105  # gitleaks:allow
SIGNIN, KEY_USER = "e2e-signin", "e2e-key"
E2E_ENROLMENT_CODE = "e2eke-ycode"
OUTSIDER, OTHER_MANAGER = "e2e-outsider", "e2e-other-manager"
# The second manager of E2E other lab: with e2e-other-manager it resets e2e-key at the start of
# security-key.spec.ts, so the spec runs again without a new seed (#176).
OTHER_DEPUTY = "e2e-other-deputy"
SUPPLY = "Bacillus subtilis e2e supply"
REGULATED_SUPPLY = "Clostridium perfringens e2e supply"
INSTITUTE, UNNOTIFIED = "E2E Institute of Microbiology", "E2E Unnotified Laboratory"
READY_TO_PREPARE = "E2E seed: research on a risky agent (RAT), approved and ready to prepare."
# Fewer free vials than this, and the next run releases another batch: the tests reserve some.
MIN_FREE = 10

# Ended, so it allows nothing: the deposit test still sees a VRAT strain refused.
ENDED_PERMIT = seed_biosafety.SeedAuthorisation(
    AuthorisationKind.CZ_VRAT,
    "SÚJB/DEV/E2E/1 (invented example)",
    valid_from=date(2025, 1, 1),
    expires_on=date(2025, 12, 31),
    ended_on=date(2025, 6, 30),
    end_reason="Surrendered (invented example).",
)

# #170: E2E solo lab holds a valid VRAT permit that covers one agent, Vibrio cholerae (annex-1 I.II
# 20 of decree 474/2002 Sb.), ten ampoules at one time, and the lab holds none of it.
# permit-scope.spec.ts reads it on the permits screen and has a Brucella abortus strain (annex-1
# I.II 2) refused there for want of cover. No expiry: Home lists nothing for it.
SOLO_PERMIT = seed_biosafety.SeedAuthorisation(
    AuthorisationKind.CZ_VRAT,
    "SÚJB/DEV/E2E/2 (invented example)",
    valid_from=date(2026, 1, 1),
    agents=(seed_biosafety.NewAgent("annex-1 I.II 20", Decimal("10"), QuantityUnit.AMPOULE),),
)

# Created when missing; one found (in any case) keeps what staff gave it and only gains a
# missing parent (cultures/taxonomy/seeding.py). Facts from LPSN
# and NCBI Taxonomy: Bacillus Cohn 1872 (taxid 1386), B. subtilis (Ehrenberg 1835) Cohn 1872
# (1423), basionym Vibrio subtilis Ehrenberg 1835; Escherichia Castellani and Chalmers 1919 (561),
# E. coli (Migula 1895) Castellani and Chalmers 1919 (562), basionym Bacillus coli Migula 1895;
# Clostridium Prazmowski 1880 (1485), C. tetani (Flügge 1886) Bergey et al. 1923 (1513) and
# C. perfringens (Veillon and Zuber 1898) Hauduroy et al. 1937 (1502); Brucella Meyer and Shaw
# 1920 (234) and B. abortus (Meyer and Shaw 1920) Meyer and Shaw 1920 (235).
TAXA: tuple[SeedTaxon, ...] = (
    SeedTaxon("Bacillus", "Cohn 1872", Rank.GENUS, ncbi="1386"),
    SeedTaxon(
        "Bacillus subtilis", "(Ehrenberg 1835) Cohn 1872", Rank.SPECIES, "Bacillus", ncbi="1423"
    ),
    SeedTaxon("Vibrio subtilis", "Ehrenberg 1835", Rank.SPECIES, accepted="Bacillus subtilis"),
    SeedTaxon("Escherichia", "Castellani and Chalmers 1919", Rank.GENUS, ncbi="561"),
    SeedTaxon(
        "Escherichia coli",
        "(Migula 1895) Castellani and Chalmers 1919",
        Rank.SPECIES,
        "Escherichia",
        ncbi="562",
    ),
    SeedTaxon("Bacillus coli", "Migula 1895", Rank.SPECIES, accepted="Escherichia coli"),
    SeedTaxon("Clostridium", "Prazmowski 1880", Rank.GENUS, ncbi="1485"),
    SeedTaxon(
        "Clostridium tetani",
        "(Flügge 1886) Bergey et al. 1923",
        Rank.SPECIES,
        "Clostridium",
        ncbi="1513",
    ),
    SeedTaxon(
        "Clostridium perfringens",
        "(Veillon and Zuber 1898) Hauduroy et al. 1937",
        Rank.SPECIES,
        "Clostridium",
        ncbi="1502",
    ),
    SeedTaxon("Brucella", "Meyer and Shaw 1920", Rank.GENUS, ncbi="234"),
    SeedTaxon(
        "Brucella abortus",
        "(Schmidt 1901) Meyer and Shaw 1920",
        Rank.SPECIES,
        "Brucella",
        ncbi="235",
    ),
)
# The entry codes of the strains (#211): what each says is read from the data files.
TETANI_CODES = ("1.56", "annex-2 I.II 3")
PERFRINGENS_CODES = ("1.55", "annex-2 I.II 2")
# #181: the reference of the e2e lab's notice to SÚJB of its RAT (invented example).
E2E_HEALTH_NOTICE = "KHS/E2E/2026/0001 (invented example)"
E2E_RAT_NOTICE = "SÚJB/RAT/2026/0042 (invented example)"
# #182: the e2e lab's notification of contained use of its GMO (invented example), and the GMO it
# names: the specs that accession a GMO name it so.
E2E_GMO_NOTIFICATION = "MŽP/GMO/2026/0042 (invented example)"
E2E_GMO = "Escherichia coli K-12 pUC19 (invented example)"
# #183: the handling its diary describes.
E2E_GMO_HANDLING = "Cloning of a reporter gene in E. coli K-12, category 1 (invented example)."
STANDARD = "bacillus-subtilis-168"
MTA = seed_deposits.SeedMta(
    "Standard MTA (invented example)",
    "The recipient uses the material for research only. (Invented example.)",
)
# Every use permitted, outside the ABS scope; the supply strains' terms also name MTA STD.
ALL_PERMITTED = seed_deposits.SeedTerms(
    AbsScope.NOT_IN_SCOPE, tuple((Use(use), Decision.PERMIT) for use in Use.values)
)
SEQUENCED = "16S rRNA gene sequence"
GLYCEROL = "10 % glycerol"
ALL_PASSED = "All three checks passed."
# (name, rows, cols), the names seed_dev uses too.
BOX_TYPES = (("81-place cryobox (9 x 9)", 9, 9), ("100-place cryobox (10 x 10)", 10, 10))
FREEZER = "E2E freezer"
TREE = seed_storage.SeedUnit(
    UnitKind.FREEZER,
    FREEZER,
    temperature_c=-20,
    max_risk_group=2,  # the seeded group 2 strains lie in it
    children=(
        seed_storage.SeedUnit(
            UnitKind.RACK,
            "Rack 1",
            slot=1,
            children=(
                seed_storage.SeedUnit(UnitKind.BOX, "Box 1", slot=1, box_type=BOX_TYPES[0][0]),
            ),
        ),
    ),
)


class Command(BaseCommand):
    help = "Create or reset the e2e users, lab and membership (development and CI only)."

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            raise CommandError("seed_e2e creates a known password: it runs only with DEBUG on.")
        username = env_str("E2E_USERNAME", "e2e-user")
        password = env_secret("E2E_PASSWORD")
        if not password.strip():
            raise CommandError("E2E_PASSWORD is empty.")
        with audit_context(
            channel=Channel.COMMAND,
            actor_kind=ActorKind.SYSTEM,
            actor_label="command:seed_e2e",
            reason="reset the e2e data",  # reactivating a user needs one
        ):
            user = seed_users.user(username, password)
            colleague = seed_users.user(COLLEAGUE, None)
            lab = seed_labs.lab(LAB_NAME, LAB_CODE)
            seed_labs.member(lab, user, Role.MANAGER)
            seed_labs.no_member(lab, colleague)
            seed_labs.member(lab, seed_users.user(CURATOR, password), Role.CURATOR)
            seed_labs.member(lab, seed_users.user(TECHNICIAN, password), Role.TECHNICIAN)
            seed_labs.member(lab, seed_users.user(VIEWER, password), Role.VIEWER)
            approver = seed_users.user(APPROVER, password)
            seed_labs.no_member(lab, approver)
            seed_labs.no_member(lab, seed_users.user(DEPUTY, password))
            other = seed_labs.lab(OTHER_LAB_NAME, OTHER_LAB_CODE)
            seed_labs.member(other, seed_users.user(OTHER_MANAGER, password), Role.MANAGER)
            seed_labs.member(other, seed_users.user(OTHER_DEPUTY, password), Role.MANAGER)
            seed_labs.member(other, seed_users.user(OUTSIDER, password), Role.VIEWER)
            solo = seed_labs.lab(SOLO_LAB_NAME, SOLO_LAB_CODE)
            seed_labs.member(solo, user, Role.MANAGER)
            seed_labs.only_member(solo, user)
            self._second_factors(username, password)
            seed_biosafety.authorisation(lab, ENDED_PERMIT)
            seed_biosafety.authorisation(solo, SOLO_PERMIT)
            seed_deposits.depositor(access_for(user), solo, DEPOSITOR, "Example University")
            for row in TAXA:
                seed_taxa.taxon(row)
            self._deposit(lab, curator=User.objects.get(username=CURATOR), manager=user)
            for name, rows, cols in BOX_TYPES:
                seed_storage.box_type(name, rows, cols)
            self._storage(lab, User.objects.get(username=CURATOR))
            # #171: the lab's one workplace, and e2e-curator keeps its register.
            place = seed_labs.workplace(
                lab, E2E_WORKPLACE, "Example Street 1, room 101 (invented example)"
            )
            # #181: the lab notified SÚJB of its two RAT long ago, for that workplace.
            seed_biosafety.rat_notice(
                lab,
                place,
                reference=E2E_RAT_NOTICE,
                notified_on=date(2026, 1, 5),
                agents=(TETANI_CODES[1], PERFRINGENS_CODES[1]),
            )
            # #184: and its public health authority of agents up to group 2, long ago.
            seed_biosafety.health_notice(
                lab,
                place,
                reference=E2E_HEALTH_NOTICE,
                notified_on=date(2026, 1, 5),
                authority="KHS of the e2e region (invented example)",
                highest_group=2,
            )
            # #182: and the ministry of its GMO, of category 1, for that workplace.
            notification = seed_biosafety.gmo_authorisation(
                lab,
                place,
                reference=E2E_GMO_NOTIFICATION,
                kind="notification",
                category=1,
                filed_on=date(2026, 1, 5),
                organisms=((E2E_GMO, 1),),
            )
            seed_labs.register_keeper(
                lab, User.objects.get(username=CURATOR), by=user, reason=KEEPER_REASON
            )
            # #355: the curator also represents the lab's statutory body, so register-book.spec.ts
            # signs the opening page for it with the same fresh second factor.
            seed_lineage.statutory(
                lab, User.objects.get(username=CURATOR), by=user, reason=STATUTORY_REASON
            )
            # #183: the GMO notification's diary, its handling described and one inspection the
            # curator writes and signs (only the curator gets a name: the other specs read the
            # rest by username).
            # e2e-user, the manager, accessions GMO in the specs: the diary keeps its name too.
            user = seed_lineage.named(user, "Martin", "Ukázkový")
            # #351: e2e-technician goes on the VRAT access list in vrat-access.spec.ts, which keeps
            # the person's name on the entry, so it gets one too.
            seed_lineage.named(User.objects.get(username=TECHNICIAN), "Jana", "Pokusná")
            # #330: and without a VRAT security training from the last year nobody goes on the
            # list; trainings.spec.ts records one for e2e-curator through the form.
            seed_labs.vrat_training(
                lab,
                User.objects.get(username=TECHNICIAN),
                by=user,
                topic=E2E_TRAINING_TOPIC,
                trainer="E2E safety officer (invented example)",
            )
            # #354: who moves the lab's GMO or writes its diary holds a GMO training of the year;
            # a training keeps the person's name, so the curator gets the name gmo_diary gives.
            seed_lineage.named(User.objects.get(username=CURATOR), "Klára", "Příkladná")
            # #518: the e2e user's own records wait for a second manager: e2e-manager confirms
            # them as a manager of the lab for that moment, as it confirms the location grant.
            for handler in (user.username, CURATOR, TECHNICIAN):
                seed_labs.gmo_training(
                    lab,
                    User.objects.get(username=handler),
                    by=user,
                    topic=E2E_GMO_TRAINING_TOPIC,
                    trainer="E2E expert adviser (invented example)",
                    confirmed_by=approver,
                )
                # #397: who handles the lab's RAT holds a RAT security training of the year.
                seed_labs.rat_training(
                    lab,
                    User.objects.get(username=handler),
                    by=user,
                    topic=E2E_RAT_TRAINING_TOPIC,
                    trainer="E2E safety officer (invented example)",
                    confirmed_by=approver,
                )
            seed_lineage.gmo_diary(
                notification,
                keeper=User.objects.get(username=CURATOR),
                writer=User.objects.get(username=CURATOR),
                description=E2E_GMO_HANDLING,
            )
            self._regulated(
                lab, curator=User.objects.get(username=CURATOR), manager=user, approver=approver
            )
            self._released(
                lab,
                curator=User.objects.get(username=CURATOR),
                technician=User.objects.get(username=TECHNICIAN),
            )
            self._distribution(
                lab,
                curator=User.objects.get(username=CURATOR),
                technician=User.objects.get(username=TECHNICIAN),
                approver=approver,
            )
        self.stdout.write(
            f"{username} manages {lab.name}; {CURATOR}, {TECHNICIAN} and {VIEWER} are its"
            " curator, technician and viewer;"
            f" {COLLEAGUE} is in no lab; an ended permit; {len(TAXA)} taxa; a depositor, MTA STD"
            f" and two accepted deposits; {len(BOX_TYPES)} box types; {FREEZER} > Rack 1 > Box 1;"
            f" a regulated strain with two vials in {REGULATED_BOX}, revealed by {username};"
            " a released batch of the seeded strain; two strains that may go out, two"
            f" requesters and five requests, two approved, one of them regulated and approved"
            f" by {APPROVER}, who is in no lab; {OUTSIDER} views {OTHER_LAB_NAME}, which"
            f" {OTHER_MANAGER} and {OTHER_DEPUTY} manage; {username} is the one member of"
            f" {SOLO_LAB_NAME}, which holds a VRAT permit for one agent and a depositor"
        )

    def _second_factors(self, username: str, password: str) -> None:
        """A known TOTP for every user who signs in, none for the key user (#176)."""
        secret = env_str("E2E_TOTP_SECRET", E2E_TOTP_SECRET)
        seed_users.user(SIGNIN, password)
        signing_in = (username, CURATOR, TECHNICIAN, VIEWER, APPROVER, DEPUTY, OUTSIDER, SIGNIN)
        for name in (*signing_in, OTHER_MANAGER, OTHER_DEPUTY):
            seed_users.totp(User.objects.get(username=name), secret)
        key_user = seed_users.user(KEY_USER, password)
        seed_users.no_factor(key_user)
        # The manager's code for its first enrolment (#176), from e2e-other-manager.
        other = Lab.objects.get(code=OTHER_LAB_CODE)
        seed_labs.member(other, key_user, Role.VIEWER)
        seed_users.enrolment_code(
            key_user,
            issued_by=User.objects.get(username=OTHER_MANAGER),
            lab=other,
            code=env_str("E2E_ENROLMENT_CODE", E2E_ENROLMENT_CODE),
        )

    def _deposit(self, lab: Lab, *, curator: User, manager: User) -> None:
        """The depositor, the MTA and two accepted deposits, created through the services."""
        access = access_for(curator)
        seed_deposits.depositor(access, lab, DEPOSITOR, "Example University")
        seed_deposits.mta_versions(access_for(manager), lab, "STD", (MTA,))
        seed_deposits.deposit(
            access,
            lab,
            seed_deposits.SeedDeposit(
                SEEDED_DEPOSIT,
                DEPOSITOR.name,
                date(2026, 10, 1),
                Condition.INTACT,
                ALL_PERMITTED,
                "accepted",
                strain=SeedFacts(
                    "Bacillus subtilis",
                    date(2026, 10, 2),
                    SEQUENCED,
                    classified=entry_seed.standard(STANDARD),
                ),
            ),
        )
        # Annex 7 lists E. coli (1.73) except non-pathogenic strains, so the lab's group 1 for K-12
        # differs from the entry on its face: the Classification view reports it with the basis.
        seed_deposits.deposit(
            access,
            lab,
            seed_deposits.SeedDeposit(
                COLI_DEPOSIT,
                DEPOSITOR.name,
                date(2026, 10, 1),
                Condition.INTACT,
                ALL_PERMITTED,
                "accepted",
                strain=SeedFacts(
                    "Escherichia coli",
                    date(2026, 10, 2),
                    SEQUENCED,
                    classified=entry_seed.standard("escherichia-coli-k12"),
                ),
            ),
        )

    def _storage(self, lab: Lab, curator: User) -> None:
        """The fixed tree, created when missing and never changed."""
        seed_storage.tree(access_for(curator), lab, (TREE,))

    def _regulated(self, lab: Lab, *, curator: User, manager: User, approver: User) -> None:
        """A regulated strain with two placed vials, and the manager's location grant, confirmed
        by the approver as a second manager for that moment (#267)."""
        access = access_for(curator)
        deposit, _ = seed_deposits.deposit(
            access,
            lab,
            seed_deposits.SeedDeposit(
                REGULATED_DEPOSIT,
                DEPOSITOR.name,
                date(2026, 10, 3),
                Condition.INTACT,
                ALL_PERMITTED,
                "accepted",
                strain=SeedFacts(
                    "Clostridium tetani",
                    date(2026, 10, 4),
                    SEQUENCED,
                    classified=entry_seed.listed(TETANI_CODES),
                ),
            ),
        )
        strain = deposit.strain
        assert strain is not None  # noqa: S101 (accepted above)
        rack = StorageUnit.objects.get(lab=lab, parent__name=FREEZER, name="Rack 1")
        seed_storage.unit(
            access,
            lab,
            seed_storage.SeedUnit(UnitKind.BOX, REGULATED_BOX, slot=2, box_type=BOX_TYPES[0][0]),
            rack,
        )
        seed_lineage.batches(
            access,
            strain,
            (
                seed_lineage.SeedBatch(
                    Method.CRYO_MINUS80,
                    Purpose.SEED,
                    date(2026, 10, 5),
                    vial_count=2,
                    cryoprotectant=GLYCEROL,
                    box=(FREEZER, "Rack 1", REGULATED_BOX),
                ),
            ),
        )
        if holds_location_grant(lab_id=lab.pk, user=manager):
            return
        seed_labs.member(lab, approver, Role.MANAGER)
        seed_labs.location_grant(
            lab,
            manager,
            granted_by=manager,
            confirmed_by=approver,
            reason="Keeps the register of the e2e lab (invented example).",
        )
        seed_labs.no_member(lab, approver)

    def _released(self, lab: Lab, *, curator: User, technician: User) -> None:
        """A batch of the seeded strain, checked by the technician and released by the curator."""
        strain = seed_deposits.accepted_strain(lab, SEEDED_DEPOSIT)
        if Batch.objects.filter(strain=strain, status=BatchStatus.RELEASED).exists():
            return
        seed_lineage.released_batch(
            access_for(technician),
            access_for(curator),
            strain,
            seed_lineage.SeedBatch(
                Method.CRYO_MINUS80,
                Purpose.DISTRIBUTION,
                date(2026, 10, 3),
                vial_count=2,
                cryoprotectant=GLYCEROL,
            ),
            checked_on=date(2026, 10, 5),
            reason=ALL_PASSED,
        )

    def _distribution(self, lab: Lab, *, curator: User, technician: User, approver: User) -> None:
        """Strains that may go out, the requesters and the five requests (#18, #88, #89)."""
        access = access_for(curator)
        supply = self._supply(
            lab,
            SUPPLY,
            "Bacillus subtilis",
            entry_seed.standard(STANDARD),
            curator,
            technician,
        )
        regulated = self._supply(
            lab,
            REGULATED_SUPPLY,
            "Clostridium perfringens",
            entry_seed.listed(PERFRINGENS_CODES),
            curator,
            technician,
        )
        rat = seed_deposits.accepted_strain(lab, REGULATED_DEPOSIT)
        scientist = distribution.ContactInput(
            "E2E Scientist", "e2e.scientist@example.org", "Microbiology laboratory\nE2E street 2"
        )
        seeding.requester(
            access,
            lab,
            seeding.SeedRequester(
                institution=INSTITUTE,
                country="CZ",
                seat="E2E street 1, 602 00 Brno (invented example)",
                lab_evidence="The institute's page lists a BSL-2 microbiology laboratory"
                " (invented example).",
                scientist=scientist,
                permits=(
                    seeding.SeedPermit(
                        PermitKind.SUJB_RAT_NOTICE,
                        "SÚJB",
                        "SÚJB/DEV/17a/1 (invented example)",
                        date(2026, 1, 1),
                        # The notice names its agent (§ 17a(3) a), #173): the risky agent the
                        # institute may receive is Clostridium perfringens, not the tetanus
                        # agent of REGULATED_DEPOSIT.
                        covers="Clostridium perfringens",
                    ),
                ),
            ),
        )
        seeding.requester(
            access,
            lab,
            seeding.SeedRequester(
                institution=UNNOTIFIED,
                country="SK",
                lab_evidence="A letter of the faculty names its microbiology laboratory"
                " (invented example).",
                scientist=distribution.ContactInput(
                    "E2E Second Scientist", "", "Laboratory 3\nE2E street 3"
                ),
            ),
        )
        for request in (
            seeding.SeedRequest(
                INSTITUTE, "E2E seed: teaching, approvable.", Use.TEACHING, 1, ((supply, 1),)
            ),
            seeding.SeedRequest(
                INSTITUTE,
                "E2E seed: research on a risky agent (RAT).",
                Use.RESEARCH_NONCOMMERCIAL,
                2,
                ((regulated, 1),),
            ),
            seeding.SeedRequest(
                UNNOTIFIED,
                "E2E seed: a risky agent to an unnotified laboratory.",
                Use.RESEARCH_NONCOMMERCIAL,
                2,
                ((rat, 1),),
            ),
            seeding.SeedRequest(
                INSTITUTE,
                "E2E seed: teaching, approved and ready to ship.",
                Use.TEACHING,
                1,
                ((supply, 1),),
                approve=True,
            ),
        ):
            seeding.request(access, lab, request)
        if DistributionRequest.objects.filter(
            lab=lab, end_use=READY_TO_PREPARE, status=RequestStatus.APPROVED
        ).exists():
            return
        # A manager for this one approval: the lab keeps the e2e user as its only manager.
        seed_labs.member(lab, approver, Role.MANAGER)
        seeding.request(
            access,
            lab,
            seeding.SeedRequest(
                INSTITUTE,
                READY_TO_PREPARE,
                Use.RESEARCH_NONCOMMERCIAL,
                2,
                ((regulated, 1),),
                approve=True,
                reason="The institute notified SÚJB of this agent under § 17a (invented example).",
                renew=True,
            ),
            approver=access_for(approver),
        )
        seed_labs.no_member(lab, approver)

    def _supply(  # noqa: PLR0917 (one strain of the seed, spread)
        self,
        lab: Lab,
        name: str,
        taxon: str,
        classified: entry_seed.Classified,
        curator: User,
        technician: User,
    ) -> Strain:
        """An accepted deposit whose terms name the MTA, with released distribution stock."""
        access = access_for(curator)
        deposit, _ = seed_deposits.deposit(
            access,
            lab,
            seed_deposits.SeedDeposit(
                name,
                DEPOSITOR.name,
                date(2026, 10, 3),
                Condition.INTACT,
                replace(ALL_PERMITTED, mta=("STD", 1)),
                "accepted",
                strain=SeedFacts(
                    taxon,
                    date(2026, 10, 4),
                    SEQUENCED,
                    classified=classified,
                ),
            ),
        )
        strain = deposit.strain
        assert strain is not None  # noqa: S101 (accepted above)
        free = Vial.objects.filter(
            distributable("batch__"), batch__strain=strain, status="available"
        ).count()
        if free < MIN_FREE:
            seed_lineage.released_batch(
                access_for(technician),
                access_for(curator),
                strain,
                seed_lineage.SeedBatch(
                    Method.CRYO_MINUS80,
                    Purpose.DISTRIBUTION,
                    date(2026, 10, 5),
                    vial_count=21,
                    cryoprotectant=GLYCEROL,
                ),
                checked_on=date(2026, 10, 6),
                reason=ALL_PASSED,
            )
        return strain
