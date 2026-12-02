"""Validates the reason constraint 0049 added NOT VALID, in a transaction of its own (see 0048)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("audit", "0049_reason_required_rat_notice")]

    operations = [
        migrations.RunSQL(
            "ALTER TABLE audit_auditevent VALIDATE CONSTRAINT audit_auditevent_reason_required;",
            migrations.RunSQL.noop,
        ),
    ]
