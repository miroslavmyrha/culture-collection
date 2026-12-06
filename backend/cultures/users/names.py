"""Names kept on a retained record (Mirek's decision of 2026-12-05, #183, #351).

A regulated record that the law keeps for years (the SÚJB register, decree 474/2002 Sb. § 6a; the
GMO diary, act 78/2004 Sb. § 19 b); destruction records; the VRAT access list) names the people who
wrote, signed, witnessed or confirmed it. The name is stored on the record as it is at that moment:
erasing the person later (users.services.user_erase) clears the user's names, never the record's,
because keeping them is a legal obligation (GDPR Art. 6(1)(c), 17(3)(b)).
"""

from cultures.core.exceptions import RuleViolation

from .models import User


class NameMissing(RuleViolation):
    default_code = "name_missing"
    default_detail = (
        "Your first and last name are not recorded: a record kept by law names who wrote, signed"
        " or confirmed it, so an administrator records them first."
    )


def full_name(user: User) -> str:
    """The first and last name as the user row holds them now, empty when none is recorded."""
    return f"{user.first_name.strip()} {user.last_name.strip()}".strip()


def has_name(user: User) -> bool:
    return bool(user.first_name.strip()) and bool(user.last_name.strip())


def signing_name(user: User, attr: str | None = None, detail: str | None = None) -> str:
    """The first and last name to keep on a record, refused when either is missing: the signing
    person's own (`attr` None, `detail` or the default text), or another member's on `attr`."""
    if has_name(user):
        return full_name(user)
    if attr is None:
        raise NameMissing(detail) if detail else NameMissing
    raise NameMissing(
        "This member's first and last name are not recorded: an administrator records them first.",
        attr=attr,
    )
