"""P904, the packing instruction of UN 3245 (ADR 2025 4.1.4.1, #401): a package of UN 3245 is
packed to P904, and P904 is the packing of no other number. P650 stays the packing of UN 3373.

The check of the packing values takes the new value; the new check holds the pair. A row
written before this migration with UN 3245 in another packing makes it fail: a shipping record
is never rewritten, so a person reads such a row before the migration runs. The query
that finds these rows is in ADR 0009, addendum 2026-12-15 (#401).
"""

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('deposits', '0006_deposit_sent_from'),
        ('distribution', '0023_un3245_for_a_gmo_only'),
        ('labs', '0016_vrat_access_workplace_training_guards'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='shipment',
            name='distribution_shipment_un3373_in_p650',
        ),
        migrations.RemoveConstraint(
            model_name='shipmentpreparation',
            name='distribution_shipmentpreparation_un3373_in_p650',
        ),
        migrations.AlterField(
            model_name='shipment',
            name='packing_instruction',
            field=models.CharField(choices=[('p650', 'P650'), ('p904', 'P904'), ('triple_packaging', 'Basic triple packaging')], max_length=20),
        ),
        migrations.AlterField(
            model_name='shipmentpreparation',
            name='packing_instruction',
            field=models.CharField(choices=[('p650', 'P650'), ('p904', 'P904'), ('triple_packaging', 'Basic triple packaging')], max_length=20),
        ),
        migrations.AddConstraint(
            model_name='shipment',
            constraint=models.CheckConstraint(condition=models.Q(('packing_instruction__in', ['p650', 'p904', 'triple_packaging']), models.Q(models.Q(('transport_class', 'un3373'), _negated=True), ('packing_instruction', 'p650'), _connector='OR')), name='distribution_shipment_un3373_in_p650'),
        ),
        migrations.AddConstraint(
            model_name='shipment',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('packing_instruction', 'p904'), ('transport_class', 'un3245')), models.Q(models.Q(('transport_class', 'un3245'), _negated=True), models.Q(('packing_instruction', 'p904'), _negated=True)), _connector='OR'), name='distribution_shipment_un3245_in_p904'),
        ),
        migrations.AddConstraint(
            model_name='shipmentpreparation',
            constraint=models.CheckConstraint(condition=models.Q(('packing_instruction__in', ['p650', 'p904', 'triple_packaging']), models.Q(models.Q(('transport_class', 'un3373'), _negated=True), ('packing_instruction', 'p650'), _connector='OR')), name='distribution_shipmentpreparation_un3373_in_p650'),
        ),
        migrations.AddConstraint(
            model_name='shipmentpreparation',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('packing_instruction', 'p904'), ('transport_class', 'un3245')), models.Q(models.Q(('transport_class', 'un3245'), _negated=True), models.Q(('packing_instruction', 'p904'), _negated=True)), _connector='OR'), name='distribution_shipmentpreparation_un3245_in_p904'),
        ),
    ]
