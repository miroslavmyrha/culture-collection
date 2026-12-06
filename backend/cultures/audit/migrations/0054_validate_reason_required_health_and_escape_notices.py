"""Validates the reason constraint 0053 added NOT VALID, in a transaction of its own (see 0048)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("audit", "0053_reason_required_health_and_escape_notices")]

    operations = [
        migrations.RunSQL(
            "ALTER TABLE audit_auditevent VALIDATE CONSTRAINT audit_auditevent_reason_required;",
            migrations.RunSQL.noop,
        ),
    ]
