"""Tests for full administrator onboarding and work modes."""

from django.contrib.admin.sites import AdminSite
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse

from accounts.admin import UserAdmin
from accounts.forms_full_admin import FullAdministratorOnboardingForm
from accounts.models import LaboratoryStaff, User, Veterinarian
from accounts.work_modes import (
    MODE_ADMIN,
    MODE_LAB,
    MODE_VET,
    available_work_modes,
    user_can_act_as_veterinarian,
)


class FullAdminOnboardingFormTest(TestCase):
    """Wizard create / complete paths."""

    def setUp(self):
        """Create acting admin."""
        self.actor = User.objects.create_user(
            email="actor-admin@example.com",
            username="actor-admin",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
        )

    def _new_payload(self, **overrides):
        data = {
            "onboarding_mode": FullAdministratorOnboardingForm.MODE_NEW,
            "email": "full-admin@example.com",
            "password1": "securepass123",
            "password2": "securepass123",
            "first_name": "Ana",
            "last_name": "Admin",
            "lab_license_number": "LAB-FULL-001",
            "lab_position": "Jefa",
            "lab_specialty": "",
            "lab_phone": "+54 11 1111",
            "can_create_reports": True,
            "vet_license_number": "MP-FULL-001",
            "vet_dni": "30111222",
            "vet_cuil_cuit": "27-30111222-3",
            "vet_phone": "+54 11 2222",
            "province": "Santa Fe",
            "locality": "Esperanza",
            "street": "San Martín",
            "number": "100",
            "postal_code": "3080",
        }
        data.update(overrides)
        return data

    def test_create_full_administrator(self):
        """New admin gets Lab + verified Vet profiles."""
        form = FullAdministratorOnboardingForm(
            data=self._new_payload(),
            created_by=self.actor,
        )
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertEqual(user.role, User.Role.ADMIN)
        self.assertTrue(user.email_verified)
        self.assertTrue(user.has_laboratory_staff_profile)
        self.assertTrue(user.has_veterinarian_profile)
        self.assertTrue(user.can_act_as_veterinarian)
        vet = user.veterinarian_profile
        self.assertTrue(vet.is_verified)
        self.assertTrue(vet.is_profile_complete_for_access())

    def test_complete_existing_admin_missing_profiles(self):
        """Existing admin without profiles receives Lab + Vet."""
        bare = User.objects.create_user(
            email="bare-admin@example.com",
            username="bare-admin",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
            first_name="Bare",
            last_name="Admin",
        )
        data = self._new_payload(
            onboarding_mode=FullAdministratorOnboardingForm.MODE_EXISTING,
            existing_admin=bare.pk,
            email="",
            password1="",
            password2="",
            lab_license_number="LAB-BARE-001",
            vet_license_number="MP-BARE-001",
        )
        form = FullAdministratorOnboardingForm(
            data=data,
            created_by=self.actor,
        )
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertEqual(user.pk, bare.pk)
        self.assertTrue(LaboratoryStaff.objects.filter(user=user).exists())
        self.assertTrue(Veterinarian.objects.filter(user=user).exists())


