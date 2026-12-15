"""The table refuses risk group 4, as the services do (R-RISK-02, #125).

The services refuse group 4 at accession and on every change (ADR 0009). The CHECK took 1 to 4,
so a write past the services could hold a strain the collection refuses. Decided 2026-12-14 in
ADR 0010: the table refuses it too.

Adding the CHECK reads every row: a strain of group 4, which only a write past the services can
have made, makes this migration fail. A person reads such a row before it runs. A proposal needs
no change of its own: the guard of migration 0018 holds its from-group to the strain's group.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("strains", "0021_restriction_gmo_record"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="strain",
            name="strains_strain_risk_group_1_to_4",
        ),
        migrations.AddConstraint(
            model_name="strain",
            constraint=models.CheckConstraint(
                condition=models.Q(("risk_group__gte", 1), ("risk_group__lte", 3)),
                name="strains_strain_risk_group_1_to_3",
            ),
        ),
    ]
