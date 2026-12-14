# Addendum 2026-12-02: the lab's authorisation for contained use of GMOs (#182)

Act 78/2004 Sb., § 4(2): the authorisation for contained use arises from a permit, or a
notification; § 16(2): by notification for risk categories 1 and 2, by permit for 3 and 4;
§ 16(3): filed before the first contained use in the contained space; § 15(2): the space meets the
category of the use or a higher one; § 16a(3): category 1 at once, category 2 after 45 days or
earlier with the ministry's consent; § 16a(4), (5): a new category 1 GMO by its risk assessment, a
new category 2 GMO by a new notification; § 16c(4): a permit is limited in time, and a renewal
asked at least 60 days before its expiry lets the use go on until the decision.

| Rule | Source | Decision |
|---|---|---|
| R-GMO-01 | § 4(2), § 15(2), § 16(4) b) | Mirek, 2026-12-02: an authorisation (`biosafety.GmoAuthorisation`) covers the GMOs it names (`GmoOrganism`), never a whole category, each up to its category. Mirek, 2026-12-03: a GMO is a record of the lab's list (`biosafety.LabGmo`); a strain's GMO restriction points to it (`StrainRestriction.gmo`), picked from the list in the form, and is covered by the record, not by text. A catalogue row and a seed name the GMO by its name, which must be on the list. |
| R-GMO-02 | § 16(3), § 16(4) d) | Mirek, 2026-12-02: an authorisation belongs to one workplace (#171), the contained space. A preservation asks the one of the workplace its vials go to, a revival the one its vial counts in; an accession, a restriction and a passage one at any workplace of the lab. |
| R-GMO-03 | § 16(2), § 16a(3) | Category 1 from its filing day; category 2 from the day after its 45 days, counted by the administrative code from the day after filing (filed 1 October: from 16 November; Mirek, 2026-12-03; Q-MZP-1 for confirmation), or the ministry's consent day when earlier, entered with the notification and never later (Mirek, 2026-12-03); a permit from the day it took legal effect. Czech days. |
| R-GMO-04 | § 16c(4) | Mirek, 2026-12-02: as the act says. A renewal request (`GmoPermitRenewal`) filed at least 60 days before the permit's last day keeps it covering until the decision is recorded; granted, the last day moves; refused, it covers to the day before the decision. Mirek, 2026-12-03: one request a permit; another scope or term is a new permit. Home warns 90 days before the last day. |
| R-GMO-05 | § 16a(4), (5), § 16c(1) | A notification takes a new category 1 GMO by its risk assessment, usable from its day; nothing else joins an authorisation once recorded. |
| R-GMO-06 | ADR 0005 | Never deleted; an authorisation gets only its end, once, with a reason the audit catalogue demands (audit 0051; Mirek, 2026-12-02); its GMOs never change and are of its lab's list; a GMO of the list is never renamed; a renewal gets its decision once. |
| R-GMO-07 | § 4(2) | Mirek, 2026-12-02: a GMO held without an authorisation that covers it today takes no new work; marking to destroy, destruction and shipment stay open; Home shows the managers each strain. |

- **Strains recorded before #182.** Their GMO restriction points to no GMO of the list (migration
  strains 0021 leaves it empty), so they stop (R-GMO-07) until a curator ends the restriction and
  records it again with the GMO picked from the list (kept by Mirek on 2026-12-03). The UN number
  of a GMO shipment (amendment 2026-11-12) is unchanged.
- **Recording.** Staff record an authorisation with its GMOs (they join the lab's list) and a
  category 2 consent, an end, a GMO added by a risk assessment and a permit's renewal in the
  admin; the API reads the authorisations on the permits page and the lab's list for the GMO
  select; a manager form comes with #320.
- **Open.** Q-MZP-1: the ministry's own count of the 45 days, for confirmation.