class FullAdminWizardViewTest(TestCase):
    """HTTP end-to-end: POST wizard and inspect the registered user."""

    def setUp(self):
        """Log in as an existing administrator."""
        self.actor = User.objects.create_user(
            email="wizard-actor@example.com",
            username="wizard-actor",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
        )
        self.client = Client()
        self.client.login(
            email="wizard-actor@example.com", password="testpass123"
        )

    def test_post_wizard_creates_full_admin_user(self):
        """Wizard POST creates ADMIN with Lab + Vet + Address and can log in."""
        email = "wizard-created@example.com"
        password = "securepass123"
        response = self.client.post(
            reverse("accounts:create_full_administrator"),
            data={
                "onboarding_mode": FullAdministratorOnboardingForm.MODE_NEW,
                "email": email,
                "password1": password,
                "password2": password,
                "first_name": "Carla",
                "last_name": "Completa",
                "lab_license_number": "LAB-WIZARD-99",
                "lab_position": "Directora",
                "lab_specialty": "Anatomía",
                "lab_phone": "+54 341 555",
                "can_create_reports": "on",
                "vet_license_number": "MP-WIZARD-99",
                "vet_dni": "28123456",
                "vet_cuil_cuit": "27-28123456-9",
                "vet_phone": "+54 341 666",
                "province": "Santa Fe",
                "locality": "Esperanza",
                "street": "Rivadavia",
                "number": "450",
                "postal_code": "3080",
            },
        )
        self.assertEqual(response.status_code, 302, response.content)
        self.assertRedirects(
            response,
            reverse("pages:dashboard_admin"),
            fetch_redirect_response=False,
        )

        user = User.objects.get(email=email)
        self.assertEqual(user.role, User.Role.ADMIN)
        self.assertTrue(user.is_active)
        self.assertTrue(user.email_verified)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)
        self.assertEqual(user.first_name, "Carla")
        self.assertEqual(user.last_name, "Completa")

        lab = LaboratoryStaff.objects.get(user=user)
        self.assertEqual(lab.license_number, "LAB-WIZARD-99")
        self.assertTrue(lab.can_create_reports)

        vet = Veterinarian.objects.get(user=user)
        self.assertTrue(vet.is_verified)
        self.assertEqual(vet.cuil_cuit, "27-28123456-9")
        self.assertEqual(vet.dni, "28123456")
        self.assertTrue(vet.is_profile_complete_for_access())
        self.assertEqual(vet.address.locality, "Esperanza")
        self.assertEqual(vet.address.street, "Rivadavia")

        self.assertTrue(user.can_act_as_veterinarian)
        self.assertEqual(
            available_work_modes(user),
            [MODE_ADMIN, MODE_LAB, MODE_VET],
        )

        self.client.logout()
        self.assertTrue(self.client.login(email=email, password=password))

    def test_dashboard_shows_wizard_entry_points(self):
        """Admin dashboard links to the full-administrator wizard."""
        response = self.client.get(reverse("pages:dashboard_admin"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, reverse("accounts:create_full_administrator")
        )
        self.assertContains(response, "Administrador completo")


class PromoteToAdministratorAdminActionTest(TestCase):
    """Django admin promotion action."""

    def setUp(self):
        """Create lab user and admin site."""
        self.lab = User.objects.create_user(
            email="lab-promote@example.com",
            username="lab-promote",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
        )
        LaboratoryStaff.objects.create(
            user=self.lab,
            first_name="Lab",
            last_name="User",
            license_number="LAB-PROMOTE-1",
        )
        self.site = AdminSite()
        self.admin = UserAdmin(User, self.site)
        self.factory = RequestFactory()
        self.request = self.factory.post("/")
        self.request.user = User.objects.create_user(
            email="super@example.com",
            username="super",
            password="testpass123",
            role=User.Role.ADMIN,
        )
        self.request.session = {}
        self.request._messages = FallbackStorage(self.request)

    def test_promote_lab_to_admin(self):
        """PERSONAL_LAB becomes ADMIN and keeps lab profile."""
        queryset = User.objects.filter(pk=self.lab.pk)
        self.admin.promote_to_administrator(self.request, queryset)
        self.lab.refresh_from_db()
        self.assertEqual(self.lab.role, User.Role.ADMIN)
        self.assertTrue(self.lab.is_superuser)
        self.assertTrue(LaboratoryStaff.objects.filter(user=self.lab).exists())


class WorkModeAndProtocolAccessTest(TestCase):
    """Work modes and protocol create as admin-vet."""

    def setUp(self):
        """Create full admin via form."""
        self.actor = User.objects.create_user(
            email="actor2@example.com",
            username="actor2",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
        )
        form = FullAdministratorOnboardingForm(
            data={
                "onboarding_mode": FullAdministratorOnboardingForm.MODE_NEW,
                "email": "mode-admin@example.com",
                "password1": "securepass123",
                "password2": "securepass123",
                "first_name": "Mode",
                "last_name": "Admin",
                "lab_license_number": "LAB-MODE-001",
                "lab_position": "",
                "lab_specialty": "",
                "lab_phone": "",
                "can_create_reports": True,
                "vet_license_number": "MP-MODE-001",
                "vet_dni": "30999888",
                "vet_cuil_cuit": "20-30999888-1",
                "vet_phone": "+54 341 111",
                "province": "Santa Fe",
                "locality": "Esperanza",
                "street": "Calle",
                "number": "1",
                "postal_code": "3080",
            },
            created_by=self.actor,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.full_admin = form.save()
        self.client = Client()

    def test_available_modes_include_all_three(self):
        """Full admin can switch admin/lab/vet."""
        modes = available_work_modes(self.full_admin)
        self.assertEqual(modes, [MODE_ADMIN, MODE_LAB, MODE_VET])
        self.assertTrue(user_can_act_as_veterinarian(self.full_admin))

    def test_switch_work_mode_and_create_protocol(self):
        """Admin in vet mode can open cytology create form."""
        self.client.login(
            email="mode-admin@example.com", password="securepass123"
        )
        response = self.client.post(
            reverse("accounts:switch_work_mode"),
            data={"mode": MODE_VET},
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.get(
            reverse("protocols:protocol_create_cytology")
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Facturar a")

    def test_wizard_view_requires_admin(self):
        """Non-admin cannot open full administrator wizard."""
        User.objects.create_user(
            email="vetonly@example.com",
            username="vetonly",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
        )
        self.client.login(email="vetonly@example.com", password="testpass123")
        response = self.client.get(
            reverse("accounts:create_full_administrator")
        )
        self.assertIn(response.status_code, (302, 403))
