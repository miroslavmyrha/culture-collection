"""What the depositor states at the receipt (#455): whether the material is a VRAT or a
quarantine pest, and the entry of each list.

Two nullable foreign keys without an index, as strains 0015: nothing looks a deposit up by its
entry. A deposit from before this migration reads as not asked, and stays so: the receipt never
changes (the guard of 0003). Migration 0008 adds the guard of a new receipt.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('biosafety', '0019_category_a_guards_and_load'),
        ('deposits', '0006_deposit_sent_from'),
    ]

    operations = [
        migrations.AddField(
            model_name='deposit',
            name='restrictions_stated',
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddField(
            model_name='deposit',
            name='stated_quarantine_pest',
            field=models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='biosafety.regulatorylistentry'),
        ),
        migrations.AddField(
            model_name='deposit',
            name='stated_vrat',
            field=models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='biosafety.regulatorylistentry'),
        ),
        migrations.AddConstraint(
            model_name='deposit',
            constraint=models.CheckConstraint(condition=models.Q(('restrictions_stated', True), models.Q(('stated_quarantine_pest__isnull', True), ('stated_vrat__isnull', True)), _connector='OR'), name='deposits_deposit_entry_only_when_stated'),
        ),
    ]
