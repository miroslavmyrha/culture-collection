"""users_securitykey: the sign count and updated_at leave the row audit (#333).

Both change with every sign-in by a key, which writes no service event, so every such sign-in
left a row change audit_reconcile reported as no_event. They join last_used_at as plain
exclusions, as a TOTP device's last step and a user's last login are. The guard of users 0009
still refuses a lower count; enrolment, rename and removal keep their rows and events. The
values are those of audit.registry.ROW_AUDITED_TABLES["users_securitykey"].
"""

from django.db import migrations

from cultures.audit.operations import attach_row_audit, detach_row_audit


class Migration(migrations.Migration):
    dependencies = [("users", "0011_enrolment_code_audit_and_guard")]

    operations = [
        detach_row_audit(
            "users_securitykey",
            label="users.securitykey",
            exclude=("last_used_at",),
            secret=("credential_id", "public_key"),
        ),
        attach_row_audit(
            "users_securitykey",
            label="users.securitykey",
            exclude=("sign_count", "last_used_at", "updated_at"),
            secret=("credential_id", "public_key"),
        ),
    ]
