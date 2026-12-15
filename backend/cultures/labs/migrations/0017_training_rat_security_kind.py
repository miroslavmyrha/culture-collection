"""The training kind RAT security (#397): act 281/2002 Sb., § 17c(1) d) asks a yearly training of
every person with access to a risky agent (RAT). Only the choices change; no column, no data."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("labs", "0016_vrat_access_workplace_training_guards")]

    operations = [
        migrations.AlterField(
            model_name="training",
            name="kind",
            field=models.CharField(
                choices=[
                    ("vrat_security", "Security of highly risky agents (VRAT)"),
                    ("rat_security", "Security of risky agents (RAT)"),
                    ("gmo", "Contained use of GMOs"),
                    ("other", "Other"),
                ],
                max_length=20,
            ),
        ),
    ]
