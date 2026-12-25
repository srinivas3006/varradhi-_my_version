from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ugc', '0005_ugcuserprofile_verified_mobile'),
    ]

    operations = [
        migrations.AlterField(
            model_name='userotp',
            name='otp_code',
            field=models.CharField(max_length=128),
        ),
        migrations.AddIndex(
            model_name='userotp',
            index=models.Index(fields=['created_at'], name='ugc_user_ot_created_1d2f7a_idx'),
        ),
    ]
