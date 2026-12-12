"""Validates the reason constraint 0055 added NOT VALID, in a transaction of its own (see 0048)."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("audit", "0055_reason_required_training")]

    operations = [
        migrations.RunSQL(
            "ALTER TABLE audit_auditevent VALIDATE CONSTRAINT audit_auditevent_reason_required;",
            migrations.RunSQL.noop,
        ),
    ]
