import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ugc', '0006_harden_userotp_storage'),
    ]

    operations = [
        migrations.CreateModel(
            name='OTPDelivery',
            fields=[
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('mobile', models.CharField(db_index=True, max_length=20)),
                ('provider', models.CharField(db_index=True, max_length=50)),
                ('provider_message_id', models.CharField(blank=True, max_length=255)),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('PROCESSING', 'Processing'), ('SENT', 'Sent'), ('DELIVERED', 'Delivered'), ('FAILED', 'Failed'), ('EXPIRED', 'Expired')], db_index=True, default='PENDING', max_length=20)),
                ('attempt_count', models.PositiveSmallIntegerField(default=0)),
                ('failure_reason', models.TextField(blank=True)),
                ('sent_at', models.DateTimeField(blank=True, null=True)),
                ('otp', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='deliveries', to='ugc.userotp')),
            ],
            options={
                'db_table': 'ugc_otp_deliveries',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='userotp',
            index=models.Index(fields=['mobile', 'purpose', 'created_at'], name='ugc_user_ot_mobile_99ebc8_idx'),
        ),
        migrations.AddIndex(
            model_name='otpdelivery',
            index=models.Index(fields=['otp', 'provider'], name='ugc_otp_del_otp_id_5b1546_idx'),
        ),
        migrations.AddIndex(
            model_name='otpdelivery',
            index=models.Index(fields=['mobile', 'provider', 'created_at'], name='ugc_otp_del_mobile_467ff3_idx'),
        ),
        migrations.AddIndex(
            model_name='otpdelivery',
            index=models.Index(fields=['provider', 'status'], name='ugc_otp_del_provide_a24889_idx'),
        ),
        migrations.AddIndex(
            model_name='otpdelivery',
            index=models.Index(fields=['status', 'created_at'], name='ugc_otp_del_status_e20a9d_idx'),
        ),
        migrations.AddConstraint(
            model_name='otpdelivery',
            constraint=models.UniqueConstraint(fields=('otp', 'provider'), name='uniq_otp_delivery_provider'),
        ),
    ]
