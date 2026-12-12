"""The register books (#355): a book per workplace and group (VRAT, RAT) with its opening page,
its close and its handover (decree 474/2002 Sb., § 4 odst. 2, § 5 odst. 3 a), 5, § 6a; act
281/2002 Sb., § 16 odst. 3), its designated persons who signed it, and the lab's statutory
representatives who sign its opening page (Mirek's decision of 2026-12-07). A sheet gets its book; the
sheet's link is nullable here and filled with one book per workplace and group in 0024.
"""

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('biosafety', '0014_health_notice_audit_and_guard'),
        ('labs', '0013_vrataccess_names_fill_and_guard'),
        ('lineage', '0023_witness_access_workplace_training'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RegisterBook',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('public_id', models.UUIDField(default=uuid.uuid4, editable=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('book', models.CharField(choices=[('cz_vrat', 'Highly risky agent (VRAT), decree 474/2002 Sb., Annex 1'), ('cz_rat', 'Risky agent (RAT), decree 474/2002 Sb., Annex 2'), ('dual_use', 'Dual-use item, Regulation (EU) 2021/821, Annex I'), ('quarantine_pest', 'Union quarantine pest, Regulation (EU) 2019/2072, Annex II'), ('gmo', 'Genetically modified organism in contained use, act 78/2004 Sb.')], max_length=20)),
                ('number', models.PositiveIntegerField()),
                ('holder_name', models.CharField(blank=True, db_default='', max_length=200)),
                ('holder_seat', models.CharField(blank=True, db_default='', max_length=300)),
                ('holder_ico', models.CharField(blank=True, db_default='', max_length=8)),
                ('records_from', models.DateField(blank=True, null=True)),
                ('statutory_name', models.CharField(blank=True, db_default='', max_length=301)),
                ('statutory_address', models.CharField(blank=True, db_default='', max_length=300)),
                ('recorded_by_name', models.CharField(blank=True, db_default='', max_length=301)),
                ('closed_on', models.DateField(blank=True, null=True)),
                ('close_reason', models.TextField(blank=True, db_default='')),
                ('last_record_on', models.DateField(blank=True, null=True)),
                ('closed_by_name', models.CharField(blank=True, db_default='', max_length=301)),
                ('keep_until', models.DateField(blank=True, null=True)),
                ('handed_over_on', models.DateField(blank=True, null=True)),
                ('handover_reference', models.CharField(blank=True, db_default='', max_length=100)),
                ('handed_over_by_name', models.CharField(blank=True, db_default='', max_length=301)),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.CreateModel(
            name='RegisterBookKeeper',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('public_id', models.UUIDField(default=uuid.uuid4, editable=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('name', models.CharField(max_length=301)),
                ('address', models.CharField(max_length=300)),
                ('signed_at', models.DateTimeField()),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.AddField(
            model_name='registerbook',
            name='closed_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='registerbook',
            name='handed_over_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='registerbook',
            name='lab',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='labs.lab'),
        ),
        migrations.AddField(
            model_name='registerbook',
            name='recorded_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='registerbook',
            name='workplace',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='labs.workplace'),
        ),
        migrations.AddField(
            model_name='registersheet',
            name='register_book',
            field=models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='sheets', to='lineage.registerbook'),
        ),
        migrations.AddField(
            model_name='registerbookkeeper',
            name='lab',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='labs.lab'),
        ),
        migrations.AddField(
            model_name='registerbookkeeper',
            name='register_book',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='keepers', to='lineage.registerbook'),
        ),
        migrations.AddField(
            model_name='registerbookkeeper',
            name='user',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddConstraint(
            model_name='registerbook',
            constraint=models.UniqueConstraint(fields=('public_id',), name='lineage_registerbook_public_id_uniq'),
        ),
        migrations.AddConstraint(
            model_name='registerbook',
            constraint=models.UniqueConstraint(condition=models.Q(('closed_on__isnull', True)), fields=('lab', 'workplace', 'book'), name='lineage_registerbook_one_open'),
        ),
        migrations.AddConstraint(
            model_name='registerbook',
            constraint=models.UniqueConstraint(fields=('lab', 'workplace', 'book', 'number'), name='lineage_registerbook_number_uniq'),
        ),
        migrations.AddConstraint(
            model_name='registerbook',
            constraint=models.CheckConstraint(condition=models.Q(('book__in', ('cz_vrat', 'cz_rat'))), name='lineage_registerbook_book_valid'),
        ),
        migrations.AddConstraint(
            model_name='registerbook',
            constraint=models.CheckConstraint(condition=models.Q(('number__gte', 1)), name='lineage_registerbook_number_positive'),
        ),
        migrations.AddConstraint(
            model_name='registerbook',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('closed_by__isnull', True), ('closed_on__isnull', True), ('keep_until__isnull', True)), models.Q(('closed_by__isnull', False), ('closed_on__isnull', False), ('keep_until__isnull', False)), _connector='OR'), name='lineage_registerbook_close_complete'),
        ),
        migrations.AddConstraint(
            model_name='registerbook',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('handed_over_by__isnull', True), ('handed_over_on__isnull', True)), models.Q(('closed_on__isnull', False), ('handed_over_by__isnull', False), ('handed_over_on__isnull', False)), _connector='OR'), name='lineage_registerbook_handover_after_close'),
        ),
        migrations.AddConstraint(
            model_name='registerbookkeeper',
            constraint=models.UniqueConstraint(fields=('public_id',), name='lineage_registerbookkeeper_public_id_uniq'),
        ),
        migrations.AddConstraint(
            model_name='registerbookkeeper',
            constraint=models.UniqueConstraint(fields=('register_book', 'user'), name='lineage_registerbookkeeper_once'),
        ),
        migrations.AddConstraint(
            model_name='registerbookkeeper',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('name', ''), _negated=True), models.Q(('address', ''), _negated=True)), name='lineage_registerbookkeeper_named'),
        ),
            migrations.CreateModel(
            name='StatutoryRepresentative',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('public_id', models.UUIDField(default=uuid.uuid4, editable=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('reason', models.TextField()),
                ('ended_at', models.DateTimeField(blank=True, null=True)),
                ('end_reason', models.TextField(blank=True)),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.AddField(
            model_name='registerbook',
            name='statutory_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='registerbook',
            name='statutory_signed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='registerbook',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('statutory_by__isnull', True), ('statutory_signed_at__isnull', True)), models.Q(('statutory_by__isnull', False), ('statutory_signed_at__isnull', False), models.Q(('statutory_name', ''), _negated=True), models.Q(('statutory_address', ''), _negated=True)), _connector='OR'), name='lineage_registerbook_statutory_complete'),
        ),
        migrations.AddField(
            model_name='statutoryrepresentative',
            name='designated_by',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='statutoryrepresentative',
            name='ended_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='statutoryrepresentative',
            name='lab',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='labs.lab'),
        ),
        migrations.AddField(
            model_name='statutoryrepresentative',
            name='user',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddConstraint(
            model_name='statutoryrepresentative',
            constraint=models.UniqueConstraint(fields=('public_id',), name='lineage_statutoryrepresentative_public_id_uniq'),
        ),
        migrations.AddConstraint(
            model_name='statutoryrepresentative',
            constraint=models.UniqueConstraint(condition=models.Q(('ended_at__isnull', True)), fields=('lab', 'user'), name='lineage_statutoryrepresentative_open'),
        ),
        migrations.AddConstraint(
            model_name='statutoryrepresentative',
            constraint=models.CheckConstraint(condition=models.Q(('reason__regex', '\\S')), name='lineage_statutoryrepresentative_reason'),
        ),
    ]
