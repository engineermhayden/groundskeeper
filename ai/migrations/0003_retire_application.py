from django.db import migrations


def retire_entries(apps, schema_editor):
    db = schema_editor.connection
    if "django_celery_beat_periodictask" in db.introspection.table_names():
        with db.cursor() as cur:
            cur.execute(
                "DELETE FROM django_celery_beat_periodictask WHERE task = %s OR name = %s",
                ["monitoring.monitor_ai_usage", "monitoring-ai-usage"],
            )
    apps.get_model("reference", "Permission").objects.filter(slug="use-ai").delete()
    plan = apps.get_model("billing", "Plan")
    for row in plan.objects.only("pk", "features").iterator():
        if isinstance(row.features, dict) and {"ai", "byok_required"} & row.features.keys():
            row.features.pop("ai", None)
            row.features.pop("byok_required", None)
            row.save(update_fields=["features"])
    apps.get_model("messaging", "Notification").objects.filter(category="quota_warning").delete()
    # Remove stale Django model permissions as well, without reading credentials.
    apps.get_model("contenttypes", "ContentType").objects.filter(
        app_label="ai", model__in=["aikey", "airesponse"]
    ).delete()
    apps.get_model("contenttypes", "ContentType").objects.filter(
        app_label="monitoring", model="usagealert"
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("ai", "0002_airesponse"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("reference", "0003_workorder_create_permission"),
        ("billing", "0003_remove_plan_ai_daily_quota_and_more"),
        ("messaging", "0002_alter_notification_category"),
        ("monitoring", "0002_delete_usagealert"),
        ("admin", "0003_logentry_add_action_flag_choices"),
    ]
    operations = [
        migrations.RunPython(retire_entries),
        migrations.DeleteModel(name="AIResponse"),
        migrations.DeleteModel(name="AIKey"),
    ]
