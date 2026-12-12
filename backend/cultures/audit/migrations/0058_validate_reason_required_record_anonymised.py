"""Validates the reason constraint 0057 added NOT VALID, in a transaction of its own (see 0048)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("audit", "0057_reason_required_record_anonymised")]

    operations = [
        migrations.RunSQL(
            "ALTER TABLE audit_auditevent VALIDATE CONSTRAINT audit_auditevent_reason_required;",
            migrations.RunSQL.noop,
        ),
    ]
