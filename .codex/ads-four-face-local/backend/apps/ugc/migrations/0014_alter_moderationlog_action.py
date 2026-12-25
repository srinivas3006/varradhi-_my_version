from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('ugc', '0013_guest_submission_reports'),
    ]

    operations = [
        migrations.AlterField(
            model_name='moderationlog',
            name='action',
            field=models.CharField(
                choices=[
                    ('SUBMIT_FOR_REVIEW', 'Submit for Review'),
                    ('APPROVE', 'Approve'),
                    ('REJECT', 'Reject'),
                    ('FLAG', 'Flag'),
                    ('BLOCK_UPLOADER', 'Block Uploader'),
                    ('UNBLOCK_UPLOADER', 'Unblock Uploader'),
                    ('INCREASE_TRUST', 'Increase Trust'),
                    ('DECREASE_TRUST', 'Decrease Trust'),
                    ('REMOVE_MEDIA', 'Remove Media'),
                ],
                max_length=30,
            ),
        ),
    ]
