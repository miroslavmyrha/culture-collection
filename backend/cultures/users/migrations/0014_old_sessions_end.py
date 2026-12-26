"""The sessions of Django's own table end (#460): SESSION_ENGINE now reads users_session, so
nothing reads django_session any more, and clearsessions no longer clears it. Everyone signs in
again once. Backwards there is nothing to bring back.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("sessions", "0001_initial"),
        ("users", "0013_session"),
    ]

    operations = [
        migrations.RunSQL("DELETE FROM django_session", reverse_sql=migrations.RunSQL.noop),
    ]
