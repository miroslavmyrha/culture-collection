# Addendum 2026-12-06: names kept on the retained records (#351)

Mirek's decision of 2026-12-05, after an audit: a record kept by law keeps the first and last name
of who wrote, signed, recorded, witnessed or confirmed it, stored on the record when the act
happens; an erasure (users.services.user_erase) clears the user's names, never the record's (GDPR
Art. 6(1)(c), 17(3)(b)). The GMO diary did so first (#183); #351 applies it to:

| Record | Names kept | Refused without a name | Source |
|---|---|---|---|
| SÚJB register line | `signed_by_name`; `written_by_name` | the keeper's signature, opening and correction | decree 474/2002 Sb. § 5(3) a) 5, § 5(4), § 6a |
| Destruction record | `recorded_by_name`, `witness_name`, `confirmed_by_name`, `entered_in_error_by_name` | recording and witnessing a record that waits for a confirmation (regulated), confirming, entering in error | ADR above, #160 |
| VRAT access entry | `person_name`, `granted_by_name`, `ended_by_name` | putting a person on the list, by a manager with a name | act 281/2002 Sb. § 14a(4) |

The helper is `cultures.users.names` (`signing_name`, `NameMissing`, code `name_missing`). Prints
and exports show the names, never the username: the register CSV's signer column prints
`signed_by_name`, or "(name not recorded)" for a line signed before #351 by a person whose name was
never recorded. Existing rows got the names their users held at the migration (lineage 0022, labs
0013); a row whose user had no name or was already erased keeps it empty: the honest record of
what was known. A movement's own register line keeps its mover's name when one is recorded and is
never refused for it (the decree asks the designated person's signature, not the mover's); ending
a VRAT access is never held back for a missing name, it only records the name the ender has.
