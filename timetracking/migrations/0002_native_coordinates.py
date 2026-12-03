from django.db import migrations
from core.legacy_spatial import convert


def forwards(apps, schema_editor):
    convert(schema_editor, "timetracking_timeentry", ['clock_in_location', 'clock_out_location'])
    convert(schema_editor, "timetracking_mileagelog", ['start_location', 'end_location', 'route'])


class Migration(migrations.Migration):
    dependencies = [("timetracking", "0001_initial")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
