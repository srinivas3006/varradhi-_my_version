"""
PostgreSQL trigger to auto-maintain search_vector.

Why a trigger instead of Django signals:
- Triggers run inside the DB transaction — search_vector is ALWAYS
  consistent with content changes, even bulk updates that bypass signals.
- Faster than Python-level signal handlers (no round-trip to app server).
- Survives direct DB updates (admin SQL, data migrations).

The tsvector combines:
- title: weight A (highest relevance)
- summary: weight B
- content: weight C
- seo_tags: weight D (lowest)
"""
from django.db import migrations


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


def _create_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(CREATE_TRIGGER_SQL)


def _drop_trigger(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(DROP_TRIGGER_SQL)


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(_create_trigger, _drop_trigger),
    ]