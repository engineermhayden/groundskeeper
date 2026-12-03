"""Native file access, coordinates, scheduler and public product surface."""
from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import Resolver404, resolve
from django.utils import timezone
from PIL import Image
import pytest

from billing.models import Plan, Subscription
from core.models import ScheduledCheck
from core.scheduler import run_due
from monitoring.views import _mrr_cents
from properties.models import Property
from workorders.models import RecurringMaintenanceSchedule, WorkOrder


def test_private_upload_versions_and_thumbnail(api, make_org, make_user, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    owner = make_user(make_org())
    other = make_user(make_org())
    api.force_authenticate(owner)
    buf = BytesIO()
    Image.new("RGB", (7, 4)).save(buf, format="PNG")
    data = buf.getvalue()

    def upload(**metadata):
        response = api.post("/api/media/uploads/direct/", {
            "filename": "same.png", "content_type": "image/png",
            "file": SimpleUploadedFile("same.png", data, "image/png"), **metadata,
        })
        assert response.status_code == 201, response.data
        return response.data

    first = upload()
    second = upload(replaces=first["id"])
    assert first["url"] != second["url"]
    assert (second["width"], second["height"], second["version"]) == (7, 4, 2)
    assert api.get(f"/api/media/assets/{first['id']}/download/").data["url"] == first["url"]
    for url in [first["url"], second["url"]]:
        assert b"".join(api.get(url).streaming_content) == data
    thumbnail = api.get(second["thumbnail_url"])
    assert Image.open(BytesIO(b"".join(thumbnail.streaming_content))).size == (7, 4)
    from medialib.models import MediaAsset
    raw_path = MediaAsset.objects.get(pk=second["id"]).file.url
    for user in [other, None]:
        api.force_authenticate(user)
        for url in [first["url"], second["thumbnail_url"], raw_path]:
            assert api.get(url).status_code in (403, 404)


def test_coordinate_roundtrip_and_mileage(api, make_org, make_user):
    user = make_user(make_org())
    api.force_authenticate(user)
    result = api.post("/api/properties/", {"name": "Depot", "property_number": "WEST",
                      "longitude": -104.75, "latitude": 39.5}, format="json")
    assert result.status_code == 201, result.data
    prop = Property.objects.get(pk=result.data["id"])
    assert prop.location == [-104.75, 39.5]
    route = [[-104.75, 39.5], [-105.0, 40.0]]
    point = {"latitude": 39.5, "longitude": -104.75}
    result = api.post("/api/mileage-logs/", {"property": prop.pk, "trip_date": "2026-05-01",
                      "start_location": point, "route": route, "distance_miles": "2.50"}, format="json")
    assert result.status_code == 201, result.data
    item = api.get(f"/api/mileage-logs/{result.data['id']}/").data
    assert item["start_location"] == point and item["route"] == route
    assert item["amount_cents"] == 175
    assert api.patch(f"/api/properties/{prop.pk}/", {"latitude": None, "longitude": None},
                     format="json").data["latitude"] is None


def test_recurring_generation_and_restart(make_org):
    org = make_org()
    prop = Property.objects.create(organization=org, name="Office", property_number="OFF")
    due = timezone.now() + timedelta(days=1)
    schedule = RecurringMaintenanceSchedule.objects.create(organization=org, property=prop,
               name="Inspect drains", frequency="weekly", next_run_at=due, lead_time_days=2)
    ScheduledCheck.objects.filter(task="workorders.generate_due_work_orders").update(next_run=timezone.now())
    run_due()
    run_due()
    schedule.refresh_from_db()
    assert schedule.generated_count == 1
    assert schedule.next_run_at == due + timedelta(weeks=1)
    assert WorkOrder.objects.get(recurring_schedule=schedule).scheduled_for == due


def test_retired_routes_and_billing(api, make_org, make_user, settings):
    paths = ["/app/ai/", "/app/ai-settings/", "/api/ai-keys/", "/api/ai-history/",
             "/api/monitoring/ai-usage/", "/api/monitoring/usage-alerts/", "/api/billing/byok-discount/"]
    paths.extend("/api/ai/" + path + "/" for path in ["assist", "extract", "quota", "moveout-summary", "prompts"])
    for url in paths:
        with pytest.raises(Resolver404):
            resolve(url)
    org = make_org()
    api.force_login(make_user(org, is_staff=True))
    plan = Plan.objects.get(slug="pro")
    Subscription.objects.create(organization=org, status="active", billing_interval="year", plan=plan)
    assert _mrr_cents(Subscription.objects.filter(organization=org)) == round(49000 / 12)
    assert "byok_discount_active" not in api.get("/api/billing/subscription/").data
    fields = api.options("/api/billing/plans/").data["actions"]["POST"]
    assert "ai_daily_quota" not in fields
    assert api.post("/api/billing/checkout-session/", {"plan": "pro"}, format="json").status_code == 503
    assert not hasattr(settings, "STRIPE_BYOK_COUPON_ID")

def test_ordinary_stripe_plan_and_checkout_payload(api, make_org, make_user, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from billing import stripe_service

    org = make_org()
    user = make_user(org)
    plan = Plan.objects.get(slug="premium")
    plan.stripe_annual_price_id = "annual_fixture"
    plan.save()
    org.stripe_customer_id = "customer_fixture"
    org.save()
    create = Mock(return_value={"id": "session_fixture"})
    client = SimpleNamespace(checkout=SimpleNamespace(Session=SimpleNamespace(create=create)))
    monkeypatch.setattr(stripe_service, "_client", lambda: client)
    stripe_service.create_checkout_session(organization=org, plan=plan, user_email=user.email, interval="year")
    assert create.call_args.kwargs["line_items"] == [{"price": "annual_fixture", "quantity": 1}]
    assert "discounts" not in create.call_args.kwargs
    payload = {"id": "subscription_fixture", "status": "active", "customer": org.stripe_customer_id,
               "items": {"data": [{"price": {"id": "annual_fixture", "recurring": {"interval": "year"}}}]}}
    sub = stripe_service.sync_subscription_from_stripe(payload)
    org.refresh_from_db()
    assert sub.plan == plan and sub.billing_interval == "year" and org.plan_tier == "premium"


def test_media_root_containment(settings, tmp_path):
    from django.http import Http404
    from core.private_files import private_file
    settings.MEDIA_ROOT = tmp_path / "private"
    settings.MEDIA_ROOT.mkdir()
    (tmp_path / "outside").write_bytes(b"local test")
    with pytest.raises(Http404):
        private_file("../outside")


def test_account_email_stays_local(api, settings, tmp_path, db):
    from email import message_from_bytes, policy
    import re
    settings.EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
    settings.EMAIL_FILE_PATH = tmp_path
    login = {"email": "activation@example.test", "password": "Local-demo-pass123!"}
    assert api.post("/api/auth/signup/", {**login, "organization_name": "Demo"}).status_code == 201
    msg = message_from_bytes(next(tmp_path.glob("*")).read_bytes(), policy=policy.default)
    path = re.search(r"http://127\.0\.0\.1:8080(/auth/activate/\S+)", msg.get_content())[1]
    assert b"email is confirmed" in api.get(path).content
    assert api.post("/api/auth/login/", login).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_scheduler_notifies_connected_browser_session(make_org, make_user):
    import json
    from asgiref.sync import async_to_sync
    from asgiref.testing import ApplicationCommunicator
    from channels.db import database_sync_to_async
    from groundskeeper.asgi import application

    def session_scope(user):
        from django.test import Client
        client = Client()
        client.force_login(user)
        cookie = client.cookies["sessionid"].value
        return {
            "type": "websocket", "path": "/ws/notifications/", "query_string": b"",
            "headers": [(b"origin", b"http://127.0.0.1:8080"), (b"host", b"127.0.0.1:8080"),
                        (b"cookie", f"sessionid={cookie}".encode())],
        }

    org = make_org()
    local_scope = session_scope(make_user(org, is_staff=True))
    foreign_scope = session_scope(make_user(make_org(), is_staff=True))
    Subscription.objects.create(organization=org, status="canceled")
    ScheduledCheck.objects.update(enabled=False)
    ScheduledCheck.objects.create(name="subscription fixture", task="monitoring.sync_subscriptions",
                                  next_run=timezone.now(), interval=timedelta(minutes=5))

    async def verify():
        local = ApplicationCommunicator(application, local_scope)
        foreign = ApplicationCommunicator(application, foreign_scope)
        for ws in (local, foreign):
            await ws.send_input({"type": "websocket.connect"})
            assert (await ws.receive_output())["type"] == "websocket.accept"
            assert json.loads((await ws.receive_output())["text"])["type"] == "connected"
        await database_sync_to_async(run_due, thread_sensitive=False)()
        event = json.loads((await local.receive_output())["text"])
        assert event["type"] == "notification" and "downgraded" in event["payload"]["title"]
        assert await foreign.receive_nothing()
        for ws in (local, foreign):
            await ws.send_input({"type": "websocket.disconnect", "code": 1000})
            await ws.wait()

    async_to_sync(verify)()


def test_interrupted_file_finalization(api, make_org, make_user, settings, tmp_path, monkeypatch):
    from medialib import views
    from medialib.models import MediaAsset

    def interrupted(asset, data):
        raise OSError("simulated interruption")

    settings.MEDIA_ROOT = tmp_path
    api.force_login(make_user(make_org()))
    monkeypatch.setattr(views, "_apply_tags", interrupted)
    with pytest.raises(OSError, match="simulated interruption"):
        api.post("/api/media/uploads/direct/", {
            "filename": "receipt.pdf", "file": SimpleUploadedFile("receipt.pdf", b"document"),
        })
    assert not MediaAsset.all_objects.exists()
    assert not any(path.is_file() for path in tmp_path.rglob("*"))
