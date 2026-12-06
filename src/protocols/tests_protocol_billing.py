"""Tests for protocol billing («Facturar a»)."""

from datetime import date

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.test_helpers import (
    create_complete_veterinarian_user,
    create_report_capable_lab_staff,
    ensure_veterinarian_profile_complete,
)
from protocols.billing import (
    billing_defaults_from_veterinarian,
    billing_form_data_from_veterinarian,
)
from protocols.forms import CytologyProtocolForm, ProtocolEditForm
from protocols.models import Protocol, ProtocolBilling, Report
from protocols.services.pdf_service import PDFGenerationService
from protocols.services.report_pdf_builder import build_report_context

User = get_user_model()


class ProtocolBillingFormTests(TestCase):
    """Create/edit billing persistence and validation."""

    def setUp(self):
        """Create a complete veterinarian for defaults."""
        self.user, self.veterinarian = create_complete_veterinarian_user(
            email="billing-vet@example.com",
            username="billingvet",
            is_verified=True,
        )

    def _cytology_payload(self, **overrides):
        data = {
            "species": "Canino",
            "animal_identification": "Max",
            "presumptive_diagnosis": "Masa",
            "submission_date": date.today(),
            "sampling_site": "Piel",
            "number_of_slides": 1,
            **billing_form_data_from_veterinarian(self.veterinarian),
        }
        data.update(overrides)
        return data

    def test_defaults_from_veterinarian(self):
        """Helper maps profile fields into billing defaults."""
        defaults = billing_defaults_from_veterinarian(self.veterinarian)
        self.assertEqual(
            defaults["full_name"], self.veterinarian.get_full_name()
        )
        self.assertEqual(defaults["cuil_cuit"], self.veterinarian.cuil_cuit)
        self.assertEqual(defaults["email"], self.veterinarian.email)
        self.assertEqual(defaults["phone"], self.veterinarian.phone)
        self.assertTrue(defaults["address"])

    def test_create_requires_billing_fields(self):
        """Missing billing fields invalidate the create form."""
        form = CytologyProtocolForm(
            data={
                "species": "Canino",
                "animal_identification": "Max",
                "presumptive_diagnosis": "Masa",
                "submission_date": date.today(),
                "sampling_site": "Piel",
                "number_of_slides": 1,
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("billing_full_name", form.errors)

    def test_create_saves_billing_and_allows_override(self):
        """Create stores ProtocolBilling; override name is persisted."""
        payload = self._cytology_payload(
            billing_full_name="Clínica Vet Sur SA",
            billing_cuil_cuit="30-12345678-9",
        )
        form = CytologyProtocolForm(
            data=payload, veterinarian=self.veterinarian
        )
        self.assertTrue(form.is_valid(), form.errors)
        protocol = form.save(veterinarian=self.veterinarian)
        billing = ProtocolBilling.objects.get(protocol=protocol)
        self.assertEqual(billing.full_name, "Clínica Vet Sur SA")
        self.assertEqual(billing.cuil_cuit, "30-12345678-9")

    def test_edit_updates_billing(self):
        """Protocol edit updates the billing snapshot."""
        create_form = CytologyProtocolForm(
            data=self._cytology_payload(), veterinarian=self.veterinarian
        )
        self.assertTrue(create_form.is_valid(), create_form.errors)
        protocol = create_form.save(veterinarian=self.veterinarian)

        edit_data = {
            "species": protocol.species,
            "animal_identification": protocol.animal_identification,
            "presumptive_diagnosis": protocol.presumptive_diagnosis,
            "submission_date": protocol.submission_date,
            "billing_full_name": "Otro Destinatario",
            "billing_cuil_cuit": "20-11111111-1",
            "billing_address": "Calle Nueva 123",
            "billing_email": "otro@example.com",
            "billing_phone": "+54 341 9999999",
        }
        form = ProtocolEditForm(data=edit_data, instance=protocol)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        billing = ProtocolBilling.objects.get(protocol=protocol)
        self.assertEqual(billing.full_name, "Otro Destinatario")
        self.assertEqual(billing.email, "otro@example.com")


class ProtocolBillingViewTests(TestCase):
    """Detail/report surfaces for Facturar a."""

    def setUp(self):
        """Create protocol with billing and lab/vet users."""
        self.vet_user, self.veterinarian = create_complete_veterinarian_user(
            email="billing-view-vet@example.com",
            username="billingviewvet",
            is_verified=True,
        )
        ensure_veterinarian_profile_complete(self.veterinarian)
        self.lab_user, self.lab_staff = create_report_capable_lab_staff(
            email="billing-lab@example.com",
            username="billinglab",
        )
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Masa",
            submission_date=date.today(),
            status=Protocol.Status.READY,
            protocol_number="CT 26/099",
        )
        self.billing = ProtocolBilling.objects.create(
            protocol=self.protocol,
            full_name="Factura Test SA",
            cuil_cuit="30-99887766-5",
            address="San Martín 100, Rosario",
            email="factura@example.com",
            phone="+54 341 5550000",
        )
        self.client = Client()

    def test_protocol_detail_shows_billing(self):
        """Protocol detail includes Facturar a card."""
        self.client.login(
            email="billing-view-vet@example.com", password="testpass123"
        )
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Facturar a")
        self.assertContains(response, "Factura Test SA")
        self.assertContains(response, "30-99887766-5")
        self.assertContains(response, "print-card")
        self.assertNotContains(
            response,
            'class="bg-white shadow-md rounded-lg p-6 print-card no-print"',
        )
        # Billing card must remain printable (no no-print on that block)
        content = response.content.decode()
        billing_idx = content.find("Facturar a")
        self.assertGreater(billing_idx, 0)
        card_start = content.rfind("<div", 0, billing_idx)
        card_snippet = content[card_start : billing_idx + 20]
        self.assertIn("print-card", card_snippet)
        self.assertNotIn("no-print", card_snippet)

    def test_report_detail_and_pdf_include_billing(self):
        """Report HTML and PDF context include billing data."""
        report = Report.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            laboratory_staff=self.lab_staff,
            diagnosis="OK",
            status=Report.Status.FINALIZED,
        )
        self.client.login(
            email="billing-lab@example.com", password="testpass123"
        )
        response = self.client.get(
            reverse("protocols:report_detail", kwargs={"pk": report.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Facturar a")
        self.assertContains(response, "Factura Test SA")

        context = build_report_context(report)
        self.assertTrue(context.billing_lines)
        self.assertIn("Facturar a:", context.billing_lines)
        self.assertTrue(
            any("Factura Test SA" in line for line in context.billing_lines)
        )

        pdf_buffer, _pdf_hash = PDFGenerationService().generate_report_pdf(
            report
        )
        self.assertGreater(len(pdf_buffer.getvalue()), 0)
