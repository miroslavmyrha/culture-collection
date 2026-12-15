# Amendment 2026-11-03: the app keeps the VRAT access list (#167)

Act 281/2002 Sb., § 14a, as in force from 2022-02-01 (zakonyprolidi.cz):

> (4) Držitel povolení je povinen vytvořit a aktualizovat seznam osob, které mají přístup k vysoce
> rizikovému biologickému agens nebo toxinu.
>
> (5) Držitel povolení, který provozuje pracoviště podle § 5 odst. 6, kde se nakládá s vysoce
> rizikovým biologickým agens nebo toxinem, je povinen vytvořit seznam osob, které mají na toto
> pracoviště přístup.

(4): the permit holder makes and keeps up to date a list of the people who have access to a VRAT
agent or toxin. Not making it or not updating it is an offence of the permit holder (§ 21a(2)(f)),
fined up to 500 000 Kč (§ 21a(4)(c)). Until now the consequences above left this list to the lab
outside the app. The witness of a VRAT destruction (#160) must be a person on it, so the app keeps
it (decided by the maintainer on 2026-11-03: the witness only from people with approved access).
The act says nothing about the list's form or content; the app keeps who, from when, until when,
and who decided it, with a reason both ways.

**A row per person and lab, not a role.** `labs.VratAccess` names a user and a lab, who put them
on the list, when and why, and when, by whom and why the entry ended. One open entry per user and
lab (a partial unique index); a new entry is a new row, so the rows are the list's history. It is
in no role's `GRANTS`. A lab's managers put members on it and end entries (`labs.manage_members`,
like the location grant), each with a reason: `vrat_access_granted` and `vrat_access_ended`, both
`reason_required`. The events hold the person's public id, never a name. Separate from
`labs.LocationGrant`: seeing where a regulated strain is stored is not access to the agent, and
access to the agent does not need the place on a screen. They are not linked (see below).

**Only an active member is on it.** The service locks the user's row, then the lab, re-reads the
manager's role and refuses a user who is inactive, unknown or not a member of the lab, with the
same field error. Leaving the lab (`membership_delete`, so also `member_remove`), a deactivation
(`user_deactivate`, `users_deactivate`) and an erasure (`user_erase`) end the person's open
entries in the same transaction, under the lab lock, with a reason that names nobody ("The member
left the lab.", "The account was deactivated.", "The account was erased."). Activating the account
again or adding the person back does not reopen anything: a manager puts them on the list anew.

**Held by the database.** A guard trigger (`labs` 0006) refuses DELETE, any change but the one
end, and a reopening; on INSERT it refuses an entry that starts ended or names a user who is not
an active member of the lab. Two deferred constraint triggers hold the other direction at commit:
an account that became inactive holds no open entry, and a membership that is gone leaves no open
entry in its lab. The services end the entries before they deactivate or delete, so these hold
also in a session that set its constraints immediate. Every column is row-audited; the runtime role
has SELECT, INSERT and UPDATE, no DELETE.

**Erasure.** An erased person's entries stay: they are the history SÚJB may check. Until #351 the
row pointed at the tombstone user and the list showed `erased-<public_id>` with no name. Mirek's
decision of 2026-12-05 (#351): the entry keeps the first and last name of the person and of who
put them on and took them off, as they were (`person_name`, `granted_by_name`, `ended_by_name`);
an erasure clears the user's names, never the entry's. Legal basis: the obligation to keep the
list (act 281/2002 Sb. § 14a(4)), GDPR Art. 6(1)(c) and 17(3)(b), as for a shipment recipient's
contact above.

**The question #160 asks.** `labs.selectors.has_vrat_access(user=, lab=, at=)`: whether the user
was on the lab's list at that moment (an entry created at or before it, not ended by then). It
reads the list's history, so it answers for a past moment as well; a service that decides on the
present holds the lab lock.

**On screen and on paper.** The lab page shows managers the list: who is on it now with an End
action, the form to put a member on it, and the ended entries. A printable page
(`/labs/<lab>/vrat-access`) shows the lab, the lab's SÚJB VRAT permits in force today
(`biosafety.LabAuthorisation` of kind `cz_vrat`, valid or expiring soon) or that none is, every
entry with from and until, who decided and why, and when it was printed; on paper the bar, the tabs
and the buttons are left out. The API refuses every other role (403 on the list, 404 on an
entry) and the screens show them neither.

**Not done here.** The list of the people with access to the workplace (§ 14a(5)) and the yearly
training of everyone with access (§ 14a(6), an offence under § 21a(2)(h)) stay the lab's duty
outside the app. A lab may keep the list before it holds a permit; nothing requires a permit to put
someone on it. Linking the list to the location grant (granting one with the other, or requiring
one for the other) is left out until a lab says how it works: the law ties neither to the other.

Migration impact: additive, `labs` 0005 and 0006 (the table, then its row audit and guards, with
the two deferred triggers on `users_user` and `labs_membership`), and two more event types in the
reason constraint of `audit_auditevent` (`audit` 0030, NOT VALID, validated by 0031). Reversible:
`migrate labs 0004` and `migrate audit 0029`.
