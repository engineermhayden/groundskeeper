from django.db import migrations
from core.legacy_spatial import convert


def forwards(apps, schema_editor):
    convert(schema_editor, "properties_property", ['location'])


class Migration(migrations.Migration):
    dependencies = [("properties", "0002_propertyassignment")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
