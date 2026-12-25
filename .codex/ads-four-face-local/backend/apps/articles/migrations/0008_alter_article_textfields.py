# Generated manual migration to change Article fields to TextField to avoid DataError on long values
from django.db import migrations, models


CREATE_TRIGGER_SQL = """
-- Function: rebuild search vector on article insert/update
CREATE OR REPLACE FUNCTION articles_search_vector_update()
RETURNS TRIGGER AS $$
BEGIN
    NEW.search_vector :=
        setweight(to_tsvector('english', coalesce(NEW.title, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(NEW.summary, '')), 'B') ||
        setweight(to_tsvector('english', coalesce(NEW.content, '')), 'C') ||
        setweight(to_tsvector('english',
            coalesce(array_to_string(
                ARRAY(SELECT jsonb_array_elements_text(NEW.seo_tags::jsonb)),
                ' '
            ), '')
        ), 'D');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Trigger: fires on every INSERT or content UPDATE
CREATE TRIGGER articles_search_vector_trigger
BEFORE INSERT OR UPDATE OF title, summary, content, seo_tags
ON articles
FOR EACH ROW EXECUTE FUNCTION articles_search_vector_update();
"""

DROP_TRIGGER_SQL = """
DROP TRIGGER IF EXISTS articles_search_vector_trigger ON articles;
DROP FUNCTION IF EXISTS articles_search_vector_update();
"""


def _drop_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(DROP_TRIGGER_SQL)


def _create_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(CREATE_TRIGGER_SQL)


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0007_readinghistory_recommendationstats_and_more'),
    ]

    operations = [
        # Drop trigger/function that depends on these columns, alter fields, then recreate
        migrations.RunPython(_drop_trigger, _create_trigger),
        migrations.AlterField(
            model_name='article',
            name='title',
            field=models.TextField(db_index=True),
        ),
        migrations.AlterField(
            model_name='article',
            name='summary',
            field=models.TextField(blank=True),
        ),
        migrations.AlterField(
            model_name='article',
            name='thumbnail_url',
            field=models.TextField(blank=True),
        ),
        migrations.AlterField(
            model_name='article',
            name='source_url',
            field=models.TextField(blank=True),
        ),
        migrations.RunPython(_create_trigger, _drop_trigger),
    ]
