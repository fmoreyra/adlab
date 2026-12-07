"""Tests for laboratory staff → Veterinarian profile onboarding."""

from datetime import date

from django.test import Client, TestCase
from django.urls import reverse

from accounts.forms_lab_staff_vet import LabStaffVeterinarianOnboardingForm
from accounts.mixins import user_owns_protocol
from accounts.models import Address, User, Veterinarian
from accounts.test_helpers import ensure_lab_staff_onboarded
from accounts.work_modes import (
    MODE_LAB,
    MODE_VET,
    available_work_modes,
    user_can_act_as_veterinarian,
)
from protocols.billing import billing_form_data_from_veterinarian
from protocols.models import Protocol
from protocols.protocol_detail_context import (
    build_protocol_detail_action_context,
)


class LabStaffVetOnboardingFormTest(TestCase):
    """Form creates verified Vet for existing lab staff."""

    def setUp(self):
        """Create lab staff without Veterinarian profile."""
        self.lab_user = User.objects.create_user(
            email="lab-vet@example.com",
            username="lab-vet",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            first_name="Laura",
            last_name="Lab",
        )
        ensure_lab_staff_onboarded(
            self.lab_user,
            license_number="LAB-VET-001",
            can_create_reports=True,
        )

    def _payload(self, **overrides):
        data = {
            "first_name": "Laura",
            "last_name": "Lab",
            "vet_license_number": "MP-LAB-001",
            "vet_dni": "30123456",
            "vet_cuil_cuit": "27-30123456-8",
            "vet_phone": "+54 341 5555555",
            "province": "Santa Fe",
            "locality": "Rosario",
            "street": "Córdoba",
            "number": "1200",
            "postal_code": "2000",
        }
        data.update(overrides)
        return data

    def test_self_service_creates_verified_vet(self):
        """Lab staff completes own Veterinarian profile."""
        form = LabStaffVeterinarianOnboardingForm(
            data=self._payload(),
            acting_user=self.lab_user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertEqual(user.pk, self.lab_user.pk)
        self.assertEqual(user.role, User.Role.PERSONAL_LAB)
        self.assertTrue(user.has_veterinarian_profile)
        self.assertTrue(user_can_act_as_veterinarian(user))
        vet = user.veterinarian_profile
        self.assertTrue(vet.is_verified)
        self.assertTrue(vet.is_profile_complete_for_access())
        self.assertEqual(
            available_work_modes(user),
            [MODE_LAB, MODE_VET],
        )

    def test_admin_can_complete_for_staff(self):
        """Admin selects lab staff and attaches Veterinarian."""
        admin = User.objects.create_user(
            email="admin-labvet@example.com",
            username="admin-labvet",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
        )
        form = LabStaffVeterinarianOnboardingForm(
            data=self._payload(existing_staff=self.lab_user.pk),
            acting_user=admin,
        )
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertEqual(user.pk, self.lab_user.pk)
        self.assertTrue(
            Veterinarian.objects.filter(user=self.lab_user).exists()
        )


class LabStaffVetOnboardingViewTest(TestCase):
    """HTTP coverage for wizard and dashboard CTA."""

    def setUp(self):
        """Create lab staff and client."""
        self.client = Client()
        self.lab_user = User.objects.create_user(
            email="lab-view@example.com",
            username="lab-view",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            first_name="Luis",
            last_name="Vista",
        )
        ensure_lab_staff_onboarded(
            self.lab_user,
            license_number="LAB-VIEW-001",
            can_create_reports=False,
        )

    def test_dashboard_shows_complete_cta(self):
        """Lab dashboard links to veterinarian profile wizard."""
        self.client.login(
            username="lab-view@example.com", password="testpass123"
        )
        response = self.client.get(reverse("pages:dashboard_lab_staff"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, reverse("accounts:complete_lab_staff_veterinarian")
        )
        self.assertContains(response, "Perfil veterinario")

    def test_post_wizard_self_service(self):
        """POST creates Vet, switches to vet dashboard."""
        self.client.login(
            username="lab-view@example.com", password="testpass123"
        )
        response = self.client.post(
            reverse("accounts:complete_lab_staff_veterinarian"),
            {
                "first_name": "Luis",
                "last_name": "Vista",
                "vet_license_number": "MP-VIEW-001",
                "vet_dni": "30999888",
                "vet_cuil_cuit": "20-30999888-1",
                "vet_phone": "+54 341 1111111",
                "province": "Santa Fe",
                "locality": "Rosario",
                "street": "San Juan",
                "number": "50",
                "postal_code": "2000",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("pages:dashboard_veterinarian"))
        self.lab_user.refresh_from_db()
        self.assertTrue(self.lab_user.has_veterinarian_profile)
        self.assertTrue(self.lab_user.can_act_as_veterinarian)

    def test_dashboard_shows_vet_mode_after_profile(self):
        """With Vet profile, dashboard offers switch to vet mode."""
        vet = Veterinarian.objects.create(
            user=self.lab_user,
            first_name="Luis",
            last_name="Vista",
            license_number="MP-VIEW-002",
            dni="30999887",
            cuil_cuit="20-30999887-3",
            phone="+54 341 1111111",
            email=self.lab_user.email,
            is_verified=True,
        )
        Address.objects.create(
            veterinarian=vet,
            province="Santa Fe",
            locality="Rosario",
            street="San Juan",
            number="50",
        )
        self.client.login(
            username="lab-view@example.com", password="testpass123"
        )
        response = self.client.get(reverse("pages:dashboard_lab_staff"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Panel veterinario")
        self.assertContains(response, 'name="mode" value="vet"')

    def test_external_vet_cannot_open_wizard(self):
        """External veterinarians are kept out of the lab→vet wizard."""
        User.objects.create_user(
            email="ext-vet@example.com",
            username="ext-vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
        )
        self.client.login(
            username="ext-vet@example.com", password="testpass123"
        )
        response = self.client.get(
            reverse("accounts:complete_lab_staff_veterinarian")
        )
        self.assertEqual(response.status_code, 302)
        # Incomplete external vets are steered to complete-profile middleware,
        # or our view sends them to the generic dashboard.
        self.assertIn(
            response.url,
            {
                reverse("pages:dashboard"),
                reverse("accounts:complete_profile"),
            },
        )


class LabStaffVetProtocolOwnershipTest(TestCase):
    """Lab+vet can create, list, and act as owner of own protocols."""

    def setUp(self):
        """Create onboarded lab staff with verified Veterinarian profile."""
        self.client = Client()
        self.lab_user = User.objects.create_user(
            email="lab-owner@example.com",
            username="lab-owner",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            first_name="Omar",
            last_name="Owner",
        )
        ensure_lab_staff_onboarded(
            self.lab_user,
            license_number="LAB-OWN-001",
            can_create_reports=False,
        )
        self.vet = Veterinarian.objects.create(
            user=self.lab_user,
            first_name="Omar",
            last_name="Owner",
            license_number="MP-OWN-001",
            dni="30888777",
            cuil_cuit="20-30888777-5",
            phone="+54 341 2222222",
            email=self.lab_user.email,
            is_verified=True,
        )
        Address.objects.create(
            veterinarian=self.vet,
            province="Santa Fe",
            locality="Rosario",
            street="Mitre",
            number="10",
        )
        self.client.login(
            username="lab-owner@example.com", password="testpass123"
        )
        session = self.client.session
        session["active_work_mode"] = MODE_VET
        session.save()

    def test_user_owns_protocol_helper(self):
        """Ownership ignores role and uses linked Veterinarian."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.vet,
            species="Canino",
            animal_identification="Rex",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )
        self.assertTrue(user_owns_protocol(self.lab_user, protocol))
        context = build_protocol_detail_action_context(self.lab_user, protocol)
        self.assertTrue(context["show_vet_actions"])
        self.assertTrue(context["is_protocol_owner"])

    def test_create_and_list_own_protocol_in_vet_mode(self):
        """Create cytology as linked vet and open Mis Protocolos."""
        response = self.client.post(
            reverse("protocols:protocol_create_cytology"),
            {
                "species": "Canino",
                "animal_identification": "Luna",
                "presumptive_diagnosis": "Control",
                "submission_date": date.today(),
                "technique_used": "Punción (PAAF)",
                "sampling_site": "Linfonódulo",
                "number_of_slides": 1,
                **billing_form_data_from_veterinarian(self.vet),
            },
        )
        self.assertEqual(response.status_code, 302)
        protocol = Protocol.objects.get(animal_identification="Luna")
        self.assertEqual(protocol.veterinarian_id, self.vet.pk)

        list_response = self.client.get(reverse("protocols:protocol_list"))
        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, "Luna")

        detail = self.client.get(
            reverse("protocols:protocol_detail", kwargs={"pk": protocol.pk})
        )
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Enviar protocolo")
        self.assertContains(detail, "Acciones del veterinario")

    def test_submit_own_draft_as_linked_vet(self):
        """Submit draft protocol owned via linked Veterinarian profile."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.vet,
            species="Felino",
            animal_identification="Michi",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
            status=Protocol.Status.DRAFT,
        )
        response = self.client.post(
            reverse("protocols:protocol_submit", kwargs={"pk": protocol.pk})
        )
        self.assertEqual(response.status_code, 302)
        protocol.refresh_from_db()
        self.assertEqual(protocol.status, Protocol.Status.SUBMITTED)
        self.assertTrue(protocol.temporary_code)
