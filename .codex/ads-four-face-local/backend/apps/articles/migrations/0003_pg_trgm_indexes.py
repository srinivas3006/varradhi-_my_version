from django.db import migrations


def _create_trgm_indexes(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")
    schema_editor.execute(
        "CREATE INDEX IF NOT EXISTS article_title_trgm_idx ON articles USING GIN (title gin_trgm_ops);"
    )
    schema_editor.execute(
        "CREATE INDEX IF NOT EXISTS article_summary_trgm_idx ON articles USING GIN (summary gin_trgm_ops);"
    )


def _drop_trgm_indexes(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute('DROP INDEX IF EXISTS article_title_trgm_idx;')
    schema_editor.execute('DROP INDEX IF EXISTS article_summary_trgm_idx;')


class Migration(migrations.Migration):
    dependencies = [
        ('articles', '0002_search_vector_trigger'),
    ]

    operations = [
        migrations.RunPython(_create_trgm_indexes, _drop_trgm_indexes),
    ]
