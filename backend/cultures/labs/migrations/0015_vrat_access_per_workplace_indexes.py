"""#329: one open VRAT access entry per person and workplace, built without locking writes.

The new partial unique index is built before the old one (one open entry per person and lab) is
dropped, so the table is never without one. CREATE and DROP INDEX CONCURRENTLY cannot run in a
transaction, hence atomic = False and a migration of its own, and Django has no operation for a
unique index, hence the SQL with the constraints kept in the model state (as strains 0013). If it
is interrupted, PostgreSQL leaves an INVALID index: drop it (DROP INDEX CONCURRENTLY with its name)
and migrate again. Going back fails while a person holds open entries on two workplaces of a lab.
"""

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models

NEW, OLD = "labs_vrataccess_one_open_per_workplace", "labs_vrataccess_one_open"


def unique(name: str, columns: str) -> str:
    return (
        f"CREATE UNIQUE INDEX CONCURRENTLY {name} ON labs_vrataccess ({columns})"
        " WHERE ended_at IS NULL;"
    )


def drop(name: str) -> str:
    return f"DROP INDEX CONCURRENTLY {name};"


class Migration(migrations.Migration):
    atomic = False

    dependencies = [("labs", "0014_vrat_access_workplace_training")]

    operations = [
        AddIndexConcurrently(
            model_name="vrataccess",
            index=models.Index(fields=["workplace", "user"], name="labs_vrataccess_wp_user_idx"),
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(unique(NEW, "workplace_id, user_id"), drop(NEW))
            ],
            state_operations=[
                migrations.AddConstraint(
                    model_name="vrataccess",
                    constraint=models.UniqueConstraint(
                        fields=["workplace", "user"],
                        condition=models.Q(ended_at__isnull=True),
                        name=NEW,
                    ),
                ),
            ],
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunSQL(drop(OLD), unique(OLD, "lab_id, user_id"))],
            state_operations=[migrations.RemoveConstraint(model_name="vrataccess", name=OLD)],
        ),
    ]
