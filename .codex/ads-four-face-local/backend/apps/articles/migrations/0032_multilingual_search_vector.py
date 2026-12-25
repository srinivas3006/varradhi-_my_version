from django.db import migrations


CREATE_MULTILINGUAL_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION articles_search_vector_update()
RETURNS TRIGGER AS $$
BEGIN
    NEW.search_vector :=
        setweight(to_tsvector('simple', coalesce(NEW.title, '')), 'A') ||
        setweight(to_tsvector('simple', coalesce(NEW.summary, '')), 'B') ||
        setweight(to_tsvector('simple', coalesce(NEW.content, '')), 'C') ||
        setweight(to_tsvector('simple',
            coalesce(array_to_string(
                ARRAY(SELECT jsonb_array_elements_text(NEW.seo_tags::jsonb)),
                ' '
            ), '')
        ), 'D');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


CREATE_ENGLISH_TRIGGER_SQL = CREATE_MULTILINGUAL_TRIGGER_SQL.replace("'simple'", "'english'")


def _install_multilingual(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(CREATE_MULTILINGUAL_TRIGGER_SQL)
    schema_editor.execute(
        'UPDATE articles SET search_vector = '
        "setweight(to_tsvector('simple', coalesce(title, '')), 'A') || "
        "setweight(to_tsvector('simple', coalesce(summary, '')), 'B') || "
        "setweight(to_tsvector('simple', coalesce(content, '')), 'C') || "
        "setweight(to_tsvector('simple', coalesce(array_to_string("
        "ARRAY(SELECT jsonb_array_elements_text(seo_tags::jsonb)), ' '), '')), 'D')"
    )


def _restore_english(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(CREATE_ENGLISH_TRIGGER_SQL)
    schema_editor.execute(
        'UPDATE articles SET search_vector = '
        "setweight(to_tsvector('english', coalesce(title, '')), 'A') || "
        "setweight(to_tsvector('english', coalesce(summary, '')), 'B') || "
        "setweight(to_tsvector('english', coalesce(content, '')), 'C') || "
        "setweight(to_tsvector('english', coalesce(array_to_string("
        "ARRAY(SELECT jsonb_array_elements_text(seo_tags::jsonb)), ' '), '')), 'D')"
    )


class Migration(migrations.Migration):
    dependencies = [
        ('articles', '0031_guest_article_reports'),
    ]

    operations = [
        migrations.RunPython(
            _install_multilingual,
            _restore_english,
        ),
    ]
