# 0009 Regulated agents and security level

Date: 2026-10-18
Status: accepted (#50). Open questions listed at the end.
Amended 2026-10-19: location masking as built (#16). Amended 2026-10-20: the box grid (#15);
distribution of regulated strains (#18, part A). Amended 2026-10-22: the shipment before the
second person (#88); the second person at shipment (#89). Amended 2026-10-23: the
documents of a shipment (#90). Amended 2026-10-24: a restriction ends by two people (#105).
Amended 2026-11-03: the app keeps the VRAT access list (#167).
Amended 2026-11-04: the hash chain and its anchors as built (#175).
Deciders: maintainer

## Context

The collection may hold agents that the law controls:
- Czech highly risky agents (VRAT) and risky agents (RAT) under act
  281/2002 Sb. on biological weapons, listed in Annexes 1 and 2 of decree
  474/2002 Sb. Handling a VRAT, holding included, needs an SÚJB permit
  (§ 6). Handling a RAT needs a notice to SÚJB 14 days before the first
  handling (§ 17a). A VRAT holder keeps the agents locked and keeps an
  up-to-date list of the people with access (§ 14a). Both keep registers
  (§ 16, decree 474/2002 Sb. § 4 to § 6a).
- EU dual-use items under Regulation (EU) 2021/821, Annex I entries 1C351
  (human and animal pathogens), 1C353 (genetic elements and GMOs) and
  1C354 (plant pathogens). Export out of the EU needs an authorisation
  (Art. 3).
- Union quarantine pests (Regulation (EU) 2016/2031, Implementing
  Regulation (EU) 2019/2072 Annex II). Holding them for science needs an
  ÚKZÚZ permit (act 326/2004 Sb. § 8).
- Genetically modified organisms in contained use (act 78/2004 Sb.).

Risk groups 1 to 4 come from Directive 2000/54/EC, Article 2, as
transposed by nařízení vlády 361/2007 Sb., Příloha 7. They rate harm to
humans only. Animal and plant pathogens are not graded there.

No Czech act sets requirements on the lab's own information system. Act
281/2002 Sb. § 22(1) lets SÚJB issue decrees only on the lists, the forms,
the quantity caps and the register details. The cybersecurity act
264/2025 Sb. reaches the system only if the host institution provides a
regulated service and puts the system in its scope. WHO's Laboratory
biosecurity guidance (2024, 6.3.1 and 6.4.2) treats the inventory and the
storage locations of high-consequence agents as sensitive, with access for
a few named people.

So the security level is ours to set. OWASP ASVS 5.0 leaves the level to
the organisation and names level 2 as what most applications should reach.

## Decision

**Security level.** The system targets OWASP ASVS 5.0 level 2, plus three
level 3 requirements: 6.3.3 (a phishing-resistant hardware factor), 7.5.3
(further authentication before highly sensitive operations) and 16.3.2
(authorization decisions and access to sensitive data logged, without the
data itself). For now 16.3.2 covers the location reveals below. How far
read logging goes beyond them is open. Each feature issue names the
requirements it meets.

**Risk group and pathogenicity.** Every strain has a risk group 1 to 4 (a
check constraint), changed only by a service with a required reason. Two
separate fields record pathogenicity for animals and for plants, which the
risk group does not cover. A risk group 4 strain is refused at accession,
and so is a later change of a strain's risk group to 4 (2026-10-19, #54):
a lab that may not hold such an agent may not hold it after a
reclassification either.

**Restriction kinds.** A strain carries zero or more restrictions, each one
kind with a reference:
- `cz_vrat`: a highly risky agent, decree 474/2002 Sb., Annex 1.
- `cz_rat`: a risky agent, decree 474/2002 Sb., Annex 2.
- `dual_use`: an item of Annex I of 2021/821, with the entry (for example
  1C351.c) and the delegated act it was read in, because the annex is
  replaced every year.
- `quarantine_pest`: a Union quarantine pest of 2019/2072.
- `gmo`: a GMO in contained use, with its category.

One strain can carry several kinds. Ralstonia solanacearum race 3 biovar 2
is dual-use, a RAT and a quarantine pest at once. A strain with any
restriction is a regulated strain in this ADR.

**Lab authorisation.** A `cz_vrat` or `quarantine_pest` strain is accepted
only while its lab holds a valid authorisation row for that kind: permit
reference, issuer (SÚJB or ÚKZÚZ), valid from and expiry. The accession
service checks it. Rows are never deleted. A permit that ends gets an end
date. What an expired authorisation does to strains already held is decided
with the biosafety gates.

**Storage location of regulated strains.** Where a regulated strain is
stored is visible only to a person holding a separate permission, granted
to that person in that lab. No lab role implies it. Even then the location
is masked until the person reveals it explicitly, and each reveal is an
audit record (who, which strain, when, the request) written before the
response. List endpoints and exports never return it. This also meets
ASVS 14.2.6 (masked unless specifically viewed).

**Two-person rule.** Destruction, deaccession and distribution of a
regulated strain take effect only after a second person confirms them. The
first person requests, a different person who may perform the action
confirms. Nobody confirms their own request. The event holds both
identities and both times. The set of actions is a lab setting: these
three always, and a lab (a VRAT holder in particular) can add more.

**Second factor.** Sign-in needs a second factor on every login path, the
admin included. WebAuthn is the primary method, with several keys per
user. TOTP is the fallback. Recovery codes are valid for 24 hours. SMS is
never offered.

**Tamper evidence.** Every audit row (service events and row changes) joins
a hash chain: each row's hash covers its content and the previous hash, so
a row edited, removed or inserted inside the database breaks the chain from
that point. A command verifies the chain. Once a day the head of the chain
gets a qualified electronic timestamp from a qualified trust service
provider (eIDAS, Regulation (EU) No 910/2014, Article 41), which carries a
legal presumption of its date and of the integrity of the data it covers.
Someone who can edit rows can recompute the chain, but the stamped heads
then no longer match.

## Migration impact

None in this ADR. Each decision lands with its feature: risk group,
pathogenicity, restrictions and lab authorisations with the strain registry
(#11), location masking with storage (#14), the two-person rule with
distribution (#18) and deaccession (#20). The second factor and the hash
chain get issues of their own. The chain must exist before the first
production data, or the rows written before it stay outside it.

## Consequences

+ A regulated strain cannot enter a lab that may not hold it, and its
  location reaches only the people named for it.
+ No single account can destroy, deaccession or ship a regulated strain.
+ An edit of the history is detectable from outside the database.
- More friction: a reveal per look at a location, a second person for the
  gated actions, a hardware key per person.
- A qualified timestamp is a paid service from an external provider. A
  missed day leaves a gap in the anchors, not in the chain.
- The chain proves that history is intact. It does not stop someone with
  database access from changing data, only makes it visible.
- The app records decisions about people and locations. The locks stay the
  lab's duty; the app does not replace them. The list of the people with
  access to the VRAT agents (§ 14a(4)) is kept in the app (amendment of
  2026-11-03).

## Alternatives considered

- ASVS level 2 alone: no hardware factor, no step-up and no log of reads of
  sensitive data, which are the gaps that matter for agents like these.
  Full level 3: costly in places that add little here.
- Locations visible to every lab member, or a permission without masking:
  WHO's guidance asks for few people, and a masked value cannot be shoulder
  surfed or scraped from a list.
- Two persons for every register entry or every reveal: makes daily work
  hard. A lab that needs it can add the action.
- TOTP only: phishable. SMS: forbidden at ASVS level 3 (6.6.1). The host's
  single sign-on: moves the factor out of our control. It stays an option
  if the host requires it.
- Append-only tables and roles alone (today, ADR 0005): an owner can still
  rewrite rows. A chain without an anchor: whoever can edit rows can
  recompute it. A qualified electronic ledger (eIDAS Articles 45k, 45l):
  more than a lab register needs.

## Open questions

Not decided. Each needs an answer before the feature that depends on it:
- Standard alignment: align with ISO 35001 (biorisk management, clauses
  7.5.3, 7.5.4, 8.5 and 7.2.2) and do not certify yet. That is the
  recommendation, because edition 2 is in preparation.
- Hosting: decided by the 2026-11-08 amendment as requirements rather than
  a provider. Which host is bought is not a question for this document.
- Read logging: how far it goes beyond the location reveals decided above.
- Retention: decided by the addendum of 2026-12-08 (#356) for the register
  book, the GMO diary, destruction records and VRAT access entries. Still
  open: ABS records 20 years after the end of use and export records 5 years,
  which have no record class of their own yet.
- The SÚJB register: an electronic register in the app, or the bound book
  SÚJB's guidance describes, with the app printing and reconciling it. The
  electronic one needs SÚJB's acceptance in writing.
- Cybersecurity act scope: whether the host registers a service under
  264/2025 Sb. and puts this system in its scope. That is the host's
  decision. If it does, its measures become legal duties with deadlines.
  The 2026-11-08 amendment states what we hold ready for that case.
- Backups: the requirements are in the 2026-11-08 amendment. What is still
  open is the schedule and the proof of a restore, which #177 answers.

## Sources

Czech law (zakonyprolidi.cz, version in force on 2026-10-18):
- Act 281/2002 Sb.: https://www.zakonyprolidi.cz/cs/2002-281
- Decree 474/2002 Sb., lists replaced by 570/2025 Sb. from 1.1.2026:
  https://www.zakonyprolidi.cz/cs/2002-474,
  https://www.zakonyprolidi.cz/cs/2025-570
- SÚJB on the register:
  https://sujb.gov.cz/zakaz-biologickych-zbrani/evidence-biologickych-agens-a-toxinu
- Nařízení vlády 361/2007 Sb.: https://www.zakonyprolidi.cz/cs/2007-361
- Act 326/2004 Sb. (plant health): https://www.zakonyprolidi.cz/cs/2004-326
- Act 78/2004 Sb. (GMO): https://www.zakonyprolidi.cz/cs/2004-78
- Act 264/2025 Sb. (cybersecurity): https://www.zakonyprolidi.cz/cs/2025-264,
  decree 408/2025 Sb. (regulated services):
  https://www.zakonyprolidi.cz/cs/2025-408

EU law (Official Journal as first published):
- Directive 2000/54/EC: https://eur-lex.europa.eu/eli/dir/2000/54/oj
- Regulation (EU) 2021/821:
  http://publications.europa.eu/resource/celex/32021R0821, Annex I as
  replaced by Delegated Regulation (EU) 2025/2003:
  http://publications.europa.eu/resource/celex/32025R2003
- Regulation (EU) 2016/2031 and Implementing Regulation (EU) 2019/2072:
  http://publications.europa.eu/resource/celex/32016R2031,
  http://publications.europa.eu/resource/celex/32019R2072
- eIDAS, Regulation (EU) No 910/2014:
  http://publications.europa.eu/resource/celex/32014R0910, amended by
  Regulation (EU) 2024/1183:
  http://publications.europa.eu/resource/celex/32024R1183

Standards and guidance:
- OWASP ASVS 5.0.0: https://github.com/OWASP/ASVS/tree/v5.0.0/5.0/en
- WHO Laboratory biosecurity guidance (2024):
  https://www.who.int/publications/i/item/9789240095113
- ISO 35001:2019, under revision:
  https://committee.iso.org/standard/71293.html

Revisit when: the host answers the scope question, SÚJB answers on the
electronic register, ISO 35001 edition 2 is published, a new ASVS version
is released, or the lab plans work with risk group 4.

## Amendments

Each amendment or addendum to this decision is its own file in
[0009/](0009/), named `YYYY-MM-DD-<first issue>-<short slug>.md`. The decision above is the
text of 2026-10-18; read it together with the amendments, newest last.

A new amendment is a new file in `docs/decisions/0009/` plus one line in this index, in date
order. Do not append it to this file: parallel branches would conflict at its end. A test
(`backend/cultures/core/tests/test_adr_amendments.py`) fails when a file is not listed or a
line points to no file.

- [Amendment 2026-10-19: location masking as built (#16)](0009/2026-10-19-16-location-masking-as-built.md)
- [Amendment 2026-10-20: the box grid (#15)](0009/2026-10-20-15-the-box-grid.md)
- [Amendment 2026-10-20: distribution of regulated strains (#18, part A)](0009/2026-10-20-18-distribution-of-regulated-strains.md)
- [Amendment 2026-10-22: the shipment before the second person (#88)](0009/2026-10-22-88-the-shipment-before-the-second-person.md)
- [Amendment 2026-10-22: the second person at shipment (#89)](0009/2026-10-22-89-the-second-person-at-shipment.md)
- [Amendment 2026-10-23: the documents of a shipment (#90)](0009/2026-10-23-90-the-documents-of-a-shipment.md)
- [Amendment 2026-10-24: a restriction ends by two people (#105)](0009/2026-10-24-105-a-restriction-ends-by-two-people.md)
- [Amendment 2026-10-27: a regulated strain leaves the collection by two people (#20)](0009/2026-10-27-20-a-regulated-strain-leaves-the-collection.md)
- [Amendment 2026-10-27: the reveal log (#83)](0009/2026-10-27-83-the-reveal-log.md)
- [Amendment 2026-10-31: a confirmed proposal holds what it confirmed (#151)](0009/2026-10-31-151-a-confirmed-proposal-holds-what-it.md)
- [Amendment 2026-11-02: no vial of a regulated strain is destroyed by one person (#158)](0009/2026-11-02-158-no-vial-of-a-regulated-strain.md)
- [Amendment 2026-11-02: the loss of a VRAT or RAT vial is reported to the police (#159)](0009/2026-11-02-159-the-loss-of-a-vrat-or.md)
- [Amendment 2026-11-03: the app keeps the VRAT access list (#167)](0009/2026-11-03-167-the-app-keeps-the-vrat-access.md)
- [Amendment 2026-11-03: the destruction record and its second person (#160)](0009/2026-11-03-160-the-destruction-record-and-its-second.md)
- [Amendment 2026-11-04: the hash chain and its anchors as built (#175)](0009/2026-11-04-175-the-hash-chain-and-its-anchors.md)
- [Amendment 2026-11-04: a lower risk group takes two people, and every change its basis (#174)](0009/2026-11-04-174-a-lower-risk-group-takes-two.md)
- [Amendment 2026-11-04: shipments that break a source (#173)](0009/2026-11-04-173-shipments-that-break-a-source.md)
- [Amendment 2026-11-08: hosting requirements, not a vendor (#198)](0009/2026-11-08-198-hosting-requirements-not-a-vendor.md)
- [Amendment 2026-11-08: the official lists are in the app (#169)](0009/2026-11-08-169-the-official-lists-are-in-the.md)
- [Amendment 2026-11-08: a restriction points at its list entry (#169)](0009/2026-11-08-169-a-restriction-points-at-its-list.md)
- [Amendment 2026-11-08: the lists suggest, a person records (#169)](0009/2026-11-08-169-the-lists-suggest-a-person-records.md)
- [Amendment 2026-11-09: every risk group says what it rests on (#169)](0009/2026-11-09-169-every-risk-group-says-what-it.md)
- [Amendment 2026-11-09: the managers see where the record and the lists disagree (#169)](0009/2026-11-09-169-the-managers-see-where-the-record.md)
- [Amendment 2026-11-12: the UN number of a GMO shipment follows the record (#197)](0009/2026-11-12-197-the-un-number-of-a-gmo.md)
- [Amendment 2026-11-12: the seeds hold real taxa and read their classification from the lists (#211)](0009/2026-11-12-211-the-seeds-hold-real-taxa-and.md)
- [Amendment 2026-11-13: a quarantine pest goes out only to a recorded isolation facility (#197)](0009/2026-11-13-197-a-quarantine-pest-goes-out-only.md)
- [Amendment 2026-11-14: a quarantine pest in the seeds, at a group of the collection's own (#221)](0009/2026-11-14-221-a-quarantine-pest-in-the-seeds.md)
- [Amendment 2026-11-16: a location grant takes a second manager (#267)](0009/2026-11-16-267-a-location-grant-takes-a-second.md)
- [Amendment 2026-11-21: the second factor is built (#176)](0009/2026-11-21-176-the-second-factor-is-built.md)
- [Amendment 2026-11-23: the client of a timestamp provider (#283)](0009/2026-11-23-283-the-client-of-a-timestamp-provider.md)
- [Amendment 2026-11-30: a permit covers named agents and quantities, and its end is acted on (#170)](0009/2026-11-30-170-a-permit-covers-named-agents-and.md)
- [Amendment 2026-12-01: the VRAT and RAT register in the app (#171)](0009/2026-12-01-171-the-vrat-and-rat-register-in.md)
- [Addendum 2026-12-02: the lab's RAT notice to SÚJB (#181)](0009/2026-12-02-181-the-lab-s-rat-notice-to.md)
- [Addendum 2026-12-02: the lab's authorisation for contained use of GMOs (#182)](0009/2026-12-02-182-the-lab-s-authorisation-for-contained.md)
- [Addendum 2026-12-05: the GMO operating diary (#183)](0009/2026-12-05-183-the-gmo-operating-diary.md)
- [Addendum 2026-12-06: the notice to the public health authority and escapes (#184)](0009/2026-12-06-184-the-notice-to-the-public-health.md)
- [Addendum 2026-12-06: names kept on the retained records (#351)](0009/2026-12-06-351-names-kept-on-the-retained-records.md)
- [Addendum 2026-12-07: the VRAT access list per workplace and the yearly training (#329, #330)](0009/2026-12-07-329-the-vrat-access-list-per-workplace.md)
- [Addendum 2026-12-07: the register book (#355)](0009/2026-12-07-355-the-register-book.md)
- [Addendum 2026-12-08: the GMO final report and the GMO training (#354)](0009/2026-12-08-354-the-gmo-final-report-and-the.md)
- [Addendum 2026-12-08: notices when regulated material crosses the border (#172)](0009/2026-12-08-172-notices-when-regulated-material-crosses-the.md)
- [Addendum 2026-12-08: retention per record class and erasures after a restore (#356)](0009/2026-12-08-356-retention-per-record-class-and-erasures.md)
- [Addendum 2026-12-08: the notice of the end of the quarantine activity (#162)](0009/2026-12-08-162-the-notice-of-the-end-of.md)
- [Addendum 2026-12-14: a quarantine pest's permit ends, and only its pests carry it on (#394)](0009/2026-12-14-394-a-quarantine-pest-s-permit-ends.md)
- [Addendum 2026-12-14: RAT escapes and the yearly RAT training (#397)](0009/2026-12-14-397-rat-escapes-and-the-yearly-rat.md)
- [Addendum 2026-12-15: Category A by the ADR table, P904 for UN 3245 (#401)](0009/2026-12-15-401-category-a-by-the-adr-table.md)
- [Addendum 2026-12-22: the order of the chain follows the lock (#436)](0009/2026-12-22-436-the-order-of-the-chain-follows.md)
- [Addendum 2026-12-23: the chain refuses a write outside READ COMMITTED (#443)](0009/2026-12-23-443-the-chain-refuses-a-write-outside.md)
- [Addendum 2026-12-26: the database sets the values of every audit row, anchors that count, sign-in events (#461)](0009/2026-12-26-461-the-database-sets-the-values-of.md)
- [Addendum 2026-12-26: a location grant ends with the account, and superusers reset a superuser (#508)](0009/2026-12-26-508-a-location-grant-ends-with-the.md)
- [Addendum 2026-12-27: a manager's own entry and training take a second manager, the admin asks a fresh second factor, superusers issue some enrolment codes (#518)](0009/2026-12-27-518-a-managers-own-entry-and.md)
- [Addendum 2026-12-31: the lab's permit is asked at the receipt of a deposit (#455)](0009/2026-12-31-455-the-permit-is-asked-at-the-receipt.md)
