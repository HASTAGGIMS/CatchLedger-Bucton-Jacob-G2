from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from deliveries.models import AuditLog, Boat, Delivery, Fisher, PriceRate, Species


class DeliveryTestCase(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user(
            username="mgr", email="mgr@test.com", password="pass12345", role=User.Role.MANAGER
        )
        self.recorder = User.objects.create_user(
            username="rec", email="rec@test.com", password="pass12345", role=User.Role.RECORDER
        )
        self.other_recorder = User.objects.create_user(
            username="rec2", email="rec2@test.com", password="pass12345", role=User.Role.RECORDER
        )
        self.cashier = User.objects.create_user(
            username="csh", email="csh@test.com", password="pass12345", role=User.Role.CASHIER
        )
        self.fisher = Fisher.objects.create(member_no="MBR-100", last_name="Reyes", first_name="Ana")
        self.boat = Boat.objects.create(
            owner=self.fisher, registration_no="BT-100", boat_name="Test Boat", boat_type=Boat.BoatType.MOTORIZED
        )
        self.species = Species.objects.create(common_name="Test Tuna")
        # Rate effective well in the past, relative to "today" whenever the
        # suite actually runs -- never a hardcoded calendar date.
        self.rate_effective = date.today() - timedelta(days=30)
        self.rate = PriceRate.objects.create(
            species=self.species,
            grade="A",
            price_per_kg=100,
            effective_date=self.rate_effective,
            set_by=self.manager,
        )
        # A landing date that is always after the rate's effective date and
        # always in the past relative to "today".
        self.landed_at = timezone.now() - timedelta(days=5)

    def base_post_data(self, **overrides):
        data = {
            "fisher": self.fisher.id,
            "boat": self.boat.id,
            "landed_at": self.landed_at.strftime("%Y-%m-%dT%H:%M"),
            "remarks": "",
            "items-TOTAL_FORMS": "1",
            "items-INITIAL_FORMS": "0",
            "items-MIN_NUM_FORMS": "1",
            "items-MAX_NUM_FORMS": "1000",
            "items-0-species": self.species.id,
            "items-0-grade": "A",
            "items-0-weight_kg": "10",
        }
        data.update(overrides)
        return data

    def create_delivery(self, as_user="rec"):
        self.client.login(username=as_user, password="pass12345")
        self.client.post(reverse("deliveries:delivery_create"), self.base_post_data())
        return Delivery.objects.latest("id")

    # ---------------------------------------------------------------- valid input

    def test_recorder_can_create_delivery(self):
        """Valid input: a Recorder can record a delivery end to end."""
        self.client.login(username="rec", password="pass12345")
        response = self.client.post(reverse("deliveries:delivery_create"), self.base_post_data())
        self.assertEqual(response.status_code, 302)
        delivery = Delivery.objects.get()
        self.assertEqual(delivery.items.count(), 1)
        self.assertEqual(delivery.total_amount, 1000)  # 10kg * 100/kg
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.CREATE, record_id=delivery.pk).exists())

    def test_manager_can_void_delivery(self):
        """Valid input: Manager voids a delivery with a reason; it is kept, not deleted."""
        delivery = self.create_delivery()
        self.client.login(username="mgr", password="pass12345")
        response = self.client.post(
            reverse("deliveries:delivery_void", args=[delivery.pk]), {"reason": "Wrong fisher recorded"}
        )
        self.assertEqual(response.status_code, 302)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, Delivery.Status.VOIDED)
        self.assertTrue(Delivery.objects.filter(pk=delivery.pk).exists())  # never hard-deleted
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.VOID, record_id=delivery.pk).exists())

    def test_manager_can_edit_any_time(self):
        delivery = self.create_delivery()
        Delivery.objects.filter(pk=delivery.pk).update(created_at=timezone.now() - timedelta(days=30))
        self.client.login(username="mgr", password="pass12345")
        response = self.client.get(reverse("deliveries:delivery_edit", args=[delivery.pk]))
        self.assertEqual(response.status_code, 200)

    def test_all_roles_can_view_delivery_list(self):
        for username in ("rec", "csh", "mgr"):
            self.client.login(username=username, password="pass12345")
            response = self.client.get(reverse("deliveries:delivery_list"))
            self.assertEqual(response.status_code, 200)

    def test_full_name_search_matches(self):
        """ISS-04 regression: searching the fisher's full name must return a match."""
        self.create_delivery()
        self.client.login(username="rec", password="pass12345")
        response = self.client.get(reverse("deliveries:delivery_list"), {"fisher": "Ana Reyes"})
        self.assertContains(response, "DLV-")
        self.assertEqual(len(response.context["deliveries"]), 1)

    # ---------------------------------------------------------------- invalid input

    def test_cashier_cannot_create_delivery(self):
        """Role access: a Cashier may view deliveries but not create one."""
        self.client.login(username="csh", password="pass12345")
        response = self.client.get(reverse("deliveries:delivery_create"))
        self.assertEqual(response.status_code, 403)

    def test_future_landing_date_rejected(self):
        self.client.login(username="rec", password="pass12345")
        future = (timezone.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        response = self.client.post(reverse("deliveries:delivery_create"), self.base_post_data(landed_at=future))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_weight_over_limit_rejected(self):
        self.client.login(username="rec", password="pass12345")
        response = self.client.post(
            reverse("deliveries:delivery_create"), self.base_post_data(**{"items-0-weight_kg": "6000"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_zero_weight_rejected(self):
        self.client.login(username="rec", password="pass12345")
        response = self.client.post(
            reverse("deliveries:delivery_create"), self.base_post_data(**{"items-0-weight_kg": "0"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_missing_price_rate_rejected(self):
        no_rate_species = Species.objects.create(common_name="No Rate Fish")
        self.client.login(username="rec", password="pass12345")
        response = self.client.post(
            reverse("deliveries:delivery_create"), self.base_post_data(**{"items-0-species": no_rate_species.id})
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_duplicate_species_grade_rejected(self):
        """BR-20: two items with the same species and grade in one delivery are rejected."""
        self.client.login(username="rec", password="pass12345")
        data = self.base_post_data(
            **{
                "items-TOTAL_FORMS": "2",
                "items-1-species": self.species.id,
                "items-1-grade": "A",
                "items-1-weight_kg": "3",
            }
        )
        response = self.client.post(reverse("deliveries:delivery_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_delivery_requires_at_least_one_item(self):
        self.client.login(username="rec", password="pass12345")
        data = self.base_post_data(**{"items-0-species": "", "items-0-grade": "", "items-0-weight_kg": ""})
        response = self.client.post(reverse("deliveries:delivery_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Delivery.objects.count(), 0)

    def test_invalid_delivery_id_returns_404_not_a_crash(self):
        """An invalid/nonexistent ID must 404 cleanly, never raise an unhandled exception."""
        self.client.login(username="rec", password="pass12345")
        response = self.client.get(reverse("deliveries:delivery_detail", args=[999999]))
        self.assertEqual(response.status_code, 404)

    # ---------------------------------------------------------------- login required

    def test_login_required_redirects_anonymous_user(self):
        """Every core-feature view requires login."""
        for url in [
            reverse("deliveries:delivery_list"),
            reverse("deliveries:delivery_create"),
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response.url)

    def test_login_required_for_delivery_detail_and_edit(self):
        delivery = self.create_delivery()
        self.client.logout()
        for url in [
            reverse("deliveries:delivery_detail", args=[delivery.pk]),
            reverse("deliveries:delivery_edit", args=[delivery.pk]),
            reverse("deliveries:delivery_void", args=[delivery.pk]),
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response.url)

    # ---------------------------------------------------------------- blocked access by ID/role

    def test_recorder_cannot_edit_after_same_day(self):
        """A Recorder cannot bypass the same-day rule by typing another delivery's ID in the URL."""
        delivery = self.create_delivery()
        Delivery.objects.filter(pk=delivery.pk).update(created_at=timezone.now() - timedelta(days=2))
        delivery.refresh_from_db()
        response = self.client.get(reverse("deliveries:delivery_edit", args=[delivery.pk]))
        self.assertEqual(response.status_code, 403)

    def test_cashier_cannot_void_delivery_via_direct_url(self):
        """A Cashier must not be able to void a delivery by posting straight to the URL,
        even though the button is hidden from them in the template."""
        delivery = self.create_delivery()
        self.client.login(username="csh", password="pass12345")
        response = self.client.post(
            reverse("deliveries:delivery_void", args=[delivery.pk]), {"reason": "Trying to void as cashier"}
        )
        self.assertEqual(response.status_code, 403)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, Delivery.Status.ACTIVE)

    def test_cashier_cannot_edit_delivery_via_direct_url(self):
        delivery = self.create_delivery()
        self.client.login(username="csh", password="pass12345")
        response = self.client.get(reverse("deliveries:delivery_edit", args=[delivery.pk]))
        self.assertEqual(response.status_code, 403)

    def test_same_day_edit_uses_local_timezone_not_utc(self):
        """ISS-05 regression: a delivery recorded between 12:00 AM-8:00 AM Manila time
        must still count as "today" for the Recorder, even though its UTC date differs."""
        delivery = self.create_delivery()
        # 11:00 PM UTC == 7:00 AM the *next* calendar day in Asia/Manila (UTC+8).
        utc_late_night = timezone.now().replace(hour=23, minute=0, second=0, microsecond=0)
        Delivery.objects.filter(pk=delivery.pk).update(created_at=utc_late_night)
        delivery.refresh_from_db()
        local_today = timezone.localtime(delivery.created_at).date() == timezone.localdate()
        self.assertEqual(delivery.editable_by(self.recorder), local_today)

    # ---------------------------------------------------------------- data integrity regressions

    def test_editing_delivery_does_not_reprice_unchanged_items(self):
        """ISS-01 regression: editing a delivery (e.g. its remarks) must not re-price
        existing items even if a newer price rate now exists for the same species/grade."""
        delivery = self.create_delivery()
        original_item = delivery.items.get()
        original_price = original_item.price_per_kg

        # A manager sets a new, higher rate effective on or before the landing date.
        PriceRate.objects.create(
            species=self.species,
            grade="A",
            price_per_kg=500,
            effective_date=self.rate_effective + timedelta(days=1),
            set_by=self.manager,
        )

        self.client.login(username="rec", password="pass12345")
        data = self.base_post_data(remarks="Updated remarks only")
        data["items-INITIAL_FORMS"] = "1"
        data["items-0-id"] = original_item.pk
        response = self.client.post(reverse("deliveries:delivery_edit", args=[delivery.pk]), data)
        self.assertEqual(response.status_code, 302)

        original_item.refresh_from_db()
        self.assertEqual(original_item.price_per_kg, original_price)  # unchanged

    def test_edit_writes_field_level_audit_entries(self):
        """ISS-06 regression: edits record which field changed, with old and new values."""
        delivery = self.create_delivery()
        item = delivery.items.get()
        self.client.login(username="rec", password="pass12345")
        data = self.base_post_data(remarks="A new remark")
        data["items-INITIAL_FORMS"] = "1"
        data["items-0-id"] = item.pk
        self.client.post(reverse("deliveries:delivery_edit", args=[delivery.pk]), data)

        entry = AuditLog.objects.filter(
            record_id=delivery.pk, action=AuditLog.Action.UPDATE, field_name="remarks"
        ).first()
        self.assertIsNotNone(entry)
        self.assertEqual(entry.new_value, "A new remark")

    def test_voiding_requires_a_reason_of_at_least_5_characters(self):
        delivery = self.create_delivery()
        self.client.login(username="mgr", password="pass12345")
        response = self.client.post(reverse("deliveries:delivery_void", args=[delivery.pk]), {"reason": "oops"})
        self.assertEqual(response.status_code, 200)  # re-rendered with a validation error
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, Delivery.Status.ACTIVE)

    def test_manager_account_can_access_master_data_admin(self):
        """ISS-02 regression: a Manager account can sign in to /admin/ to maintain
        Fisher/Boat/Species/PriceRate, without being a full Django superuser."""
        self.assertTrue(self.manager.is_staff)
        self.assertFalse(self.manager.is_superuser)
        self.assertTrue(self.manager.has_perm("deliveries.add_fisher"))
        self.assertTrue(self.manager.has_perm("deliveries.change_pricerate"))

    def test_recorder_account_has_no_staff_access(self):
        self.assertFalse(self.recorder.is_staff)
        self.assertFalse(self.recorder.has_perm("deliveries.add_fisher"))
