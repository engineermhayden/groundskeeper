"""Run with python -m tests.verify_upgrade on an EMPTY disposable database."""
import django
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone


def main():
    from groundskeeper.config import configure
    configure()
    django.setup()
    if connection.introspection.table_names():
        raise SystemExit("Upgrade verification requires a new, empty database.")
    old = [
        ("accounting", "0001_initial"), ("accounts", "0004_alter_organization_logo"),
        ("ai", "0002_airesponse"), ("billing", "0002_stripewebhookevent_paymentwaitlistentry_subscription"),
        ("messaging", "0001_initial"), ("monitoring", "0001_initial"),
        ("reference", "0003_workorder_create_permission"), ("timetracking", "0001_initial"),
        ("admin", "0003_logentry_add_action_flag_choices"),
    ]
    executor = MigrationExecutor(connection)
    executor.migrate(old)
    apps = executor.loader.project_state(old).apps
    org = apps.get_model("accounts", "Organization").objects.create(name="Fixture", slug="fixture")
    prop = apps.get_model("properties", "Property").objects.create(
        organization=org, name="Depot", property_number="WEST")
    apps.get_model("ai", "AIKey").objects.create(organization=org, encrypted_key="synthetic-unreadable")
    status = apps.get_model("reference", "InvoiceStatus").objects.create(name="Paid", slug="paid")
    invoice = apps.get_model("accounting", "Invoice").objects.create(
        organization=org, property=prop, number="HIST-9", status=status, issue_date=timezone.localdate(), amount_paid_cents=1799)
    plan = apps.get_model("billing", "Plan").objects.create(
        name="Custom", slug="custom", features={"ai": True, "byok_required": True, "properties": 12})
    apps.get_model("reference", "Permission").objects.create(slug="use-ai", name="Retired")
    # Reproduce the used Beat columns independently of its retired Python package.
    with connection.cursor() as cur:
        cur.execute("CREATE TABLE django_celery_beat_intervalschedule (id integer PRIMARY KEY, every integer, period varchar(16))")
        cur.execute("""CREATE TABLE django_celery_beat_periodictask
            (name varchar(200), task varchar(200), enabled boolean, last_run_at timestamp with time zone,
             start_time timestamp with time zone, expires timestamp with time zone, one_off boolean,
             total_run_count integer, interval_id integer, args text, kwargs text)""")
        cur.execute("INSERT INTO django_celery_beat_intervalschedule VALUES (1, 7, 'minutes')")
        for name, task in [("old", "monitoring.monitor_ai_usage"), ("monitoring-ai-usage", "old.alias"),
                           ("health", "monitoring.run_system_health_check"), ("other", "unrelated.task")]:
            cur.execute("INSERT INTO django_celery_beat_periodictask VALUES (%s,%s,%s,%s,NULL,NULL,%s,0,1,'[]','{}')",
                        [name, task, True, None, False])
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())
    from accounting.models import Invoice
    from billing.models import Plan
    from core.models import ScheduledCheck
    from reference.models import Permission
    assert Invoice.objects.get(pk=invoice.pk).amount_paid_cents == 1799
    assert Plan.objects.get(pk=plan.pk).features == {"properties": 12}
    assert not Permission.objects.filter(slug="use-ai").exists()
    assert ScheduledCheck.objects.get(name="health").interval.total_seconds() == 420
    assert {"ai_aikey", "ai_airesponse", "monitoring_usagealert"}.isdisjoint(connection.introspection.table_names())
    with connection.cursor() as cur:
        cur.execute("SELECT name FROM django_celery_beat_periodictask ORDER BY name")
        assert cur.fetchall() == [("health",), ("other",)]
    print("Upgrade passed: credential tables and retired schedules removed, invoice, custom plan and interval preserved.")


if __name__ == "__main__":
    main()
