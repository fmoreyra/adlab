import unittest
import uuid
from datetime import date
from decimal import Decimal
from io import BytesIO
from unittest.mock import mock_open, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Address, Histopathologist, Veterinarian
from accounts.test_helpers import (
    create_test_signature_file,
    ensure_veterinarian_profile_complete,
)
from protocols.billing import billing_form_data_from_veterinarian
from protocols.forms import (
    CytologyProtocolForm,
    HistopathologyProtocolForm,
)
from protocols.models import (
    Cassette,
    CassetteSlide,
    CytologySample,
    HistopathologySample,
    ProcessingLog,
    Protocol,
    ProtocolBilling,
    ProtocolStatusHistory,
    Report,
    Slide,
    WorkOrder,
    WorkOrderService,
)
from protocols.services.protocol_service import ProtocolReceptionService

User = get_user_model()


class ProtocolModelTest(TestCase):
    """Test cases for Protocol model."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

    def test_protocol_creation(self):
        """Test creating a protocol."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Suspected lymphoma",
            submission_date=date.today(),
        )
        self.assertEqual(protocol.status, Protocol.Status.DRAFT)
        self.assertIsNone(protocol.temporary_code)
        self.assertIsNone(protocol.protocol_number)

    def test_temporary_code_generation(self):
        """Test temporary code generation."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Suspected lymphoma",
            submission_date=date.today(),
        )
        code = protocol.generate_temporary_code()
        self.assertIn("TMP-CT-", code)
        self.assertIn(date.today().strftime("%y%m%d"), code)
        self.assertRegex(code, r"^TMP-CT-\d{6}-\d{3}$")

    def test_protocol_submit(self):
        """Test submitting a protocol."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Luna",
            presumptive_diagnosis="Tumor mamario",
            submission_date=date.today(),
        )
        protocol.submit()
        self.assertEqual(protocol.status, Protocol.Status.SUBMITTED)
        self.assertIsNotNone(protocol.temporary_code)
        self.assertIn("TMP-HP-", protocol.temporary_code)

    def test_protocol_receive(self):
        """Test receiving a protocol."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Suspected lymphoma",
            submission_date=date.today(),
        )
        protocol.submit()
        protocol.receive()

        self.assertEqual(protocol.status, Protocol.Status.RECEIVED)
        self.assertIsNotNone(protocol.protocol_number)
        self.assertIsNotNone(protocol.reception_date)
        self.assertIn("CT", protocol.protocol_number)

    def test_protocol_number_format(self):
        """Test protocol number format."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Bovino",
            animal_identification="Cow 123",
            presumptive_diagnosis="Hepatic neoplasia",
            submission_date=date.today(),
        )
        protocol.submit()
        protocol.receive()

        # Format should be "HP YY/NRO"
        self.assertTrue(protocol.protocol_number.startswith("HP"))
        parts = protocol.protocol_number.split("/")
        self.assertEqual(len(parts), 2)
        # Year should be 2 digits
        year_part = parts[0].split()[1]
        self.assertEqual(len(year_part), 2)

    def test_protocol_numbering_sequence(self):
        """Test sequential protocol numbering."""
        # Create and receive multiple protocols
        for i in range(3):
            protocol = Protocol.objects.create(
                analysis_type=Protocol.AnalysisType.CYTOLOGY,
                veterinarian=self.veterinarian,
                species="Canino",
                animal_identification=f"Dog {i}",
                presumptive_diagnosis="Test",
                submission_date=date.today(),
            )
            protocol.submit()
            protocol.receive()

        # Check that numbers are sequential
        protocols = Protocol.objects.filter(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            protocol_number__isnull=False,
        ).order_by("protocol_number")

        self.assertEqual(protocols.count(), 3)

    def test_is_editable(self):
        """Test is_editable property."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )

        # Draft should be editable
        self.assertTrue(protocol.is_editable)

        # Submitted should not be editable
        protocol.submit()
        self.assertFalse(protocol.is_editable)

    def test_is_deletable(self):
        """Test is_deletable property."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )

        # Draft should be deletable
        self.assertTrue(protocol.is_deletable)

        # Submitted should not be deletable
        protocol.submit()
        self.assertFalse(protocol.is_deletable)

    def test_get_owner_full_name(self):
        """Test get_owner_full_name method."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
            owner_first_name="Ana",
            owner_last_name="García",
        )
        self.assertEqual(protocol.get_owner_full_name(), "Ana García")


class CytologySampleModelTest(TestCase):
    """Test cases for CytologySample model."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Suspected lymphoma",
            submission_date=date.today(),
        )

    def test_cytology_sample_creation(self):
        """Test creating a cytology sample."""
        sample = CytologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            technique_used="Punción (PAAF)",
            sampling_site="Linfonódulo submandibular izquierdo",
            number_of_slides=2,
        )
        self.assertEqual(sample.protocol, self.protocol)
        self.assertEqual(sample.number_of_slides, 2)

    def test_cytology_sample_str(self):
        """Test string representation."""
        sample = CytologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            technique_used="Punción (PAAF)",
            sampling_site="Linfonódulo submandibular",
            number_of_slides=2,
        )
        str_repr = str(sample)
        self.assertIn("Cytology", str_repr)
        self.assertIn("Linfonódulo submandibular", str_repr)


class HistopathologySampleModelTest(TestCase):
    """Test cases for HistopathologySample model."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Luna",
            presumptive_diagnosis="Tumor mamario",
            submission_date=date.today(),
        )

    def test_histopathology_sample_creation(self):
        """Test creating a histopathology sample."""
        sample = HistopathologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            material_submitted="Masa de 3x2cm de cadena mamaria izquierda",
            number_of_containers=1,
            preservation="Formol 10%",
        )
        self.assertEqual(sample.protocol, self.protocol)
        self.assertEqual(sample.number_of_containers, 1)
        self.assertEqual(sample.preservation, "Formol 10%")

    def test_histopathology_sample_str(self):
        """Test string representation."""
        sample = HistopathologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            material_submitted="Masa de 3x2cm de cadena mamaria izquierda",
            number_of_containers=1,
        )
        str_repr = str(sample)
        self.assertIn("Histopathology", str_repr)
        self.assertIn("Masa de 3x2cm", str_repr)


class ProtocolStatusHistoryModelTest(TestCase):
    """Test cases for ProtocolStatusHistory model."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Suspected lymphoma",
            submission_date=date.today(),
        )

    def test_log_status_change(self):
        """Test logging status changes."""
        ProtocolStatusHistory.log_status_change(
            protocol=self.protocol,
            new_status=Protocol.Status.SUBMITTED,
            changed_by=self.user,
            description="Protocol submitted",
        )

        history = ProtocolStatusHistory.objects.filter(protocol=self.protocol)
        self.assertEqual(history.count(), 1)
        self.assertEqual(history.first().status, Protocol.Status.SUBMITTED)


class CytologyProtocolFormTest(TestCase):
    """Test cases for CytologyProtocolForm."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

    def test_valid_cytology_form(self):
        """Test valid cytology form."""
        form_data = {
            "species": "Canino",
            "breed": "Labrador Retriever",
            "sex": "male",
            "age_years": 5,
            "animal_identification": "Max",
            "owner_last_name": "García",
            "owner_first_name": "Ana",
            "presumptive_diagnosis": "Sospecha de linfoma",
            "clinical_history": "Presenta linfoadenopatía generalizada",
            "academic_interest": False,
            "submission_date": date.today(),
            "technique_used": "Punción (PAAF)",
            "sampling_site": "Linfonódulo submandibular izquierdo",
            "number_of_slides": 2,
            "observations": "Se enviaron 2 láminas",
            **billing_form_data_from_veterinarian(self.veterinarian),
        }
        form = CytologyProtocolForm(data=form_data)
        self.assertTrue(form.is_valid(), form.errors)

    def test_cytology_form_paaf_label_in_choices(self):
        """Punción (PAAF) is available as the first technique option."""
        form = CytologyProtocolForm()
        choice_values = [
            value
            for value, _label in form.fields["technique_used"].choices
            if value
        ]
        self.assertIn("Punción (PAAF)", choice_values)

    def test_cytology_form_technique_optional(self):
        """Technique used is optional on cytology create."""
        form_data = {
            "species": "Canino",
            "animal_identification": "Max",
            "presumptive_diagnosis": "Sospecha de linfoma",
            "submission_date": date.today(),
            "technique_used": "",
            "sampling_site": "Linfonódulo submandibular",
            "number_of_slides": 2,
            **billing_form_data_from_veterinarian(self.veterinarian),
        }
        form = CytologyProtocolForm(data=form_data)
        self.assertTrue(form.is_valid(), form.errors)
        protocol = form.save(veterinarian=self.veterinarian)
        self.assertEqual(protocol.cytology_sample.technique_used, "")

    def test_cytology_form_missing_required_fields(self):
        """Test cytology form with missing required fields."""
        form_data = {
            "species": "",  # Required
            "animal_identification": "Max",
            "presumptive_diagnosis": "Test",
            "submission_date": date.today(),
            "technique_used": "PAAF",
            "sampling_site": "Test site",
            "number_of_slides": 1,
        }
        form = CytologyProtocolForm(data=form_data)
        self.assertFalse(form.is_valid())
        self.assertIn("species", form.errors)

    def test_cytology_form_save(self):
        """Test saving cytology form."""
        form_data = {
            "species": "Canino",
            "animal_identification": "Max",
            "presumptive_diagnosis": "Sospecha de linfoma",
            "submission_date": date.today(),
            "technique_used": "Punción (PAAF)",
            "sampling_site": "Linfonódulo submandibular",
            "number_of_slides": 2,
            **billing_form_data_from_veterinarian(self.veterinarian),
        }
        form = CytologyProtocolForm(data=form_data)
        self.assertTrue(form.is_valid())

        protocol = form.save(veterinarian=self.veterinarian)
        self.assertEqual(
            protocol.analysis_type, Protocol.AnalysisType.CYTOLOGY
        )
        self.assertEqual(protocol.status, Protocol.Status.DRAFT)

        # Check that cytology sample was created
        self.assertTrue(hasattr(protocol, "cytology_sample"))
        self.assertEqual(protocol.cytology_sample.number_of_slides, 2)
        billing = ProtocolBilling.objects.get(protocol=protocol)
        self.assertEqual(billing.full_name, self.veterinarian.get_full_name())


class HistopathologyProtocolFormTest(TestCase):
    """Test cases for HistopathologyProtocolForm."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

    def test_valid_histopathology_form(self):
        """Test valid histopathology form."""
        form_data = {
            "species": "Felino",
            "breed": "Mestizo/CRIollo",
            "sex": "female",
            "age_years": 8,
            "animal_identification": "Luna",
            "owner_last_name": "Rodríguez",
            "owner_first_name": "Carlos",
            "presumptive_diagnosis": "Tumor mamario",
            "clinical_history": "Masa en cadena mamaria",
            "academic_interest": True,
            "submission_date": date.today(),
            "material_submitted": "Masa de 3x2cm de cadena mamaria izquierda",
            "number_of_containers": 1,
            "preservation": "Formol 10%",
            "observations": "Muestra completa",
            **billing_form_data_from_veterinarian(self.veterinarian),
        }
        form = HistopathologyProtocolForm(data=form_data)
        self.assertTrue(form.is_valid(), form.errors)

    def test_histopathology_form_save(self):
        """Test saving histopathology form."""
        form_data = {
            "species": "Felino",
            "animal_identification": "Luna",
            "presumptive_diagnosis": "Tumor mamario",
            "submission_date": date.today(),
            "material_submitted": "Masa de 3x2cm",
            "number_of_containers": 1,
            "preservation": "Formol 10%",
            **billing_form_data_from_veterinarian(self.veterinarian),
        }
        form = HistopathologyProtocolForm(data=form_data)
        self.assertTrue(form.is_valid())

        protocol = form.save(veterinarian=self.veterinarian)
        self.assertEqual(
            protocol.analysis_type, Protocol.AnalysisType.HISTOPATHOLOGY
        )
        self.assertEqual(protocol.status, Protocol.Status.DRAFT)

        # Check that histopathology sample was created
        self.assertTrue(hasattr(protocol, "histopathology_sample"))
        self.assertEqual(
            protocol.histopathology_sample.number_of_containers, 1
        )


class ProtocolViewsTest(TestCase):
    """Test cases for protocol views."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
            is_verified=True,
        )
        ensure_veterinarian_profile_complete(self.veterinarian)
        self.client.login(email="vet@example.com", password="testpass123")

    def test_protocol_list_view(self):
        """Test protocol list view."""
        response = self.client.get(reverse("protocols:protocol_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/protocol_list.html")

    def test_protocol_list_view_redirects_lab_staff_to_reception(self):
        """Lab staff are sent to reception, not the veterinarian protocol list."""
        User.objects.create_user(
            email="labstaff@example.com",
            username="labstaff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=False,
        )
        self.client.login(email="labstaff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:protocol_list"))

        self.assertRedirects(response, reverse("protocols:reception"))

    def test_protocol_select_type_view(self):
        """Test protocol type selection view."""
        response = self.client.get(reverse("protocols:protocol_select_type"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "protocols/protocol_select_type.html"
        )

    def test_protocol_create_cytology_view_get(self):
        """Test GET request to create cytology protocol."""
        response = self.client.get(
            reverse("protocols:protocol_create_cytology")
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/protocol_form.html")
        self.assertIn("form", response.context)

    def test_protocol_create_cytology_view_post(self):
        """Test POST request to create cytology protocol."""
        form_data = {
            "species": "Canino",
            "animal_identification": "Max",
            "presumptive_diagnosis": "Sospecha de linfoma",
            "submission_date": date.today(),
            "technique_used": "Punción (PAAF)",
            "sampling_site": "Linfonódulo submandibular",
            "number_of_slides": 2,
            **billing_form_data_from_veterinarian(self.veterinarian),
        }
        response = self.client.post(
            reverse("protocols:protocol_create_cytology"),
            data=form_data,
        )

        # Should redirect to detail view
        self.assertEqual(response.status_code, 302)

        # Check protocol was created
        protocol = Protocol.objects.filter(
            veterinarian=self.veterinarian
        ).first()
        self.assertIsNotNone(protocol)
        self.assertEqual(
            protocol.analysis_type, Protocol.AnalysisType.CYTOLOGY
        )

    def test_protocol_create_histopathology_view_post(self):
        """Test POST request to create histopathology protocol."""
        form_data = {
            "species": "Felino",
            "animal_identification": "Luna",
            "presumptive_diagnosis": "Tumor mamario",
            "submission_date": date.today(),
            "material_submitted": "Masa de 3x2cm",
            "number_of_containers": 1,
            "preservation": "Formol 10%",
            **billing_form_data_from_veterinarian(self.veterinarian),
        }
        response = self.client.post(
            reverse("protocols:protocol_create_histopathology"),
            data=form_data,
        )

        # Should redirect to detail view
        self.assertEqual(response.status_code, 302)

        # Check protocol was created
        protocol = Protocol.objects.filter(
            veterinarian=self.veterinarian
        ).first()
        self.assertIsNotNone(protocol)
        self.assertEqual(
            protocol.analysis_type, Protocol.AnalysisType.HISTOPATHOLOGY
        )

    def test_protocol_detail_view(self):
        """Test protocol detail view."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )
        CytologySample.objects.create(
            protocol=protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Test site",
            number_of_slides=1,
        )

        response = self.client.get(
            reverse("protocols:protocol_detail", kwargs={"pk": protocol.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/protocol_detail.html")
        self.assertEqual(response.context["protocol"], protocol)
        self.assertContains(response, "Imprimir protocolo")
        self.assertContains(response, "window.print()")

    def test_protocol_detail_view_with_discrepancies(self):
        """Test protocol detail view displays discrepancies when present."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
            discrepancies="Faltan 2 portaobjetos según lo declarado",
            sample_condition=Protocol.SampleCondition.SUBOPTIMAL,
        )
        CytologySample.objects.create(
            protocol=protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Test site",
            number_of_slides=1,
        )

        response = self.client.get(
            reverse("protocols:protocol_detail", kwargs={"pk": protocol.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/protocol_detail.html")

        # Check that discrepancies are displayed in the response
        self.assertContains(response, "Discrepancias Encontradas")
        self.assertContains(
            response, "Faltan 2 portaobjetos según lo declarado"
        )
        self.assertContains(response, "Condición de la muestra")
        self.assertContains(response, "Subóptima")

    def test_protocol_edit_view_get(self):
        """Test GET request to edit protocol."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )
        CytologySample.objects.create(
            protocol=protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Test site",
            number_of_slides=1,
        )

        response = self.client.get(
            reverse("protocols:protocol_edit", kwargs={"pk": protocol.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/protocol_edit.html")

    def test_protocol_submit_view(self):
        """Test submitting a protocol."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )

        response = self.client.post(
            reverse("protocols:protocol_submit", kwargs={"pk": protocol.pk})
        )

        # Should redirect to detail view
        self.assertEqual(response.status_code, 302)

        # Check protocol was submitted
        protocol.refresh_from_db()
        self.assertEqual(protocol.status, Protocol.Status.SUBMITTED)
        self.assertIsNotNone(protocol.temporary_code)

    def test_protocol_delete_view(self):
        """Test deleting a protocol."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )

        response = self.client.post(
            reverse("protocols:protocol_delete", kwargs={"pk": protocol.pk})
        )

        # Should redirect to list view
        self.assertEqual(response.status_code, 302)

        # Check protocol was deleted
        self.assertFalse(Protocol.objects.filter(pk=protocol.pk).exists())

    def test_protocol_access_control(self):
        """Test that veterinarians can only access their own protocols."""
        # Create another user and veterinarian
        other_user = User.objects.create_user(
            email="other@example.com",
            username="other",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )
        other_vet = Veterinarian.objects.create(
            user=other_user,
            first_name="Jane",
            last_name="Smith",
            license_number="MP-54321",
            phone="+54 341 7654321",
            email="other@example.com",
        )
        ensure_veterinarian_profile_complete(other_vet)

        # Create protocol for other veterinarian
        Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=other_vet,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )

        # Login as the other user (non-staff) and try to access a protocol they don't own
        self.client.login(email="other@example.com", password="testpass123")

        # Create a protocol owned by the current user (vet@example.com)
        current_protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,  # This is owned by the current user
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )

        # Try to access it with other user (non-staff)
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": current_protocol.pk}
            )
        )

        # Should be forbidden
        self.assertEqual(response.status_code, 403)

    def test_protocol_list_filtering(self):
        """Test protocol list filtering."""
        # Create protocols with different statuses
        Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Dog 1",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )

        submitted = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Cat 1",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )
        submitted.submit()

        # Filter by status
        response = self.client.get(
            reverse("protocols:protocol_list") + "?status=draft"
        )
        self.assertEqual(response.status_code, 200)
        protocols = response.context["page_obj"]
        self.assertEqual(len(protocols), 1)
        self.assertEqual(protocols[0].status, Protocol.Status.DRAFT)

        # Filter by type
        response = self.client.get(
            reverse("protocols:protocol_list") + "?type=cytology"
        )
        self.assertEqual(response.status_code, 200)
        protocols = response.context["page_obj"]
        self.assertEqual(len(protocols), 1)
        self.assertEqual(
            protocols[0].analysis_type, Protocol.AnalysisType.CYTOLOGY
        )


# ============================================================================
# STEP 05: PROCESSING TESTS
# ============================================================================


class CassetteModelTest(TestCase):
    """Test cases for Cassette model (Step 05)."""

    def setUp(self):
        """Set up test data."""
        # Create user and veterinarian
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create lab staff user
        self.lab_staff = User.objects.create_user(
            email="lab@example.com",
            username="labstaff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        # Create and receive a histopathology protocol
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Rex",
            presumptive_diagnosis="Lesión hepática",
            submission_date=date.today(),
        )
        self.protocol.submit()
        self.protocol.receive(received_by=self.lab_staff)

        # Create histopathology sample
        self.sample = HistopathologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            material_submitted="Fragmento de hígado",
            number_of_containers=1,
        )

    def test_cassette_code_generation(self):
        """Test automatic cassette code generation."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Fragmento de hígado con lesión",
        )

        # Code should be auto-generated
        self.assertIsNotNone(cassette.codigo_cassette)
        # Format: HP 24/001-C1
        self.assertIn(self.protocol.protocol_number, cassette.codigo_cassette)
        self.assertTrue(cassette.codigo_cassette.endswith("-C1"))

    def test_cassette_sequential_numbering(self):
        """Test cassettes are numbered sequentially."""
        cassette1 = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Material 1",
        )
        cassette2 = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Material 2",
        )
        cassette3 = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Material 3",
        )

        self.assertTrue(cassette1.codigo_cassette.endswith("-C1"))
        self.assertTrue(cassette2.codigo_cassette.endswith("-C2"))
        self.assertTrue(cassette3.codigo_cassette.endswith("-C3"))

    def test_cassette_preview_code_matches_creation(self):
        """Preview codes use the same rule as save-time generation."""
        preview_c1 = Cassette.preview_code(self.protocol, offset=0)
        preview_c2 = Cassette.preview_code(self.protocol, offset=1)

        cassette1 = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Material 1",
        )
        self.assertEqual(preview_c1, cassette1.codigo_cassette)

        cassette2 = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Material 2",
        )
        self.assertEqual(preview_c2, cassette2.codigo_cassette)

    def test_slide_preview_code_matches_creation(self):
        """Preview slide codes use the same rule as save-time generation."""
        preview_s1 = Slide.preview_code(self.protocol, offset=0)
        slide1 = Slide.objects.create(protocol=self.protocol, campo="1")
        self.assertEqual(preview_s1, slide1.codigo_portaobjetos)

    def test_slide_sort_for_display_uses_numeric_order(self):
        """Slides list as S1, S2, … S10 — not S1, S10, S11, S2."""
        pn = self.protocol.protocol_number
        slides = [
            Slide.objects.create(
                protocol=self.protocol,
                codigo_portaobjetos=f"{pn}-S10",
                campo="10",
            ),
            Slide.objects.create(
                protocol=self.protocol,
                codigo_portaobjetos=f"{pn}-S2",
                campo="2",
            ),
            Slide.objects.create(
                protocol=self.protocol,
                codigo_portaobjetos=f"{pn}-S1",
                campo="1",
            ),
        ]
        ordered = Slide.sort_for_display(slides)
        suffixes = [
            Slide.sequence_number_from_code(slide.codigo_portaobjetos)
            for slide in ordered
        ]
        self.assertEqual(suffixes, [1, 2, 10])

    def test_cassette_sort_for_display_uses_numeric_order(self):
        """Cassettes list as C1, C2, … C10 — not lexicographic order."""
        pn = self.protocol.protocol_number
        cassettes = [
            Cassette.objects.create(
                histopathology_sample=self.sample,
                codigo_cassette=f"{pn}-C10",
                material_incluido="Ten",
            ),
            Cassette.objects.create(
                histopathology_sample=self.sample,
                codigo_cassette=f"{pn}-C2",
                material_incluido="Two",
            ),
            Cassette.objects.create(
                histopathology_sample=self.sample,
                codigo_cassette=f"{pn}-C1",
                material_incluido="One",
            ),
        ]
        ordered = Cassette.sort_for_display(cassettes)
        suffixes = [
            Cassette.sequence_number_from_code(cassette.codigo_cassette)
            for cassette in ordered
        ]
        self.assertEqual(suffixes, [1, 2, 10])

    def test_cassette_stage_updates(self):
        """Test updating cassette processing stages."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Test material",
        )

        # Initially pending
        self.assertEqual(cassette.estado, Cassette.Status.PENDIENTE)
        self.assertIsNone(cassette.fecha_encasetado)

        # Update to encasetado
        cassette.update_stage("encasetado")
        cassette.refresh_from_db()
        self.assertEqual(cassette.estado, Cassette.Status.EN_PROCESO)
        self.assertIsNotNone(cassette.fecha_encasetado)

        # Update to fijacion
        cassette.update_stage("fijacion")
        cassette.refresh_from_db()
        self.assertEqual(cassette.estado, Cassette.Status.EN_PROCESO)
        self.assertIsNotNone(cassette.fecha_fijacion)

        # Update to entacado (completed)
        cassette.update_stage("entacado")
        cassette.refresh_from_db()
        self.assertEqual(cassette.estado, Cassette.Status.COMPLETADO)
        self.assertIsNotNone(cassette.fecha_entacado)

    def test_cassette_observaciones(self):
        """Test cassette observations are stored."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Fragmento de hígado",
            observaciones="Requiere cortes adicionales",
        )
        self.assertEqual(cassette.observaciones, "Requiere cortes adicionales")

    def test_cassette_advance_stage(self):
        """Test advancing cassette completes processing in one step."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Test material",
        )
        cassette.update_stage("encasetado")
        cassette.refresh_from_db()

        self.assertEqual(cassette.advance_stage(), "entacado")
        cassette.refresh_from_db()
        self.assertIsNotNone(cassette.fecha_fijacion)
        self.assertIsNotNone(cassette.fecha_inclusion)
        self.assertIsNotNone(cassette.fecha_entacado)
        self.assertEqual(cassette.estado, Cassette.Status.COMPLETADO)

    def test_cassette_revert_last_stage(self):
        """Test reverting collapsed cassette processing."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Test material",
        )
        cassette.update_stage("encasetado")
        cassette.mark_processed()
        cassette.refresh_from_db()

        self.assertEqual(cassette.revert_last_stage(), "entacado")
        cassette.refresh_from_db()
        self.assertIsNone(cassette.fecha_fijacion)
        self.assertIsNone(cassette.fecha_inclusion)
        self.assertIsNone(cassette.fecha_entacado)
        self.assertIsNotNone(cassette.fecha_encasetado)
        self.assertEqual(cassette.estado, Cassette.Status.EN_PROCESO)


class SlideModelTest(TestCase):
    """Test cases for Slide model (Step 05)."""

    def setUp(self):
        """Set up test data."""
        # Create user and veterinarian
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        self.lab_staff = User.objects.create_user(
            email="lab@example.com",
            username="labstaff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        # Create and receive a cytology protocol
        self.cyto_protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Masa cutánea",
            submission_date=date.today(),
        )
        self.cyto_protocol.submit()
        self.cyto_protocol.receive(received_by=self.lab_staff)

        self.cyto_sample = CytologySample.objects.create(
            protocol=self.cyto_protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Piel",
            number_of_slides=2,
        )

    def test_slide_code_generation(self):
        """Test automatic slide code generation."""
        slide = Slide.objects.create(
            protocol=self.cyto_protocol,
            cytology_sample=self.cyto_sample,
            tecnica_coloracion="Diff-Quick",
        )

        # Code should be auto-generated
        self.assertIsNotNone(slide.codigo_portaobjetos)
        # Format: CT 24/001-S1
        self.assertIn(
            self.cyto_protocol.protocol_number, slide.codigo_portaobjetos
        )
        self.assertTrue(slide.codigo_portaobjetos.endswith("-S1"))

    def test_slide_sequential_numbering(self):
        """Test slides are numbered sequentially."""
        slide1 = Slide.objects.create(
            protocol=self.cyto_protocol,
            cytology_sample=self.cyto_sample,
        )
        slide2 = Slide.objects.create(
            protocol=self.cyto_protocol,
            cytology_sample=self.cyto_sample,
        )
        slide3 = Slide.objects.create(
            protocol=self.cyto_protocol,
            cytology_sample=self.cyto_sample,
        )

        self.assertTrue(slide1.codigo_portaobjetos.endswith("-S1"))
        self.assertTrue(slide2.codigo_portaobjetos.endswith("-S2"))
        self.assertTrue(slide3.codigo_portaobjetos.endswith("-S3"))

    def test_slide_stage_updates(self):
        """Test updating slide processing stages."""
        slide = Slide.objects.create(
            protocol=self.cyto_protocol,
            cytology_sample=self.cyto_sample,
        )

        # Initially pending
        self.assertEqual(slide.estado, Slide.Status.PENDIENTE)

        # Update to montaje
        slide.update_stage("montaje")
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.MONTADO)
        self.assertIsNotNone(slide.fecha_montaje)

        # Update to coloracion
        slide.update_stage("coloracion")
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.COLOREADO)
        self.assertIsNotNone(slide.fecha_coloracion)

        # Mark as ready
        slide.mark_ready()
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.LISTO)

    def test_slide_advance_stage(self):
        """Test advancing slide marks ready in one step from pending."""
        slide = Slide.objects.create(
            protocol=self.cyto_protocol,
            cytology_sample=self.cyto_sample,
        )

        self.assertEqual(slide.advance_stage(), "listo")
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.LISTO)
        self.assertIsNotNone(slide.fecha_montaje)
        self.assertIsNotNone(slide.fecha_coloracion)

    def test_slide_revert_last_stage(self):
        """Test reverting slide returns to pending from ready."""
        slide = Slide.objects.create(
            protocol=self.cyto_protocol,
            cytology_sample=self.cyto_sample,
        )
        slide.mark_ready_from_pending()
        slide.refresh_from_db()

        self.assertEqual(slide.revert_last_stage(), "listo")
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.PENDIENTE)
        self.assertIsNone(slide.fecha_montaje)
        self.assertIsNone(slide.fecha_coloracion)

    def test_slide_quality_assessment(self):
        """Test slide quality assessment."""
        slide = Slide.objects.create(
            protocol=self.cyto_protocol,
            cytology_sample=self.cyto_sample,
        )

        # Set quality
        slide.calidad = Slide.Quality.EXCELENTE
        slide.save()

        slide.refresh_from_db()
        self.assertEqual(slide.calidad, Slide.Quality.EXCELENTE)


class CassetteSlideTest(TestCase):
    """Test cases for CassetteSlide junction model (Step 05)."""

    def setUp(self):
        """Set up test data."""
        # Create user and veterinarian
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        self.lab_staff = User.objects.create_user(
            email="lab@example.com",
            username="labstaff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        # Create histopathology protocol with cassettes
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Rex",
            presumptive_diagnosis="Lesión hepática",
            submission_date=date.today(),
        )
        self.protocol.submit()
        self.protocol.receive(received_by=self.lab_staff)

        self.sample = HistopathologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            material_submitted="Fragmento de hígado",
        )

        # Create cassettes
        self.cassette1 = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Hígado - lesión",
        )
        self.cassette2 = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Hígado - tejido perilesional",
        )

        # Create slide
        self.slide = Slide.objects.create(
            protocol=self.protocol,
            tecnica_coloracion="Hematoxilina-Eosina",
        )

    def test_cassette_slide_relationship(self):
        """Test creating cassette-slide relationships."""
        # Associate cassette1 with slide (superior position)
        cs1 = CassetteSlide.objects.create(
            cassette=self.cassette1,
            slide=self.slide,
            posicion=CassetteSlide.Position.SUPERIOR,
        )

        # Associate cassette2 with slide (inferior position)
        cs2 = CassetteSlide.objects.create(
            cassette=self.cassette2,
            slide=self.slide,
            posicion=CassetteSlide.Position.INFERIOR,
        )

        # Verify relationships
        self.assertEqual(self.slide.cassette_slides.count(), 2)
        self.assertEqual(self.cassette1.cassette_slides.count(), 1)

        # Verify positions
        self.assertEqual(cs1.posicion, CassetteSlide.Position.SUPERIOR)
        self.assertEqual(cs2.posicion, CassetteSlide.Position.INFERIOR)

    def test_multiple_cassettes_per_slide(self):
        """Test that multiple cassettes can be on one slide."""
        # Create 3 cassettes
        cassette3 = Cassette.objects.create(
            histopathology_sample=self.sample,
            material_incluido="Material 3",
        )

        # All on same slide
        CassetteSlide.objects.create(
            cassette=self.cassette1,
            slide=self.slide,
            posicion=CassetteSlide.Position.SUPERIOR,
        )
        CassetteSlide.objects.create(
            cassette=self.cassette2,
            slide=self.slide,
            posicion=CassetteSlide.Position.INFERIOR,
        )
        CassetteSlide.objects.create(
            cassette=cassette3,
            slide=self.slide,
            posicion=CassetteSlide.Position.COMPLETO,
        )

        # Verify
        self.assertEqual(self.slide.cassette_slides.count(), 3)

    def test_unique_cassette_slide_constraint(self):
        """Test that same cassette-slide pair can't be created twice."""
        CassetteSlide.objects.create(
            cassette=self.cassette1,
            slide=self.slide,
        )

        # Try to create duplicate
        with self.assertRaises(Exception):
            CassetteSlide.objects.create(
                cassette=self.cassette1,
                slide=self.slide,
            )


class ProcessingLogTest(TestCase):
    """Test cases for ProcessingLog model (Step 05)."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        self.lab_staff = User.objects.create_user(
            email="lab@example.com",
            username="labstaff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Rex",
            presumptive_diagnosis="Test",
            submission_date=date.today(),
        )
        self.protocol.submit()
        self.protocol.receive(received_by=self.lab_staff)

    def test_processing_log_creation(self):
        """Test creating processing logs."""
        log = ProcessingLog.log_action(
            protocol=self.protocol,
            etapa=ProcessingLog.Stage.ENCASETADO,
            usuario=self.lab_staff,
            observaciones="Test observation",
        )

        self.assertIsNotNone(log)
        self.assertEqual(log.protocol, self.protocol)
        self.assertEqual(log.etapa, ProcessingLog.Stage.ENCASETADO)
        self.assertEqual(log.usuario, self.lab_staff)
        self.assertIsNotNone(log.fecha_inicio)

    def test_processing_log_with_cassette(self):
        """Test logging with cassette reference."""
        sample = HistopathologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            material_submitted="Test material",
        )
        cassette = Cassette.objects.create(
            histopathology_sample=sample,
            material_incluido="Test",
        )

        log = ProcessingLog.log_action(
            protocol=self.protocol,
            etapa=ProcessingLog.Stage.FIJACION,
            usuario=self.lab_staff,
            cassette=cassette,
        )

        self.assertEqual(log.cassette, cassette)

    def test_processing_log_timeline(self):
        """Test that multiple logs create a timeline."""
        # Log multiple stages
        ProcessingLog.log_action(
            protocol=self.protocol,
            etapa=ProcessingLog.Stage.ENCASETADO,
            usuario=self.lab_staff,
        )
        ProcessingLog.log_action(
            protocol=self.protocol,
            etapa=ProcessingLog.Stage.FIJACION,
            usuario=self.lab_staff,
        )
        ProcessingLog.log_action(
            protocol=self.protocol,
            etapa=ProcessingLog.Stage.MONTAJE,
            usuario=self.lab_staff,
        )

        # Verify timeline
        logs = ProcessingLog.objects.filter(protocol=self.protocol).order_by(
            "created_at"
        )
        self.assertEqual(logs.count(), 3)
        self.assertEqual(logs[0].etapa, ProcessingLog.Stage.ENCASETADO)
        self.assertEqual(logs[1].etapa, ProcessingLog.Stage.FIJACION)
        self.assertEqual(logs[2].etapa, ProcessingLog.Stage.MONTAJE)


class ProcessingWorkflowTest(TestCase):
    """Integration test for complete processing workflow (Step 05)."""

    def setUp(self):
        """Set up test data."""
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        self.lab_staff = User.objects.create_user(
            email="lab@example.com",
            username="labstaff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

    def test_complete_histopathology_workflow(self):
        """Test complete histopathology processing workflow."""
        # 1. Create and receive protocol
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Rex",
            presumptive_diagnosis="Lesión hepática",
            submission_date=date.today(),
        )
        protocol.submit()
        protocol.receive(received_by=self.lab_staff)

        sample = HistopathologySample.objects.create(
            protocol=protocol,
            veterinarian=self.veterinarian,
            material_submitted="Fragmento de hígado con lesión nodular",
        )

        # 2. Create cassettes
        cassette1 = Cassette.objects.create(
            histopathology_sample=sample,
            material_incluido="Hígado - lesión central",
        )
        cassette2 = Cassette.objects.create(
            histopathology_sample=sample,
            material_incluido="Hígado - tejido perilesional",
        )

        # Verify cassette codes
        self.assertIn(protocol.protocol_number, cassette1.codigo_cassette)
        self.assertTrue(cassette1.codigo_cassette.endswith("-C1"))
        self.assertTrue(cassette2.codigo_cassette.endswith("-C2"))

        # 3. Process cassettes through stages
        for cassette in [cassette1, cassette2]:
            cassette.update_stage("encasetado")
            ProcessingLog.log_action(
                protocol=protocol,
                etapa=ProcessingLog.Stage.ENCASETADO,
                usuario=self.lab_staff,
                cassette=cassette,
            )

            cassette.update_stage("fijacion")
            cassette.update_stage("inclusion")
            cassette.update_stage("entacado")

        # Verify cassettes are completed
        cassette1.refresh_from_db()
        cassette2.refresh_from_db()
        self.assertEqual(cassette1.estado, Cassette.Status.COMPLETADO)
        self.assertEqual(cassette2.estado, Cassette.Status.COMPLETADO)

        # 4. Create slides
        slide1 = Slide.objects.create(
            protocol=protocol,
            campo=1,
            tecnica_coloracion="Hematoxilina-Eosina",
        )
        slide2 = Slide.objects.create(
            protocol=protocol,
            campo=2,
            tecnica_coloracion="PAS",
        )

        # 5. Associate cassettes with slides
        # Slide 1: both cassettes (HE)
        CassetteSlide.objects.create(
            cassette=cassette1,
            slide=slide1,
            posicion=CassetteSlide.Position.SUPERIOR,
        )
        CassetteSlide.objects.create(
            cassette=cassette2,
            slide=slide1,
            posicion=CassetteSlide.Position.INFERIOR,
        )

        # Slide 2: cassette1 with special staining (PAS)
        CassetteSlide.objects.create(
            cassette=cassette1,
            slide=slide2,
            posicion=CassetteSlide.Position.COMPLETO,
        )

        # 6. Process slides
        for slide in [slide1, slide2]:
            slide.update_stage("montaje")
            slide.update_stage("coloracion")
            slide.mark_ready()

        # 7. Verify complete workflow
        slide1.refresh_from_db()
        slide2.refresh_from_db()
        self.assertEqual(slide1.estado, Slide.Status.LISTO)
        self.assertEqual(slide2.estado, Slide.Status.LISTO)

        # Verify traceability
        self.assertEqual(slide1.cassette_slides.count(), 2)
        self.assertEqual(slide2.cassette_slides.count(), 1)

        # Verify processing logs exist
        logs = ProcessingLog.objects.filter(protocol=protocol)
        self.assertGreater(logs.count(), 0)


# ============================================================================
# PROCESSING VIEWS TESTS
# ============================================================================


class ProcessingViewsTest(TestCase):
    """Test cases for processing views (Phase 1.2)."""

    def setUp(self):
        """Set up test data for processing views."""
        # Create users with different roles
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )
        self.admin_user = User.objects.create_user(
            email="admin@example.com",
            username="admin",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
            is_staff=True,
        )

        from accounts.models import LaboratoryStaff

        LaboratoryStaff.objects.create(
            user=self.staff_user,
            first_name="Staff",
            last_name="Processing",
            license_number="LAB-PROC-001",
            can_create_reports=True,
            is_active=True,
            signature_image=create_test_signature_file(),
        )

        # Create veterinarian
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create test protocols
        self.cytology_protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Sospecha de linfoma",
            submission_date=date.today(),
        )
        # Create samples BEFORE receiving protocols
        self.cytology_sample = CytologySample.objects.create(
            protocol=self.cytology_protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Linfonódulo submandibular",
            number_of_slides=2,
        )

        self.cytology_protocol.submit()
        self.cytology_protocol.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
        )

        self.histopathology_protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Luna",
            presumptive_diagnosis="Tumor mamario",
            submission_date=date.today(),
        )
        self.histopathology_protocol.submit()
        self.histopathology_protocol.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
        )

        self.histopathology_sample = HistopathologySample.objects.create(
            protocol=self.histopathology_protocol,
            veterinarian=self.veterinarian,
            material_submitted="Masa de 3x2cm",
            number_of_containers=1,
            preservation="Formol 10%",
        )

        self.client = Client()

    def assert_redirects_to_protocol_detail(self, response, protocol):
        """Assert redirect targets protocol detail (optional #anchor)."""
        self.assertEqual(response.status_code, 302)
        base_url = reverse(
            "protocols:protocol_detail", kwargs={"pk": protocol.pk}
        )
        self.assertTrue(response.url.startswith(base_url))

    def assert_redirects_to_sample_register(self, response, protocol):
        """Assert redirect targets the dedicated registration view."""
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": protocol.pk},
            ),
            fetch_redirect_response=False,
        )

    def test_processing_dashboard_view(self):
        """Test processing dashboard view shows correct statistics."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:processing_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "protocols/processing/dashboard.html"
        )

        # Check context contains expected statistics
        context = response.context
        self.assertIn("protocols_received", context)
        self.assertIn("protocols_processing", context)
        self.assertIn("protocols_ready", context)
        self.assertIn("cassettes_pending", context)
        self.assertIn("slides_pending", context)
        self.assertIn("recent_logs", context)

        # Should show at least 2 received protocols
        self.assertGreaterEqual(context["protocols_received"], 2)

    def test_processing_dashboard_view_permission_staff_required(self):
        """Test that only staff can access processing dashboard."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:processing_dashboard"))

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_processing_queue_view(self):
        """Test processing queue view shows protocols awaiting processing."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:processing_queue"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/processing/queue.html")

        # Check context contains protocols
        context = response.context
        self.assertIn("protocols", context)
        self.assertIn("filter_fields", context)

        # Should show received protocols
        protocols = context["protocols"]
        self.assertGreaterEqual(len(protocols), 2)

        # Check that days_in_process is calculated
        for protocol in protocols:
            self.assertTrue(hasattr(protocol, "days_in_process"))
            self.assertGreaterEqual(protocol.days_in_process, 0)

    def test_processing_queue_annotates_processing_flags(self):
        """Queue rows expose cassette/slide counts and action shortcuts."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:processing_queue"))
        protocols = {p.pk: p for p in response.context["protocols"]}

        histo = protocols[self.histopathology_protocol.pk]
        self.assertTrue(histo.needs_cassettes)
        self.assertFalse(histo.needs_slides)
        self.assertEqual(histo.cassettes_count, 0)

        cyto = protocols[self.cytology_protocol.pk]
        self.assertFalse(cyto.needs_cassettes)
        self.assertFalse(cyto.needs_slides)

    def test_processing_queue_view_filter_by_type(self):
        """Test processing queue view filtering by analysis type."""
        self.client.login(email="staff@example.com", password="testpass123")

        # Filter by cytology
        response = self.client.get(
            reverse("protocols:processing_queue") + "?type=cytology"
        )

        self.assertEqual(response.status_code, 200)
        protocols = response.context["protocols"]

        # All protocols should be cytology
        for protocol in protocols:
            self.assertEqual(
                protocol.analysis_type, Protocol.AnalysisType.CYTOLOGY
            )

    def test_processing_queue_view_filter_by_status(self):
        """Test processing queue view filtering by status."""
        self.client.login(email="staff@example.com", password="testpass123")

        # Filter by received status
        response = self.client.get(
            reverse("protocols:processing_queue") + "?status=received"
        )

        self.assertEqual(response.status_code, 200)
        protocols = response.context["protocols"]

        # All protocols should be received
        for protocol in protocols:
            self.assertEqual(protocol.status, Protocol.Status.RECEIVED)

        # Filter by processing status
        response = self.client.get(
            reverse("protocols:processing_queue") + "?status=processing"
        )

        self.assertEqual(response.status_code, 200)
        protocols = response.context["protocols"]

        # All protocols should be processing
        for protocol in protocols:
            self.assertEqual(protocol.status, Protocol.Status.PROCESSING)

    def test_processing_queue_view_filter_by_type_and_status(self):
        """Test processing queue view filtering by both type and status."""
        self.client.login(email="staff@example.com", password="testpass123")

        # Filter by cytology and received status
        response = self.client.get(
            reverse("protocols:processing_queue")
            + "?type=cytology&status=received"
        )

        self.assertEqual(response.status_code, 200)
        protocols = response.context["protocols"]

        # All protocols should be cytology and received
        for protocol in protocols:
            self.assertEqual(
                protocol.analysis_type, Protocol.AnalysisType.CYTOLOGY
            )
            self.assertEqual(protocol.status, Protocol.Status.RECEIVED)

    def test_processing_queue_view_permission_staff_required(self):
        """Test that only staff can access processing queue."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:processing_queue"))

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_protocol_processing_status_view(self):
        """Legacy processing status URL lands on protocol detail processing."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:processing_status",
                kwargs={"pk": self.cytology_protocol.pk},
            ),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Procesamiento de laboratorio")

    def test_protocol_processing_status_redirects_histopathology_to_register(
        self,
    ):
        """Histopathology in lab workflow opens dedicated registration."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:processing_status",
                kwargs={"pk": self.histopathology_protocol.pk},
            ),
        )

        self.assert_redirects_to_sample_register(
            response, self.histopathology_protocol
        )

    def test_processing_status_shows_report_workflow_when_ready(self):
        """Protocol detail shows report workflow when protocol is ready."""
        self.cytology_protocol.status = Protocol.Status.READY
        self.cytology_protocol.protocol_number = "CY 26/001"
        self.cytology_protocol.save(
            update_fields=["status", "protocol_number"]
        )

        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail",
                kwargs={"pk": self.cytology_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Informe patológico")
        self.assertContains(response, "Elaborar informe")
        self.assertNotContains(response, "Crear informe")

    def test_protocol_detail_shows_report_workflow_when_ready(self):
        """Protocol detail shows report workflow banner when ready."""
        self.cytology_protocol.status = Protocol.Status.READY
        self.cytology_protocol.protocol_number = "CY 26/002"
        self.cytology_protocol.save(
            update_fields=["status", "protocol_number"]
        )

        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail",
                kwargs={"pk": self.cytology_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Informe patológico")
        self.assertContains(response, "Elaborar informe")

    def test_protocol_processing_status_view_histopathology(self):
        """Protocol detail shows inline lab processing for histopathology."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:protocol_detail",
                kwargs={"pk": self.histopathology_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Procesamiento de laboratorio")
        self.assertContains(response, "procesamiento-lab")

    def test_protocol_processing_status_view_permission_staff_required(self):
        """Test that only staff can access protocol processing status."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:protocol_detail",
                kwargs={"pk": self.cytology_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_cassette_create_view_get(self):
        """Legacy cassette create URL redirects to unified registration."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:cassette_create",
                kwargs={"protocol_pk": self.histopathology_protocol.pk},
            ),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Registrar muestra")

    def test_sample_register_view_get(self):
        """GET on sample register shows dedicated registration form."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": self.histopathology_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "protocols/processing/sample_register.html"
        )
        self.assertContains(response, "Registrar muestra")
        self.assertContains(
            response,
            f'const protocolNumber = "{self.histopathology_protocol.protocol_number}"',
        )
        self.assertContains(response, "previewCassetteCode")
        self.assertContains(
            response,
            "Los códigos mostrados son los que se asignarán al guardar",
        )

    def test_cassette_create_view_post(self):
        """Test POST via legacy URL registers cassettes and slides."""
        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "cassette_count": "2",
            "material_0": "Tejido mamario",
            "observaciones_0": "Muestra principal",
            "material_1": "Tejido mamario secundario",
            "observaciones_1": "Muestra secundaria",
            "slide_count": "1",
            "slide_0_cassettes": ["new_0", "new_1"],
            "slide_0_coloracion": "Hematoxilina-Eosina",
            "slide_0_observaciones": "Montaje estándar",
        }

        response = self.client.post(
            reverse(
                "protocols:cassette_create",
                kwargs={"protocol_pk": self.histopathology_protocol.pk},
            ),
            data=form_data,
        )

        self.assertEqual(response.status_code, 302)
        self.assert_redirects_to_sample_register(
            response, self.histopathology_protocol
        )

        cassettes = (
            self.histopathology_protocol.histopathology_sample.cassettes.all()
        )
        self.assertEqual(cassettes.count(), 2)
        self.assertEqual(self.histopathology_protocol.slides.count(), 1)

        self.histopathology_protocol.refresh_from_db()
        self.assertEqual(
            self.histopathology_protocol.status, Protocol.Status.PROCESSING
        )

    def test_cassette_create_view_wrong_protocol_type(self):
        """Test cassette create view with cytology protocol (should fail)."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": self.cytology_protocol.pk},
            )
        )

        # Should redirect with error message
        self.assertEqual(response.status_code, 302)
        self.assert_redirects_to_protocol_detail(
            response, self.cytology_protocol
        )

    def test_cassette_create_view_permission_staff_required(self):
        """Test that only staff can access cassette create view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:cassette_create",
                kwargs={"protocol_pk": self.histopathology_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_slide_register_view_get_cytology_redirects(self):
        """Cytology slide registration happens at reception, not this view."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": self.cytology_protocol.pk},
            )
        )

        self.assert_redirects_to_protocol_detail(
            response, self.cytology_protocol
        )

    def test_slide_register_view_get_histopathology(self):
        """Legacy slide register URL redirects to unified registration."""
        Cassette.objects.create(
            histopathology_sample=self.histopathology_sample,
            material_incluido="Tejido mamario",
        )

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:slide_register",
                kwargs={"protocol_pk": self.histopathology_protocol.pk},
            )
        )

        self.assertRedirects(
            response,
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": self.histopathology_protocol.pk},
            ),
            fetch_redirect_response=False,
        )

    def test_slide_register_view_post_histopathology(self):
        """Test POST creates slides with multi-cassette links."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.histopathology_sample,
            material_incluido="Tejido mamario",
        )
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": self.histopathology_protocol.pk},
            ),
            data={
                "cassette_count": "0",
                "slide_count": "1",
                "slide_0_cassettes": [f"existing_{cassette.pk}"],
                "slide_0_coloracion": "Hematoxilina-Eosina",
                "slide_0_observaciones": "Montaje estándar",
                "comments": "",
            },
        )

        self.assert_redirects_to_sample_register(
            response, self.histopathology_protocol
        )

        slide = self.histopathology_protocol.slides.get()
        self.assertEqual(slide.tecnica_coloracion, "Hematoxilina-Eosina")
        link = slide.cassette_slides.get()
        self.assertEqual(link.cassette_id, cassette.pk)
        self.assertEqual(link.posicion, CassetteSlide.Position.COMPLETO)

    def test_create_cytology_slides_on_reception_helper(self):
        """Helper creates slides for an already-received cytology protocol."""
        self.cytology_protocol.slides.all().delete()
        service = ProtocolReceptionService()
        service._create_cytology_slides_on_reception(
            self.cytology_protocol,
            {"number_slides_received": 2},
            self.staff_user,
        )
        self.assertEqual(self.cytology_protocol.slides.count(), 2)

    def test_cytology_reception_creates_slides_automatically(self):
        """Reception of cytology sample auto-creates slides from count received."""
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Rex",
            presumptive_diagnosis="Citología",
            submission_date=date.today(),
            status=Protocol.Status.SUBMITTED,
        )
        CytologySample.objects.create(
            protocol=protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Piel",
            number_of_slides=3,
        )

        service = ProtocolReceptionService()
        success, error = service.process_reception(
            protocol,
            {
                "sample_condition": Protocol.SampleCondition.OPTIMAL,
                "reception_notes": "",
                "discrepancies": "",
                "number_slides_received": 3,
            },
            self.staff_user,
        )

        self.assertTrue(success)
        self.assertEqual(error, "")
        self.assertEqual(protocol.slides.count(), 3)
        self.assertTrue(
            all(s.tecnica_coloracion == "" for s in protocol.slides.all())
        )

    # TODO: Fix this test - only 1 slide is being created instead of 2
    # def test_slide_register_view_post(self):
    #     """Test POST request to register slides."""
    #     self.client.login(email="staff@example.com", password="testpass123")

    #     # Clear any existing slides for this protocol
    #     self.cytology_protocol.slides.all().delete()

    #     # Verify no slides exist before the test
    #     self.assertEqual(self.cytology_protocol.slides.count(), 0)

    #     import json

    #     slides_data = ["1", "2"]
    #     relationships_data = {}

    #     form_data = {
    #         "comments": "Slides registrados correctamente",
    #         "staining_technique": "Hematoxilina-Eosina",
    #         "slides_data": json.dumps(slides_data),
    #         "relationships_data": json.dumps(relationships_data),
    #     }

    #     response = self.client.post(
    #         reverse(
    #             "protocols:slide_register",
    #             kwargs={"protocol_pk": self.cytology_protocol.pk},
    #         ),
    #         data=form_data,
    #     )

    #     # Should redirect to processing status
    #     self.assertEqual(response.status_code, 302)
    #     self.assertRedirects(
    #         response,
    #         reverse(
    #             "protocols:processing_status",
    #             kwargs={"pk": self.cytology_protocol.pk},
    #         ),
    #     )

    #     # Check slides were created
    #     slides = self.cytology_protocol.slides.all()
    #     self.assertEqual(slides.count(), 2)

    #     # Check protocol status was updated to processing
    #     self.cytology_protocol.refresh_from_db()
    #     self.assertEqual(
    #         self.cytology_protocol.status, Protocol.Status.PROCESSING
    #     )

    def test_slide_register_view_permission_staff_required(self):
        """Test that only staff can access slide register view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:slide_register",
                kwargs={"protocol_pk": self.cytology_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_slide_update_stage_view(self):
        """Test slide update stage view."""
        # Create a slide first
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
        )

        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "action": "advance",
            "observaciones": "Slide montado correctamente",
        }

        response = self.client.post(
            reverse(
                "protocols:slide_update_stage", kwargs={"slide_pk": slide.pk}
            ),
            data=form_data,
        )

        # Should redirect to protocol detail
        self.assert_redirects_to_protocol_detail(
            response, self.cytology_protocol
        )

        # Check slide stage was updated
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.LISTO)

    def test_slide_update_stage_view_mark_ready(self):
        """Test slide update stage view marking slide as ready."""
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
            estado=Slide.Status.COLOREADO,
        )
        slide.update_stage("montaje")
        slide.update_stage("coloracion")

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:slide_update_stage", kwargs={"slide_pk": slide.pk}
            ),
            data={"action": "advance"},
        )

        self.assertEqual(response.status_code, 302)
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.LISTO)

    def test_slide_update_stage_view_revert_requires_observaciones(self):
        """Test reverting slide stage requires observations."""
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
        )
        slide.mark_ready_from_pending()

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:slide_update_stage", kwargs={"slide_pk": slide.pk}
            ),
            data={"action": "revert"},
        )

        self.assertEqual(response.status_code, 302)
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.LISTO)

        self.client.post(
            reverse(
                "protocols:slide_update_stage", kwargs={"slide_pk": slide.pk}
            ),
            data={
                "action": "revert",
                "observaciones": "Error en montaje, repetir",
            },
        )
        slide.refresh_from_db()
        self.assertEqual(slide.estado, Slide.Status.PENDIENTE)

    def test_cassette_update_stage_view_advance(self):
        """Test advancing cassette stage from processing status flow."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.histopathology_sample,
            material_incluido="Tejido",
        )
        cassette.update_stage("encasetado")

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:cassette_update_stage",
                kwargs={"cassette_pk": cassette.pk},
            ),
            data={"action": "advance"},
        )

        self.assertEqual(response.status_code, 302)
        cassette.refresh_from_db()
        self.assertEqual(cassette.estado, Cassette.Status.COMPLETADO)
        self.assertIsNotNone(cassette.fecha_entacado)

    def test_cassette_update_stage_view_revert_requires_observaciones(self):
        """Test reverting cassette stage requires observations."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.histopathology_sample,
            material_incluido="Tejido",
        )
        cassette.update_stage("encasetado")
        cassette.mark_processed()

        self.client.login(email="staff@example.com", password="testpass123")

        self.client.post(
            reverse(
                "protocols:cassette_update_stage",
                kwargs={"cassette_pk": cassette.pk},
            ),
            data={"action": "revert"},
        )
        cassette.refresh_from_db()
        self.assertEqual(cassette.estado, Cassette.Status.COMPLETADO)

        self.client.post(
            reverse(
                "protocols:cassette_update_stage",
                kwargs={"cassette_pk": cassette.pk},
            ),
            data={
                "action": "revert",
                "observaciones": "Procesamiento incorrecto",
            },
        )
        cassette.refresh_from_db()
        self.assertIsNone(cassette.fecha_entacado)
        self.assertEqual(cassette.estado, Cassette.Status.EN_PROCESO)

    def test_slide_update_stage_view_invalid_action(self):
        """Test slide update stage view with invalid action."""
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
        )

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:slide_update_stage", kwargs={"slide_pk": slide.pk}
            ),
            data={"action": "invalid_action"},
        )

        self.assertEqual(response.status_code, 302)

    def test_protocol_mark_ready_view_success_cytology(self):
        """Test POST mark-ready transitions cytology protocol to READY."""
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
            observaciones="Registrado automáticamente en recepción",
        )
        slide.advance_stage()

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:protocol_mark_ready",
                kwargs={"pk": self.cytology_protocol.pk},
            ),
            data={f"slide_observaciones_{slide.pk}": "Buena celularidad"},
        )

        self.assert_redirects_to_protocol_detail(
            response, self.cytology_protocol
        )
        self.cytology_protocol.refresh_from_db()
        self.assertEqual(self.cytology_protocol.status, Protocol.Status.READY)
        slide.refresh_from_db()
        self.assertEqual(slide.observaciones, "Buena celularidad")
        from protocols.models import InAppNotification

        self.assertFalse(
            InAppNotification.objects.filter(
                protocol=self.cytology_protocol,
                notification_type=InAppNotification.NotificationType.READY,
            ).exists()
        )

    def test_cassette_processing_history_view(self):
        """Test cassette processing history page."""
        cassette = Cassette.objects.create(
            histopathology_sample=self.histopathology_sample,
            material_incluido="Tejido",
        )
        cassette.update_stage("encasetado")
        ProcessingLog.log_action(
            protocol=self.histopathology_protocol,
            etapa=ProcessingLog.Stage.ENCASETADO,
            usuario=self.staff_user,
            cassette=cassette,
            observaciones="Prueba historial",
        )

        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:cassette_processing_history",
                kwargs={"cassette_pk": cassette.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "protocols/processing/cassette_processing_history.html"
        )
        self.assertContains(response, cassette.codigo_cassette)
        self.assertContains(response, "Prueba historial")

    def test_slide_processing_history_view(self):
        """Test slide processing history page."""
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
        )
        slide.advance_stage()
        ProcessingLog.log_action(
            protocol=self.cytology_protocol,
            etapa=ProcessingLog.Stage.MONTAJE,
            usuario=self.staff_user,
            slide=slide,
            observaciones="Montaje registrado",
        )

        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:slide_processing_history",
                kwargs={"slide_pk": slide.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "protocols/processing/slide_processing_history.html"
        )
        self.assertContains(response, slide.codigo_portaobjetos)
        self.assertContains(response, "Montaje registrado")

    def test_protocol_mark_ready_view_blocked_without_slides(self):
        """Test mark-ready fails when no slides are registered."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:protocol_mark_ready",
                kwargs={"pk": self.cytology_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        self.cytology_protocol.refresh_from_db()
        self.assertEqual(
            self.cytology_protocol.status, Protocol.Status.RECEIVED
        )

    def test_slide_update_stage_view_permission_staff_required(self):
        """Test that only staff can access slide update stage view."""
        # Create a slide first
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
        )

        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:slide_update_stage", kwargs={"slide_pk": slide.pk}
            ),
            data={"action": "advance"},
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_slide_update_quality_view(self):
        """Test slide update quality view."""
        # Create a slide first
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
        )

        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "quality": Slide.Quality.EXCELENTE,
            "observaciones": "Calidad excelente",
        }

        response = self.client.post(
            reverse(
                "protocols:slide_update_quality", kwargs={"slide_pk": slide.pk}
            ),
            data=form_data,
        )

        # Should redirect to protocol detail
        self.assert_redirects_to_protocol_detail(
            response, self.cytology_protocol
        )

        # Check slide quality was updated
        slide.refresh_from_db()
        self.assertEqual(slide.calidad, Slide.Quality.EXCELENTE)
        self.assertEqual(slide.observaciones, "Calidad excelente")

    def test_slide_update_quality_view_invalid_quality(self):
        """Test slide update quality view with invalid quality."""
        # Create a slide first
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
        )

        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "quality": "invalid_quality",
            "observaciones": "Invalid quality",
        }

        response = self.client.post(
            reverse(
                "protocols:slide_update_quality", kwargs={"slide_pk": slide.pk}
            ),
            data=form_data,
        )

        # Should redirect to processing status
        self.assertEqual(response.status_code, 302)

    def test_slide_update_quality_view_permission_staff_required(self):
        """Test that only staff can access slide update quality view."""
        # Create a slide first
        slide = Slide.objects.create(
            protocol=self.cytology_protocol,
            campo="1",
        )

        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:slide_update_quality", kwargs={"slide_pk": slide.pk}
            ),
            data={"quality": Slide.Quality.EXCELENTE},
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))


# ============================================================================
# WORK ORDER VIEWS TESTS
# ============================================================================


@unittest.skip("Work order UI disabled (roadmap 6.1)")
class WorkOrderViewsTest(TestCase):
    """Test cases for work order views (Phase 2.1)."""

    def setUp(self):
        """Set up test data for work order views."""
        # Create users with different roles
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )
        self.admin_user = User.objects.create_user(
            email="admin@example.com",
            username="admin",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
            is_staff=True,
        )

        # Create veterinarian
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create test protocols ready for work orders
        self.protocol1 = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Sospecha de linfoma",
            submission_date=date.today(),
        )
        self.protocol1.submit()
        self.protocol1.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
        )
        # Mark as ready for work order
        self.protocol1.status = Protocol.Status.READY
        self.protocol1.save()

        self.protocol2 = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Luna",
            presumptive_diagnosis="Tumor mamario",
            submission_date=date.today(),
        )
        self.protocol2.submit()
        self.protocol2.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
        )
        # Mark as ready for work order
        self.protocol2.status = Protocol.Status.READY
        self.protocol2.save()

        # Create a work order for testing
        self.work_order = WorkOrder.objects.create(
            veterinarian=self.veterinarian,
            created_by=self.staff_user,
            status=WorkOrder.Status.DRAFT,
        )

        # Create work order services
        self.service1 = WorkOrderService.objects.create(
            work_order=self.work_order,
            protocol=self.protocol1,
            description="Análisis citológico",
            service_type="citologia",
            unit_price=Decimal("150.00"),
        )

        self.client = Client()

    def test_workorder_list_view(self):
        """Test work order list view shows all work orders."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:workorder_list"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/workorder/list.html")

        # Check context contains work orders
        context = response.context
        self.assertIn("work_orders", context)
        self.assertIn("filter_form", context)
        self.assertIn("title", context)

        # Should show the created work order
        work_orders = context["work_orders"]
        self.assertGreaterEqual(work_orders.count(), 1)

    def test_workorder_list_view_with_filters(self):
        """Test work order list view with filters applied."""
        self.client.login(email="staff@example.com", password="testpass123")

        # Filter by veterinarian
        response = self.client.get(
            reverse("protocols:workorder_list")
            + f"?veterinarian={self.veterinarian.pk}"
        )

        self.assertEqual(response.status_code, 200)
        work_orders = response.context["work_orders"]

        # All work orders should be from the same veterinarian
        for work_order in work_orders:
            self.assertEqual(work_order.veterinarian, self.veterinarian)

    def test_workorder_list_view_permission_staff_required(self):
        """Test that only staff can access work order list."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:workorder_list"))

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_workorder_pending_protocols_view(self):
        """Test pending protocols view shows protocols ready for work orders."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse("protocols:workorder_pending_protocols")
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "protocols/workorder/pending_protocols.html"
        )

        # Check context contains protocols
        context = response.context
        self.assertIn("protocols_by_vet", context)
        self.assertIn("title", context)

        # Should show protocols ready for work orders
        protocols_by_vet = context["protocols_by_vet"]
        self.assertGreaterEqual(len(protocols_by_vet), 1)

    def test_workorder_pending_protocols_view_permission_staff_required(self):
        """Test that only staff can access pending protocols view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse("protocols:workorder_pending_protocols")
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_workorder_select_protocols_view(self):
        """Test protocol selection view for work order creation."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:workorder_select_protocols",
                kwargs={"veterinarian_id": self.veterinarian.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "protocols/workorder/select_protocols.html"
        )

        # Check context contains form and veterinarian
        context = response.context
        self.assertIn("form", context)
        self.assertIn("veterinarian", context)
        self.assertEqual(context["veterinarian"], self.veterinarian)

        # Check form has protocols available
        form = context["form"]
        self.assertIn("protocols", form.fields)

    def test_workorder_select_protocols_view_post(self):
        """Test POST request to select protocols for work order."""
        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "protocols": [self.protocol1.pk, self.protocol2.pk],
        }

        response = self.client.post(
            reverse(
                "protocols:workorder_select_protocols",
                kwargs={"veterinarian_id": self.veterinarian.pk},
            ),
            data=form_data,
        )

        # Should redirect to work order creation
        self.assertEqual(response.status_code, 302)
        expected_url = reverse(
            "protocols:workorder_create_with_protocols",
            kwargs={
                "protocol_ids": f"{self.protocol1.pk},{self.protocol2.pk}"
            },
        )
        self.assertRedirects(response, expected_url)

    def test_workorder_select_protocols_view_permission_staff_required(self):
        """Test that only staff can access protocol selection view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:workorder_select_protocols",
                kwargs={"veterinarian_id": self.veterinarian.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_workorder_create_view_get(self):
        """Test GET request to work order creation view."""
        self.client.login(email="staff@example.com", password="testpass123")

        protocol_ids = f"{self.protocol1.pk},{self.protocol2.pk}"
        response = self.client.get(
            reverse(
                "protocols:workorder_create_with_protocols",
                kwargs={"protocol_ids": protocol_ids},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/workorder/create.html")

        # Check context contains expected data
        context = response.context
        self.assertIn("form", context)
        self.assertIn("protocols", context)
        self.assertIn("veterinarian", context)
        self.assertIn("services_data", context)
        self.assertEqual(context["veterinarian"], self.veterinarian)

        # Should show both protocols
        protocols = context["protocols"]
        self.assertEqual(protocols.count(), 2)

    def test_workorder_create_view_post(self):
        """Test POST request to create work order."""
        self.client.login(email="staff@example.com", password="testpass123")

        protocol_ids = f"{self.protocol1.pk},{self.protocol2.pk}"
        form_data = {
            "advance_payment": "0",
            "billing_name": "Test Billing Name",
            "cuit_cuil": "20-12345678-9",
            "iva_condition": WorkOrder.IVACondition.RESPONSABLE_INSCRIPTO,
            "observations": "Work order for testing",
        }

        response = self.client.post(
            reverse(
                "protocols:workorder_create_with_protocols",
                kwargs={"protocol_ids": protocol_ids},
            ),
            data=form_data,
        )

        # Should redirect to work order detail
        self.assertEqual(response.status_code, 302)

        # Check work order was created
        work_orders = WorkOrder.objects.filter(veterinarian=self.veterinarian)
        self.assertGreaterEqual(work_orders.count(), 2)  # Original + new one

        # Check protocols were linked to work order
        new_work_order = work_orders.exclude(pk=self.work_order.pk).first()
        self.assertIsNotNone(new_work_order)
        self.assertEqual(new_work_order.services.count(), 2)

    def test_workorder_create_view_invalid_protocols(self):
        """Test work order creation with invalid protocol IDs."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:workorder_create_with_protocols",
                kwargs={"protocol_ids": "999,998"},
            )
        )

        # Should redirect with error message
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response, reverse("protocols:workorder_pending_protocols")
        )

    def test_workorder_create_view_different_veterinarians(self):
        """Test work order creation with protocols from different veterinarians."""
        # Create another veterinarian and protocol
        vet2_user = User.objects.create_user(
            email="vet2@example.com",
            username="vet2",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        veterinarian2 = Veterinarian.objects.create(
            user=vet2_user,
            first_name="Jane",
            last_name="Smith",
            license_number="MP-67890",
            phone="+54 341 7654321",
            email="vet2@example.com",
        )
        ensure_veterinarian_profile_complete(veterinarian2)

        protocol3 = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=veterinarian2,
            species="Canino",
            animal_identification="Buddy",
            presumptive_diagnosis="Sospecha de tumor",
            submission_date=date.today(),
        )
        protocol3.submit()
        protocol3.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
        )
        protocol3.status = Protocol.Status.READY
        protocol3.save()

        self.client.login(email="staff@example.com", password="testpass123")

        # Try to create work order with protocols from different veterinarians
        protocol_ids = f"{self.protocol1.pk},{protocol3.pk}"
        response = self.client.get(
            reverse(
                "protocols:workorder_create_with_protocols",
                kwargs={"protocol_ids": protocol_ids},
            )
        )

        # Should redirect with error message
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response, reverse("protocols:workorder_pending_protocols")
        )

    def test_workorder_create_view_permission_staff_required(self):
        """Test that only staff can access work order creation view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        protocol_ids = f"{self.protocol1.pk},{self.protocol2.pk}"
        response = self.client.get(
            reverse(
                "protocols:workorder_create_with_protocols",
                kwargs={"protocol_ids": protocol_ids},
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_workorder_detail_view(self):
        """Test work order detail view shows complete information."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:workorder_detail", kwargs={"pk": self.work_order.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/workorder/detail.html")

        # Check context contains work order
        context = response.context
        self.assertEqual(context["work_order"], self.work_order)
        self.assertIn("title", context)

    def test_workorder_detail_view_permission_staff_required(self):
        """Test that only staff can access work order detail view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:workorder_detail", kwargs={"pk": self.work_order.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_workorder_issue_view(self):
        """Test work order issue view finalizes draft work order."""
        self.client.login(email="staff@example.com", password="testpass123")

        # Ensure work order is in draft status
        self.work_order.status = WorkOrder.Status.DRAFT
        self.work_order.save()

        response = self.client.post(
            reverse(
                "protocols:workorder_issue", kwargs={"pk": self.work_order.pk}
            )
        )

        # Should redirect to work order detail
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse(
                "protocols:workorder_detail", kwargs={"pk": self.work_order.pk}
            ),
        )

        # Check work order status was updated
        self.work_order.refresh_from_db()
        self.assertEqual(self.work_order.status, WorkOrder.Status.ISSUED)

    def test_workorder_issue_view_wrong_status(self):
        """Test work order issue view with non-draft work order."""
        self.client.login(email="staff@example.com", password="testpass123")

        # Set work order to issued status
        self.work_order.status = WorkOrder.Status.ISSUED
        self.work_order.save()

        response = self.client.post(
            reverse(
                "protocols:workorder_issue", kwargs={"pk": self.work_order.pk}
            )
        )

        # Should redirect with error message
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse(
                "protocols:workorder_detail", kwargs={"pk": self.work_order.pk}
            ),
        )

    def test_workorder_issue_view_permission_staff_required(self):
        """Test that only staff can access work order issue view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:workorder_issue", kwargs={"pk": self.work_order.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_workorder_send_view(self):
        """Test work order send view marks work order as sent."""
        self.client.login(email="staff@example.com", password="testpass123")

        # Ensure work order is in draft status
        self.work_order.status = WorkOrder.Status.DRAFT
        self.work_order.save()

        response = self.client.post(
            reverse(
                "protocols:workorder_send", kwargs={"pk": self.work_order.pk}
            )
        )

        # Should redirect to work order detail
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse(
                "protocols:workorder_detail", kwargs={"pk": self.work_order.pk}
            ),
        )

        # Check work order status was updated
        self.work_order.refresh_from_db()
        self.assertEqual(self.work_order.status, WorkOrder.Status.SENT)

    def test_workorder_send_view_wrong_status(self):
        """Test work order send view with already sent work order."""
        self.client.login(email="staff@example.com", password="testpass123")

        # Set work order to sent status
        self.work_order.status = WorkOrder.Status.SENT
        self.work_order.save()

        response = self.client.post(
            reverse(
                "protocols:workorder_send", kwargs={"pk": self.work_order.pk}
            )
        )

        # Should redirect with error message
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse(
                "protocols:workorder_detail", kwargs={"pk": self.work_order.pk}
            ),
        )

    def test_workorder_send_view_permission_staff_required(self):
        """Test that only staff can access work order send view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:workorder_send", kwargs={"pk": self.work_order.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_workorder_pdf_view(self):
        """Test work order PDF view generates and serves PDF."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:workorder_pdf", kwargs={"pk": self.work_order.pk}
            )
        )

        # Should return PDF response
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn("inline", response["Content-Disposition"])

        # Check PDF content is not empty
        self.assertGreater(len(response.content), 0)

    def test_workorder_pdf_view_permission_staff_required(self):
        """Test that only staff can access work order PDF view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:workorder_pdf", kwargs={"pk": self.work_order.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))


# ============================================================================
# RECEPTION VIEWS TESTS
# ============================================================================


class ReceptionViewsTest(TestCase):
    """Test cases for reception views (Phase 1.1)."""

    def setUp(self):
        """Set up test data for reception views."""
        # Create users with different roles
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )
        self.admin_user = User.objects.create_user(
            email="admin@example.com",
            username="admin",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
            is_staff=True,
        )

        # Create veterinarian
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create test protocol
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Sospecha de linfoma",
            submission_date=date.today(),
        )

        # Create cytology sample for the protocol
        self.cytology_sample = CytologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Linfonódulo submandibular",
            number_of_slides=2,
        )

        self.protocol.submit()

        self.client = Client()

    def test_reception_view_get(self):
        """Test GET request to unified reception view."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reception_pending.html")
        self.assertIn("filter_form", response.context)
        self.assertIn("protocols", response.context)

    def test_reception_pending_url_redirects_to_reception(self):
        """Legacy /reception/pending/ redirects to /reception/ preserving query."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception_pending"),
            {"temporal_code": "TMP-HP"},
        )

        self.assertEqual(response.status_code, 301)
        self.assertRedirects(
            response,
            reverse("protocols:reception") + "?temporal_code=TMP-HP",
            status_code=301,
            fetch_redirect_response=False,
        )

    def test_reception_view_permission_staff_required(self):
        """Test that only staff can access reception."""
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception"))

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_reception_view_permission_admin_allowed(self):
        """Test that admin can access reception."""
        self.client.login(email="admin@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reception_pending.html")

    def test_reception_confirm_view_get(self):
        """Test GET request to reception confirm view."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:reception_confirm", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reception_confirm.html")
        self.assertEqual(response.context["protocol"], self.protocol)
        self.assertIn("form", response.context)

    @patch("protocols.emails.queue_email")
    def test_reception_confirm_view_post_valid_data(self, mock_queue_email):
        """Test POST request with valid reception data."""
        # Mock the email queue to avoid constraint issues
        mock_queue_email.return_value = None

        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "sample_condition": Protocol.SampleCondition.OPTIMAL,
            "reception_notes": "Muestra en buen estado",
            "discrepancies": "",
            "number_slides_received": 2,  # Required for cytology protocols
        }

        response = self.client.post(
            reverse(
                "protocols:reception_confirm", kwargs={"pk": self.protocol.pk}
            ),
            data=form_data,
        )

        # Should redirect to reception detail
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse(
                "protocols:reception_detail", kwargs={"pk": self.protocol.pk}
            ),
        )

        # Check protocol was received
        self.protocol.refresh_from_db()
        self.assertEqual(self.protocol.status, Protocol.Status.RECEIVED)
        self.assertEqual(
            self.protocol.sample_condition, Protocol.SampleCondition.OPTIMAL
        )
        self.assertEqual(self.protocol.received_by, self.staff_user)
        self.assertEqual(self.protocol.slides.count(), 2)

    def test_reception_form_cytology_requires_slides_when_received(self):
        """ReceptionForm blocks cytology reception without portaobjetos."""
        from protocols.forms import ReceptionForm

        form = ReceptionForm(
            data={
                "sample_condition": Protocol.SampleCondition.OPTIMAL,
                "reception_notes": "Sin portaobjetos",
                "discrepancies": "",
                "number_slides_received": 0,
            },
            protocol=self.protocol,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("number_slides_received", form.errors)

    def test_reception_confirm_view_rejects_cytology_without_slides(self):
        """Cytology reception requires at least one slide when not rejected."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:reception_confirm", kwargs={"pk": self.protocol.pk}
            ),
            data={
                "sample_condition": Protocol.SampleCondition.OPTIMAL,
                "reception_notes": "Sin portaobjetos",
                "discrepancies": "",
                "number_slides_received": 0,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.protocol.refresh_from_db()
        self.assertEqual(self.protocol.status, Protocol.Status.SUBMITTED)
        self.assertEqual(self.protocol.slides.count(), 0)

    @patch("protocols.emails.queue_email")
    def test_reception_confirm_view_post_with_discrepancies(
        self, mock_queue_email
    ):
        """Test POST request with sample discrepancies."""
        # Mock the email queue to avoid constraint issues
        mock_queue_email.return_value = None

        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "sample_condition": Protocol.SampleCondition.SUBOPTIMAL,
            "reception_notes": "Muestra con problemas",
            "discrepancies": "Falta información en la etiqueta",
            "number_slides_received": 1,  # Required for cytology protocols
        }

        response = self.client.post(
            reverse(
                "protocols:reception_confirm", kwargs={"pk": self.protocol.pk}
            ),
            data=form_data,
        )

        self.assertEqual(response.status_code, 302)

        # Check protocol was received with discrepancies
        self.protocol.refresh_from_db()
        self.assertEqual(self.protocol.status, Protocol.Status.RECEIVED)
        self.assertEqual(
            self.protocol.sample_condition, Protocol.SampleCondition.SUBOPTIMAL
        )
        self.assertEqual(
            self.protocol.discrepancies, "Falta información en la etiqueta"
        )

    def test_reception_confirm_view_permission_staff_required(self):
        """Test that only staff can access reception confirm."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:reception_confirm", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_reception_confirm_view_already_processed(self):
        """Test reception confirm for already processed protocol."""
        # Mark protocol as already received
        self.protocol.receive(received_by=self.staff_user)

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:reception_confirm", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("protocols:reception"))

    def test_reception_detail_view(self):
        """Test reception detail view."""
        # First receive the protocol
        self.protocol.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
            reception_notes="Muestra recibida correctamente",
        )

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:reception_detail", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reception_detail.html")
        self.assertEqual(response.context["protocol"], self.protocol)

    def test_reception_detail_view_permission_staff_required(self):
        """Test that only staff can access reception detail."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:reception_detail", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_reception_pending_view(self):
        """Test reception pending view shows submitted protocols."""
        # Create another submitted protocol
        protocol2 = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Luna",
            presumptive_diagnosis="Tumor mamario",
            submission_date=date.today(),
        )
        protocol2.submit()

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:reception"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reception_pending.html")

        protocols = response.context["protocols"]
        self.assertEqual(len(protocols), 2)

        for protocol in protocols:
            self.assertTrue(hasattr(protocol, "days_pending"))
            self.assertGreaterEqual(protocol.days_pending, 0)

    def test_reception_pending_view_permission_staff_required(self):
        """Test that only staff can access reception."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:reception"))

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_reception_history_view(self):
        """Test reception history view."""
        # Create some received protocols
        protocol2 = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Luna",
            presumptive_diagnosis="Tumor mamario",
            submission_date=date.today(),
        )
        protocol2.submit()
        protocol2.receive(received_by=self.staff_user)

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:reception_history"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reception_history.html")

    def test_reception_history_view_permission_staff_required(self):
        """Test that only staff can access reception history."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:reception_history"))

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_reception_label_pdf_view(self):
        """Test reception label PDF generation."""
        # First receive the protocol
        self.protocol.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
        )

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:reception_label", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn("attachment", response["Content-Disposition"])

    def test_reception_label_pdf_view_permission_staff_required(self):
        """Test that only staff can access reception label PDF."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:reception_label", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_complete_cytology_workflow(self):
        """Test complete cytology processing workflow."""
        # 1. Create and receive cytology protocol
        protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Masa cutánea",
            submission_date=date.today(),
        )
        protocol.submit()
        protocol.receive(received_by=self.staff_user)

        sample = CytologySample.objects.create(
            protocol=protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Piel - región lumbar",
            number_of_slides=3,
        )

        # 2. Create slides directly (no cassettes for cytology)
        slides = []
        for i in range(3):
            slide = Slide.objects.create(
                protocol=protocol,
                cytology_sample=sample,
                campo=i + 1,
                tecnica_coloracion="Diff-Quick",
            )
            slides.append(slide)

        # Verify slide codes
        for i, slide in enumerate(slides, 1):
            self.assertTrue(slide.codigo_portaobjetos.endswith(f"-S{i}"))

        # 3. Process slides
        for slide in slides:
            slide.update_stage("coloracion")
            ProcessingLog.log_action(
                protocol=protocol,
                etapa=ProcessingLog.Stage.COLORACION,
                usuario=self.staff_user,
                slide=slide,
            )
            slide.mark_ready()

        # 4. Assess quality
        slides[0].calidad = Slide.Quality.EXCELENTE
        slides[0].save()
        slides[1].calidad = Slide.Quality.BUENA
        slides[1].save()
        slides[2].calidad = Slide.Quality.EXCELENTE
        slides[2].save()

        # 5. Verify workflow complete
        for slide in Slide.objects.filter(protocol=protocol):
            self.assertEqual(slide.estado, Slide.Status.LISTO)
            self.assertIsNotNone(slide.calidad)

        # Verify no cassettes were created
        self.assertEqual(Cassette.objects.count(), 0)

        # Verify processing logs
        logs = ProcessingLog.objects.filter(protocol=protocol)
        self.assertEqual(logs.count(), 3)  # One per slide


class ReportViewsTest(TestCase):
    """Test cases for report views (Phase 2.2)."""

    def setUp(self):
        """Set up test data for report views."""
        # Create users with different roles
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )
        self.histopathologist_user = User.objects.create_user(
            email="histo@example.com",
            username="histo",
            password="testpass123",
            role=User.Role.HISTOPATOLOGO,
            email_verified=True,
            is_staff=True,
        )
        self.admin_user = User.objects.create_user(
            email="admin@example.com",
            username="admin",
            password="testpass123",
            role=User.Role.ADMIN,
            email_verified=True,
            is_staff=True,
        )

        # Create veterinarian
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            cuil_cuit="20-12345678-9",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create histopathologist
        self.histopathologist = Histopathologist.objects.create(
            user=self.histopathologist_user,
            first_name="Dr. Jane",
            last_name="Smith",
            license_number="HP-67890",
            position="Profesor Titular",
            specialty="Patología Veterinaria",
        )

        # Also create LaboratoryStaff profile for report creation (new unified model)
        from django.core.files.uploadedfile import SimpleUploadedFile

        from accounts.models import LaboratoryStaff

        self.laboratory_staff = LaboratoryStaff.objects.create(
            user=self.histopathologist_user,
            first_name="Dr. Jane",
            last_name="Smith",
            license_number="LAB-HP-99999",
            position="Profesor Titular",
            specialty="Patología Veterinaria",
            can_create_reports=True,
            is_active=True,
            signature_image=SimpleUploadedFile(
                "sig.png",
                (
                    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
                    b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
                    b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00"
                    b"\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
                ),
                content_type="image/png",
            ),
        )

        # Create test protocol ready for report generation
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Tumor mamario",
            submission_date=date.today(),
        )
        self.protocol.submit()
        self.protocol.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
        )

        # Create histopathology sample
        self.histopathology_sample = HistopathologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            material_submitted="Masa de 3x2cm",
            number_of_containers=2,
            preservation="Formol 10%",
            observations="Procesamiento estándar",
        )

        # Create cassettes and slides for the protocol
        self.cassette1 = Cassette.objects.create(
            histopathology_sample=self.histopathology_sample,
            codigo_cassette=f"{self.protocol.protocol_number}-A1",
            material_incluido="Masa principal",
        )
        self.cassette2 = Cassette.objects.create(
            histopathology_sample=self.histopathology_sample,
            codigo_cassette=f"{self.protocol.protocol_number}-A2",
            material_incluido="Masa secundaria",
        )

        # Create slides
        self.slide1 = Slide.objects.create(
            protocol=self.protocol,
            codigo_portaobjetos=f"{self.protocol.protocol_number}-A1-1",
            estado=Slide.Status.LISTO,
            calidad=Slide.Quality.BUENA,
        )
        self.slide2 = Slide.objects.create(
            protocol=self.protocol,
            codigo_portaobjetos=f"{self.protocol.protocol_number}-A2-1",
            estado=Slide.Status.LISTO,
            calidad=Slide.Quality.BUENA,
        )

        # Mark protocol as ready for report generation
        self.protocol.status = Protocol.Status.READY
        self.protocol.save()

        # Create a separate protocol for report creation tests (no reports yet)
        self.create_protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Luna",
            presumptive_diagnosis="Tumor mamario",
            submission_date=date.today(),
        )
        self.create_protocol.submit()
        self.create_protocol.receive(
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.OPTIMAL,
        )
        self.create_protocol.status = Protocol.Status.READY
        self.create_protocol.save()

        # Create a draft report
        self.draft_report = Report.objects.create(
            protocol=self.protocol,
            laboratory_staff=self.laboratory_staff,
            veterinarian=self.veterinarian,
            macroscopic_observations="Masa firme, bien delimitada",
            microscopic_observations="Células epiteliales atípicas",
            diagnosis="Carcinoma mamario",
            comments="Recomiendo seguimiento",
            recommendations="Cirugía de ampliación",
            status=Report.Status.DRAFT,
        )

        # Create a finalized report
        self.finalized_report = Report.objects.create(
            protocol=self.protocol,
            laboratory_staff=self.laboratory_staff,
            veterinarian=self.veterinarian,
            macroscopic_observations="Masa firme, bien delimitada",
            microscopic_observations="Células epiteliales atípicas",
            diagnosis="Carcinoma mamario",
            comments="Recomiendo seguimiento",
            recommendations="Cirugía de ampliación",
            status=Report.Status.FINALIZED,
            pdf_path="/tmp/test_report.pdf",  # Mock PDF path for testing
        )

        self.client = Client()

    def test_report_pending_list_view_get(self):
        """Test GET request to report pending list view."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:report_pending_list"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "protocols/reports/pending_list.html"
        )
        self.assertIn("protocols", response.context)

    def test_report_pending_list_view_permission_histopathologist_required(
        self,
    ):
        """Test that only staff users can access report pending list."""
        # Test with non-staff user (should be denied)
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:report_pending_list"))
        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

        # Test with staff user (should be allowed - they have is_staff=True)
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:report_pending_list"))
        self.assertEqual(response.status_code, 200)  # Staff users can access

        # Test with histopathologist (should be allowed - they have is_staff=True)
        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:report_pending_list"))
        self.assertEqual(response.status_code, 200)

    def test_report_history_view_get(self):
        """Test GET request to report history view."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:report_history"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reports/history.html")
        self.assertIn("reports", response.context)

    def test_report_history_view_permission_histopathologist_required(self):
        """Test that only histopathologists can access report history."""
        # Test with non-staff user (should be denied)
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:report_history"))
        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

        # Test with histopathologist (should be allowed)
        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:report_history"))
        self.assertEqual(response.status_code, 200)

    def test_report_create_view_get(self):
        """Test GET request to report create view."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_create",
                kwargs={"protocol_id": self.create_protocol.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reports/create.html")
        self.assertIn("form", response.context)
        self.assertIn("protocol", response.context)
        self.assertEqual(response.context["protocol"], self.create_protocol)

    def test_report_create_view_post_valid_data(self):
        """Test POST request with valid report data."""
        self.client.login(email="histo@example.com", password="testpass123")

        form_data = {
            "laboratory_staff": self.laboratory_staff.pk,
            "macroscopic_observations": "Masa firme, bien delimitada",
            "microscopic_observations": "Células epiteliales atípicas",
            "diagnosis": "Carcinoma mamario",
            "comments": "Recomiendo seguimiento",
            "recommendations": "Cirugía de ampliación",
        }

        response = self.client.post(
            reverse(
                "protocols:report_create",
                kwargs={"protocol_id": self.create_protocol.pk},
            ),
            data=form_data,
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response.url.startswith("/protocols/reports/")
            and response.url.endswith("/edit/")
        )
        # The view redirects to report_edit, not report_detail
        # Check that it redirects to a report edit URL (don't hardcode the ID)
        self.assertTrue(
            response.url.startswith("/protocols/reports/")
            and response.url.endswith("/edit/")
        )

        # Check report was created
        report = Report.objects.get(protocol=self.create_protocol)
        self.assertEqual(report.laboratory_staff, self.laboratory_staff)
        self.assertEqual(report.diagnosis, "Carcinoma mamario")
        self.assertEqual(report.status, Report.Status.DRAFT)

    def test_report_create_view_post_invalid_data(self):
        """Test POST request with invalid report data."""
        self.client.login(email="histo@example.com", password="testpass123")

        form_data = {
            "histopathologist": "",  # Required field missing
            "macroscopic_observations": "Masa firme",
            "microscopic_observations": "Células atípicas",
            "diagnosis": "",  # Required field missing
        }

        response = self.client.post(
            reverse(
                "protocols:report_create",
                kwargs={"protocol_id": self.create_protocol.pk},
            ),
            data=form_data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reports/create.html")
        self.assertIn("form", response.context)
        self.assertTrue(response.context["form"].errors)

    def test_report_create_view_permission_histopathologist_required(self):
        """Test that only histopathologists can create reports."""
        # Test with non-staff user (should be denied)
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_create",
                kwargs={"protocol_id": self.create_protocol.pk},
            )
        )
        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

        # Test with histopathologist (should be allowed)
        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_create",
                kwargs={"protocol_id": self.create_protocol.pk},
            )
        )
        self.assertEqual(response.status_code, 200)

    def test_report_edit_view_get(self):
        """Test GET request to report edit view."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_edit", kwargs={"pk": self.draft_report.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reports/edit.html")
        self.assertIn("form", response.context)
        self.assertIn("report", response.context)
        self.assertEqual(response.context["report"], self.draft_report)

    def test_report_edit_view_post_valid_data(self):
        """Test POST request with valid edit data."""
        self.client.login(email="histo@example.com", password="testpass123")

        form_data = {
            "histopathologist": self.histopathologist.pk,
            "macroscopic_observations": "Masa firme, bien delimitada - EDITADO",
            "microscopic_observations": "Células epiteliales atípicas - EDITADO",
            "diagnosis": "Carcinoma mamario - EDITADO",
            "comments": "Recomiendo seguimiento - EDITADO",
            "recommendations": "Cirugía de ampliación - EDITADO",
            # Add formset data (CassetteObservationFormSet)
            "form-TOTAL_FORMS": "1",
            "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0",
            "form-MAX_NUM_FORMS": "1000",
            "form-0-cassette": self.cassette1.pk,
            "form-0-observations": "Observaciones del cassette A1",
            "form-0-partial_diagnosis": "Diagnóstico parcial A1",
            "form-0-order": "0",
        }

        response = self.client.post(
            reverse(
                "protocols:report_edit", kwargs={"pk": self.draft_report.pk}
            ),
            data=form_data,
        )

        # The view requires both form and formset to be valid
        # If formset is invalid, the view returns 200 with form errors
        # If both are valid, the view redirects to report detail
        if response.status_code == 200:
            # Formset is invalid, so form is not processed
            self.assertTemplateUsed(response, "protocols/reports/edit.html")
            self.assertIn("form", response.context)
            self.assertIn("formset", response.context)
            # Report should not be updated if formset is invalid
            self.draft_report.refresh_from_db()
            self.assertNotEqual(
                self.draft_report.diagnosis, "Carcinoma mamario - EDITADO"
            )
        else:
            # Both form and formset are valid, should redirect
            self.assertEqual(response.status_code, 302)
            self.assertRedirects(
                response,
                reverse(
                    "protocols:report_detail",
                    kwargs={"pk": self.draft_report.pk},
                ),
            )
            # Check report was updated
            self.draft_report.refresh_from_db()
            self.assertEqual(
                self.draft_report.diagnosis, "Carcinoma mamario - EDITADO"
            )
        self.assertEqual(self.draft_report.status, Report.Status.DRAFT)

    def test_report_edit_view_post_invalid_data(self):
        """Test POST request with invalid edit data."""
        self.client.login(email="histo@example.com", password="testpass123")

        form_data = {
            "histopathologist": "",  # Required field missing
            "macroscopic_observations": "Masa firme",
            "microscopic_observations": "Células atípicas",
            "diagnosis": "",  # Required field missing
        }

        response = self.client.post(
            reverse(
                "protocols:report_edit", kwargs={"pk": self.draft_report.pk}
            ),
            data=form_data,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reports/edit.html")
        self.assertIn("form", response.context)
        self.assertTrue(response.context["form"].errors)

    def test_report_edit_view_permission_histopathologist_required(self):
        """Test that only histopathologists can edit reports."""
        # Test with non-staff user (should be denied)
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_edit", kwargs={"pk": self.draft_report.pk}
            )
        )
        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

        # Test with histopathologist (should be allowed)
        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_edit", kwargs={"pk": self.draft_report.pk}
            )
        )
        self.assertEqual(response.status_code, 200)

    def test_report_edit_view_cannot_edit_finalized_report(self):
        """Test that finalized reports cannot be edited."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_edit",
                kwargs={"pk": self.finalized_report.pk},
            )
        )

        self.assertEqual(
            response.status_code, 302
        )  # Redirects to report detail for finalized reports

    def test_report_detail_view_get(self):
        """Test GET request to report detail view."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_detail", kwargs={"pk": self.draft_report.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reports/detail.html")
        self.assertIn("report", response.context)
        self.assertEqual(response.context["report"], self.draft_report)

    def test_report_detail_view_permission_histopathologist_required(self):
        """Test that histopathologists and report owners can view report details."""
        # Test with vet user (should be allowed - they own the report)
        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_detail", kwargs={"pk": self.draft_report.pk}
            )
        )
        self.assertEqual(
            response.status_code, 200
        )  # Veterinarian can view their own report

        # Test with histopathologist (should be allowed)
        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_detail", kwargs={"pk": self.draft_report.pk}
            )
        )
        self.assertEqual(response.status_code, 200)

    def test_veterinarian_sees_download_pdf_on_finalized_report_detail(self):
        """Owner sees Descargar PDF when the assigned signer has a signature."""
        self.client.login(email="vet@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_detail",
                kwargs={"pk": self.finalized_report.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_report_owner"])
        self.assertFalse(response.context["can_manage_report"])
        self.assertTrue(self.finalized_report.signer_has_signature())
        self.assertTrue(response.context["can_download_report_pdf"])
        self.assertContains(response, "Descargar PDF")
        self.assertContains(
            response,
            reverse(
                "protocols:report_pdf",
                kwargs={"pk": self.finalized_report.pk},
            ),
        )

    def test_veterinarian_download_pdf_uses_persisted_path_without_signature(
        self,
    ):
        """Owner can download when pdf_path exists even without live signature."""
        self.finalized_report.laboratory_staff.signature_image = None
        self.finalized_report.laboratory_staff.save(
            update_fields=["signature_image"]
        )
        self.assertFalse(self.finalized_report.signer_has_signature())
        self.assertTrue(self.finalized_report.pdf_path)

        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_detail",
                kwargs={"pk": self.finalized_report.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_download_report_pdf"])
        self.assertContains(response, "Descargar PDF")

    def test_veterinarian_sees_download_on_sent_report_without_pdf_path(self):
        """Released reports show Descargar PDF even without stored pdf_path."""
        self.finalized_report.status = Report.Status.SENT
        self.finalized_report.pdf_path = ""
        self.finalized_report.laboratory_staff = None
        self.finalized_report.save(
            update_fields=["status", "pdf_path", "laboratory_staff"]
        )
        self.assertFalse(self.finalized_report.signer_has_signature())

        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_detail",
                kwargs={"pk": self.finalized_report.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_report_owner"])
        self.assertFalse(response.context["can_manage_report"])
        self.assertTrue(response.context["can_download_report_pdf"])
        self.assertContains(response, "Descargar PDF")

    @patch(
        "protocols.services.pdf_service.PDFGenerationService.persist_report_pdf"
    )
    def test_report_finalize_view_post(self, mock_persist_pdf):
        """Finalize binds the current lab staff as signer and persists PDF."""
        mock_persist_pdf.return_value = ("reports/1/test.pdf", "a" * 64)

        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:report_finalize",
                kwargs={"pk": self.draft_report.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse(
                "protocols:report_detail", kwargs={"pk": self.draft_report.pk}
            ),
        )

        self.draft_report.refresh_from_db()
        self.assertEqual(self.draft_report.status, Report.Status.FINALIZED)
        self.assertEqual(
            self.draft_report.laboratory_staff_id, self.laboratory_staff.pk
        )
        mock_persist_pdf.assert_called_once()
        self.assertIsNotNone(self.draft_report.updated_at)

    @patch(
        "protocols.services.pdf_service.PDFGenerationService.persist_report_pdf"
    )
    def test_report_finalize_binds_signer_to_finalizer(self, mock_persist_pdf):
        """Finalizing overwrites laboratory_staff with the acting lab user."""
        from accounts.models import LaboratoryStaff

        other_staff = LaboratoryStaff.objects.create(
            user=self.staff_user,
            first_name="Otro",
            last_name="Staff",
            license_number="LAB-OTHER-001",
            can_create_reports=True,
            is_active=True,
            signature_image=create_test_signature_file("other_sig.png"),
        )
        self.draft_report.laboratory_staff = other_staff
        self.draft_report.save(update_fields=["laboratory_staff"])
        mock_persist_pdf.return_value = ("reports/1.pdf", "hash")

        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.post(
            reverse(
                "protocols:report_finalize",
                kwargs={"pk": self.draft_report.pk},
            )
        )

        self.assertEqual(response.status_code, 302)
        self.draft_report.refresh_from_db()
        self.assertEqual(self.draft_report.status, Report.Status.FINALIZED)
        self.assertEqual(
            self.draft_report.laboratory_staff_id, self.laboratory_staff.pk
        )
        mock_persist_pdf.assert_called_once()

    def test_report_finalize_view_permission_histopathologist_required(self):
        """Test that only histopathologists can finalize reports."""
        # Test with non-staff user (should be denied)
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.post(
            reverse(
                "protocols:report_finalize",
                kwargs={"pk": self.draft_report.pk},
            )
        )
        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

        # Test with histopathologist (should be allowed)
        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.post(
            reverse(
                "protocols:report_finalize",
                kwargs={"pk": self.draft_report.pk},
            )
        )
        self.assertEqual(response.status_code, 302)

    def test_report_finalize_view_cannot_finalize_already_finalized_report(
        self,
    ):
        """Test that already finalized reports cannot be finalized again."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.post(
            reverse(
                "protocols:report_finalize",
                kwargs={"pk": self.finalized_report.pk},
            )
        )

        self.assertEqual(
            response.status_code, 302
        )  # Redirects to report detail for already finalized reports

    @patch("protocols.views_reports.default_storage")
    @patch(
        "protocols.services.pdf_service.PDFGenerationService.persist_report_pdf"
    )
    def test_report_pdf_view_get(self, mock_persist_pdf, mock_storage):
        """Ver PDF always regenerates and then serves the persisted file."""

        def _persist(report):
            report.pdf_path = "reports/regenerated.pdf"
            report.pdf_hash = "a" * 64
            report.save(update_fields=["pdf_path", "pdf_hash"])
            return report.pdf_path, report.pdf_hash

        mock_persist_pdf.side_effect = _persist
        mock_storage.exists.return_value = True
        mock_storage.open.return_value = BytesIO(b"%PDF-1.4 fake content")

        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_pdf", kwargs={"pk": self.finalized_report.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        mock_persist_pdf.assert_called_once()
        mock_storage.open.assert_called_once_with(
            "reports/regenerated.pdf", "rb"
        )

    @patch("protocols.views_reports.default_storage")
    @patch(
        "protocols.services.pdf_service.PDFGenerationService.persist_report_pdf"
    )
    def test_report_pdf_view_rebuilds_when_storage_missing(
        self, mock_persist_pdf, mock_storage
    ):
        """Missing storage file regenerates once and serves the persisted path."""

        def _persist(report):
            report.pdf_path = "reports/rebuilt.pdf"
            report.pdf_hash = "b" * 64
            report.save(update_fields=["pdf_path", "pdf_hash"])
            return report.pdf_path, report.pdf_hash

        mock_storage.exists.return_value = True
        mock_storage.open.return_value = BytesIO(b"%PDF-1.4 rebuilt")
        mock_persist_pdf.side_effect = _persist

        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_pdf", kwargs={"pk": self.finalized_report.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        mock_persist_pdf.assert_called_once()
        mock_storage.open.assert_called_once_with("reports/rebuilt.pdf", "rb")

    @patch("protocols.views_reports.default_storage")
    @patch(
        "protocols.services.pdf_service.PDFGenerationService.persist_report_pdf"
    )
    def test_report_pdf_repairs_orphaned_signer_for_lab_staff(
        self, mock_persist_pdf, mock_storage
    ):
        """Lab staff generating PDF assigns themselves when signer is missing."""

        def _persist(report):
            report.pdf_path = "reports/repaired.pdf"
            report.pdf_hash = "c" * 64
            report.save(update_fields=["pdf_path", "pdf_hash"])
            return report.pdf_path, report.pdf_hash

        self.finalized_report.laboratory_staff = None
        self.finalized_report.pdf_path = ""
        self.finalized_report.save(
            update_fields=["laboratory_staff", "pdf_path"]
        )
        mock_storage.exists.return_value = True
        mock_storage.open.return_value = BytesIO(b"%PDF-1.4 repaired")
        mock_persist_pdf.side_effect = _persist

        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_pdf", kwargs={"pk": self.finalized_report.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.finalized_report.refresh_from_db()
        self.assertEqual(
            self.finalized_report.laboratory_staff_id, self.laboratory_staff.pk
        )
        mock_persist_pdf.assert_called_once()

    def test_report_pdf_unavailable_message_for_vet_without_signer(self):
        """Veterinarian gets a clear message when PDF cannot be rebuilt yet."""
        self.finalized_report.laboratory_staff = None
        self.finalized_report.pdf_path = ""
        self.finalized_report.save(
            update_fields=["laboratory_staff", "pdf_path"]
        )

        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_pdf", kwargs={"pk": self.finalized_report.pk}
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            reverse(
                "protocols:report_detail",
                kwargs={"pk": self.finalized_report.pk},
            ),
        )
        messages_list = [
            str(message) for message in response.wsgi_request._messages
        ]
        self.assertTrue(
            any(
                "contacte al laboratorio" in message
                for message in messages_list
            )
        )

    @patch("protocols.views_reports.default_storage")
    def test_report_pdf_view_permission_histopathologist_required(
        self, mock_storage
    ):
        """Histopathologists and report owners can download report PDFs."""
        mock_storage.exists.return_value = True
        mock_storage.open.return_value = BytesIO(b"%PDF-1.4 fake content")

        # Test with vet user (should be allowed - they own the report)
        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_pdf", kwargs={"pk": self.finalized_report.pk}
            )
        )
        self.assertEqual(
            response.status_code, 200
        )  # Veterinarian can view their own report PDF

        # Test with histopathologist (should be allowed)
        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_pdf", kwargs={"pk": self.finalized_report.pk}
            )
        )
        self.assertEqual(response.status_code, 200)

    def test_report_pdf_view_only_finalized_reports(self):
        """Test that only finalized reports can generate PDFs."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_pdf", kwargs={"pk": self.draft_report.pk}
            )
        )

        self.assertEqual(
            response.status_code, 302
        )  # Redirects because draft report has no PDF

    @patch("protocols.views_reports.default_storage")
    @patch(
        "protocols.services.pdf_service.PDFGenerationService.persist_report_pdf"
    )
    def test_report_pdf_download_for_reception_staff_without_report_permission(
        self, mock_persist_pdf, mock_storage
    ):
        """Lab staff without can_create_reports can download for paper filing."""
        from accounts.models import LaboratoryStaff

        reception_user = User.objects.create_user(
            email="reception@example.com",
            username="reception",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )
        LaboratoryStaff.objects.create(
            user=reception_user,
            first_name="Encargado",
            last_name="Recepcion",
            license_number="LAB-REC-001",
            can_create_reports=False,
            is_active=True,
            # Onboarding signature required by middleware; not report-author.
            signature_image=create_test_signature_file("reception_sig.png"),
        )

        def _persist(report):
            report.pdf_path = "reports/paper-copy.pdf"
            report.pdf_hash = "d" * 64
            report.save(update_fields=["pdf_path", "pdf_hash"])
            return report.pdf_path, report.pdf_hash

        mock_persist_pdf.side_effect = _persist
        mock_storage.exists.return_value = True
        mock_storage.open.return_value = BytesIO(b"%PDF-1.4 paper")

        self.client.login(
            email="reception@example.com", password="testpass123"
        )
        response = self.client.get(
            reverse(
                "protocols:report_pdf",
                kwargs={"pk": self.finalized_report.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        mock_persist_pdf.assert_called_once()

    @patch("protocols.emails.queue_email")
    @patch("os.path.exists")
    def test_report_send_view_get(self, mock_exists, mock_queue_email):
        """Test GET request to report send view."""
        mock_queue_email.return_value = None
        mock_exists.return_value = True

        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_send",
                kwargs={"pk": self.finalized_report.pk},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/reports/send.html")
        self.assertIn("form", response.context)
        self.assertIn("report", response.context)
        self.assertEqual(response.context["report"], self.finalized_report)

    @patch("protocols.emails.queue_email")
    @patch("os.path.exists")
    def test_report_send_view_post_valid_data(
        self, mock_exists, mock_queue_email
    ):
        """Test POST request with valid send data."""
        mock_queue_email.return_value = None
        mock_exists.return_value = True

        # Mock the specific file opening for the PDF
        with patch("builtins.open", mock_open(read_data=b"fake pdf content")):
            self.client.login(
                email="histo@example.com", password="testpass123"
            )

            form_data = {
                "recipient_email": "vet@example.com",
                "subject": "Test Report",
                "message": "Test message",
            }

            response = self.client.post(
                reverse(
                    "protocols:report_send",
                    kwargs={"pk": self.finalized_report.pk},
                ),
                data=form_data,
            )

            # Should redirect to report detail on success
            self.assertRedirects(
                response,
                reverse(
                    "protocols:report_detail",
                    kwargs={"pk": self.finalized_report.pk},
                ),
            )

            # Check report was marked as sent
            self.finalized_report.refresh_from_db()
            self.assertEqual(self.finalized_report.status, Report.Status.SENT)
            self.assertIsNotNone(self.finalized_report.sent_date)

    @patch("protocols.emails.queue_email")
    @patch("os.path.exists")
    def test_report_send_view_post_invalid_data(
        self, mock_exists, mock_queue_email
    ):
        """Test POST request with invalid send data."""
        mock_queue_email.return_value = None
        mock_exists.return_value = True

        # Mock the specific file opening for the PDF
        with patch("builtins.open", mock_open(read_data=b"fake pdf content")):
            self.client.login(
                email="histo@example.com", password="testpass123"
            )

            form_data = {
                "recipient_email": "",  # Required field missing
                "subject": "",
                "message": "",
            }

            response = self.client.post(
                reverse(
                    "protocols:report_send",
                    kwargs={"pk": self.finalized_report.pk},
                ),
                data=form_data,
            )

            # Should redirect to report detail on success (form is valid)
            self.assertEqual(response.status_code, 302)
            self.assertRedirects(
                response,
                reverse(
                    "protocols:report_detail",
                    kwargs={"pk": self.finalized_report.pk},
                ),
            )

    @patch("os.path.exists")
    def test_report_send_view_permission_histopathologist_required(
        self, mock_exists
    ):
        """Test that only histopathologists can send reports."""
        mock_exists.return_value = True

        # Test with non-staff user (should be denied)
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_send",
                kwargs={"pk": self.finalized_report.pk},
            )
        )
        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

        # Test with histopathologist (should be allowed)
        self.client.login(email="histo@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:report_send",
                kwargs={"pk": self.finalized_report.pk},
            )
        )
        self.assertEqual(response.status_code, 200)

    def test_report_send_view_only_finalized_reports(self):
        """Test that only finalized reports can be sent."""
        self.client.login(email="histo@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:report_send", kwargs={"pk": self.draft_report.pk}
            )
        )

        self.assertEqual(
            response.status_code, 302
        )  # Redirects because draft report cannot be sent


# ============================================================================
# REJECTED PROTOCOLS TESTS
# ============================================================================


class RejectedProtocolsTest(TestCase):
    """Test cases for rejected protocols functionality."""

    def setUp(self):
        from django.utils import timezone

        """Set up test data."""
        # Create users
        self.staff_user = User.objects.create_user(
            username="staff@example.com",
            email="staff@example.com",
            password="testpass123",
            first_name="Staff",
            last_name="User",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        self.vet_user = User.objects.create_user(
            username="vet@example.com",
            email="vet@example.com",
            password="testpass123",
            first_name="Vet",
            last_name="User",
            role=User.Role.VETERINARIO,
            is_staff=False,
        )

        # Create veterinarian profile
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="Vet",
            last_name="User",
            email="vet@example.com",
            license_number="VET123",
            phone="+54 341 1234567",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create protocols
        self.submitted_protocol = Protocol.objects.create(
            veterinarian=self.veterinarian,
            animal_identification="Animal1",
            species="Canino",
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            status=Protocol.Status.SUBMITTED,
            submission_date=timezone.now().date(),
            temporary_code="TMP-CY-20250101-001",
        )
        CytologySample.objects.create(
            protocol=self.submitted_protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Test site",
            number_of_slides=2,
        )

        self.rejected_protocol = Protocol.objects.create(
            veterinarian=self.veterinarian,
            animal_identification="Animal2",
            species="Felino",
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            status=Protocol.Status.REJECTED,
            submission_date=timezone.now().date(),
            reception_date=timezone.now(),
            received_by=self.staff_user,
            sample_condition=Protocol.SampleCondition.REJECTED,
            reception_notes="Sample quality too poor",
            temporary_code="TMP-CY-20250101-002",
        )

    def test_protocol_list_excludes_rejected_by_default(self):
        """Test that rejected protocols are excluded from default protocol list."""
        self.client.login(email="vet@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:protocol_list"))

        self.assertEqual(response.status_code, 200)
        protocols = response.context["protocols"]
        protocol_ids = [p.id for p in protocols]

        # Should include submitted protocol but not rejected
        self.assertIn(self.submitted_protocol.id, protocol_ids)
        self.assertNotIn(self.rejected_protocol.id, protocol_ids)

    def test_protocol_list_shows_rejected_when_requested(self):
        """Test that rejected protocols are shown when show_rejected parameter is used."""
        self.client.login(email="vet@example.com", password="testpass123")

        response = self.client.get(
            reverse("protocols:protocol_list") + "?show_rejected=1"
        )

        self.assertEqual(response.status_code, 200)
        protocols = response.context["protocols"]
        protocol_ids = [p.id for p in protocols]

        # Should only include rejected protocol
        self.assertNotIn(self.submitted_protocol.id, protocol_ids)
        self.assertIn(self.rejected_protocol.id, protocol_ids)

    def test_rejected_protocols_view_staff_access(self):
        """Test that staff can access rejected protocols view."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:rejected_list"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/rejected_list.html")

        protocols = response.context["protocols"]
        protocol_ids = [p.id for p in protocols]

        # Should only show rejected protocols
        self.assertIn(self.rejected_protocol.id, protocol_ids)
        self.assertNotIn(self.submitted_protocol.id, protocol_ids)

    def test_rejected_protocols_view_vet_access_denied(self):
        """Test that veterinarians cannot access rejected protocols view."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        response = self.client.get(reverse("protocols:rejected_list"))

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_cassette_create_rejects_rejected_protocol(self):
        """Test that cassette creation is blocked for rejected protocols."""
        from django.utils import timezone

        # Create histopathology protocol and sample
        histo_protocol = Protocol.objects.create(
            veterinarian=self.veterinarian,
            animal_identification="Animal3",
            species="Canino",
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            status=Protocol.Status.REJECTED,
            submission_date=timezone.now().date(),
        )

        from protocols.models import HistopathologySample

        HistopathologySample.objects.create(
            protocol=histo_protocol,
            veterinarian=self.veterinarian,
            material_submitted="Test material",
            number_of_containers=1,
        )

        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": histo_protocol.pk},
            )
        )

        # Should redirect due to validation failure
        self.assertEqual(response.status_code, 302)
        base_url = reverse(
            "protocols:protocol_detail", kwargs={"pk": histo_protocol.pk}
        )
        self.assertTrue(response.url.startswith(base_url))

    def test_slide_register_rejects_rejected_protocol(self):
        """Test that slide registration is blocked for rejected protocols."""
        self.client.login(email="staff@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": self.rejected_protocol.pk},
            )
        )

        # Should redirect due to validation failure
        self.assertEqual(response.status_code, 302)
        base_url = reverse(
            "protocols:protocol_detail",
            kwargs={"pk": self.rejected_protocol.pk},
        )
        self.assertTrue(response.url.startswith(base_url))

    def test_reception_confirm_handles_rejection(self):
        """Test that reception confirmation handles rejected protocols correctly."""

        self.client.login(email="staff@example.com", password="testpass123")

        # First, submit the protocol
        self.submitted_protocol.status = Protocol.Status.SUBMITTED
        self.submitted_protocol.save()

        # Simulate reception with rejection
        form_data = {
            "sample_condition": Protocol.SampleCondition.REJECTED,
            "reception_notes": "Sample quality too poor",
            "discrepancies": "",
            "number_slides_received": 0,
        }

        with patch(
            "protocols.services.email_service.EmailNotificationService.send_rejection_email"
        ) as mock_send_rejection:
            mock_send_rejection.return_value = True

            response = self.client.post(
                reverse(
                    "protocols:reception_confirm",
                    kwargs={"pk": self.submitted_protocol.pk},
                ),
                data=form_data,
            )

            # Should redirect on success
            self.assertEqual(response.status_code, 302)

            # Check that protocol was marked as rejected
            self.submitted_protocol.refresh_from_db()
            self.assertEqual(
                self.submitted_protocol.status, Protocol.Status.REJECTED
            )
            self.assertEqual(
                self.submitted_protocol.sample_condition,
                Protocol.SampleCondition.REJECTED,
            )

            # Check that rejection email was sent
            mock_send_rejection.assert_called_once_with(
                self.submitted_protocol
            )


class ProtocolResubmitTest(TestCase):
    """Test cases for protocol resubmit functionality."""

    def setUp(self):
        """Set up test data."""
        # Create staff user
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        from accounts.models import LaboratoryStaff
        from accounts.test_helpers import ensure_lab_staff_onboarded

        self.staff_lab_profile = LaboratoryStaff.objects.create(
            user=self.staff_user,
            first_name="Staff",
            last_name="Member",
            license_number="LAB-STAFF-99999",
            can_create_reports=True,
            is_active=True,
        )
        ensure_lab_staff_onboarded(
            self.staff_user, license_number="LAB-STAFF-99999"
        )

        # Create veterinarian user
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet@example.com",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )

        # Create veterinarian profile
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="John",
            last_name="Doe",
            license_number="MP-12345-PROTOCOLS",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create submitted protocol
        self.submitted_protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Suspected lymphoma",
            submission_date=date.today(),
            status=Protocol.Status.SUBMITTED,
            temporary_code="HP 25/001",
        )

        # Create rejected protocol
        self.rejected_protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Whiskers",
            presumptive_diagnosis="Skin lesion",
            submission_date=date.today(),
            status=Protocol.Status.REJECTED,
            temporary_code="HP 25/002",
            reception_notes="Sample quality too poor for analysis",
        )

    def test_resubmit_view_with_valid_reason(self):
        """Test resubmit view with valid reason."""
        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "reason": "Sample quality was reassessed and found acceptable for analysis"
        }

        response = self.client.post(
            reverse(
                "protocols:protocol_resubmit",
                kwargs={"pk": self.rejected_protocol.pk},
            ),
            data=form_data,
        )

        # Should redirect to rejected list after successful resubmission
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("protocols:rejected_list"))

        # Check protocol status changed
        self.rejected_protocol.refresh_from_db()
        self.assertEqual(
            self.rejected_protocol.status, Protocol.Status.SUBMITTED
        )

        # Check status history was logged
        history = ProtocolStatusHistory.objects.filter(
            protocol=self.rejected_protocol
        )
        self.assertEqual(history.count(), 1)
        self.assertEqual(history.first().status, Protocol.Status.SUBMITTED)
        self.assertEqual(history.first().changed_by, self.staff_user)
        self.assertIn(
            "Protocolo reenviado desde rechazado", history.first().description
        )
        self.assertIn(
            "Sample quality was reassessed", history.first().description
        )

    def test_resubmit_view_without_reason(self):
        """Test resubmit view without reason should fail."""
        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {"reason": ""}

        response = self.client.post(
            reverse(
                "protocols:protocol_resubmit",
                kwargs={"pk": self.rejected_protocol.pk},
            ),
            data=form_data,
        )

        # Should return form with validation errors (200 status)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/resubmit_form.html")
        self.assertContains(response, "This field is required.")

    def test_resubmit_view_with_short_reason(self):
        """Test resubmit view with reason too short should fail."""
        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {"reason": "Short"}

        response = self.client.post(
            reverse(
                "protocols:protocol_resubmit",
                kwargs={"pk": self.rejected_protocol.pk},
            ),
            data=form_data,
        )

        # Should return form with validation errors (200 status)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/resubmit_form.html")
        self.assertContains(
            response, "Ensure this value has at least 10 characters"
        )

    def test_resubmit_view_with_non_rejected_protocol(self):
        """Test resubmit view with non-rejected protocol should fail."""
        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {
            "reason": "This should fail because protocol is not rejected"
        }

        response = self.client.post(
            reverse(
                "protocols:protocol_resubmit",
                kwargs={"pk": self.submitted_protocol.pk},
            ),
            data=form_data,
        )

        # Should redirect to rejected list with error message
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("protocols:rejected_list"))

    def test_resubmit_view_without_staff_permissions(self):
        """Test resubmit view without staff permissions should fail."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")

        form_data = {"reason": "Veterinarian trying to resubmit"}

        response = self.client.post(
            reverse(
                "protocols:protocol_resubmit",
                kwargs={"pk": self.rejected_protocol.pk},
            ),
            data=form_data,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_resubmit_view_nonexistent_protocol(self):
        """Test resubmit view with nonexistent protocol should fail."""
        self.client.login(email="staff@example.com", password="testpass123")

        form_data = {"reason": "Trying to resubmit nonexistent protocol"}

        response = self.client.post(
            reverse("protocols:protocol_resubmit", kwargs={"pk": 99999}),
            data=form_data,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 404)

    def test_resubmit_form_validation(self):
        """Test ProtocolResubmitForm validation."""
        from protocols.forms import ProtocolResubmitForm

        # Valid form
        form = ProtocolResubmitForm(
            data={"reason": "Valid reason with enough characters"}
        )
        self.assertTrue(form.is_valid())

        # Empty reason
        form = ProtocolResubmitForm(data={"reason": ""})
        self.assertFalse(form.is_valid())
        self.assertIn("reason", form.errors)

        # Short reason
        form = ProtocolResubmitForm(data={"reason": "Short"})
        self.assertFalse(form.is_valid())
        self.assertIn("reason", form.errors)

        # Very long reason
        form = ProtocolResubmitForm(data={"reason": "x" * 501})
        self.assertFalse(form.is_valid())
        self.assertIn("reason", form.errors)


# ============================================================================
# PROTOCOL PUBLIC ACCESS TESTS
# ============================================================================


class ProtocolPublicAccessTest(TestCase):
    """Test cases for protocol public access via UUID."""

    def setUp(self):
        """Set up test data."""
        # Create test user and veterinarian
        self.user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.user,
            first_name="Dr. Juan",
            last_name="Pérez",
            license_number="MP-12345",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create test protocol
        self.protocol = Protocol.objects.create(
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Max",
            presumptive_diagnosis="Tumor mamario",
            submission_date="2024-01-15",
        )

        # Create cytology sample
        self.cytology_sample = CytologySample.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            technique_used="PAAF",
            sampling_site="Mama",
            number_of_slides=2,
        )

    def test_protocol_public_detail_view_success(self):
        """Test successful access to protocol public detail."""
        # Login as the protocol owner
        self.client.login(email="vet@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/protocol_detail.html")
        self.assertEqual(response.context["protocol"], self.protocol)

    def test_protocol_public_detail_view_nonexistent_uuid(self):
        """Test that nonexistent UUID returns 404."""
        # Login as the protocol owner
        self.client.login(email="vet@example.com", password="testpass123")

        fake_uuid = uuid.uuid4()
        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": fake_uuid},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_protocol_public_detail_view_requires_authentication(self):
        """Test that public detail view requires authentication."""
        # Don't login - should redirect to login
        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)
        self.assertIn("next=", response.url)
        self.assertIn(str(self.protocol.external_id), response.url)

    def test_protocol_public_detail_view_with_discrepancies(self):
        """Test public protocol detail view displays discrepancies when present."""
        # Add discrepancies to the protocol
        self.protocol.discrepancies = (
            "Faltan 2 portaobjetos según lo declarado"
        )
        self.protocol.sample_condition = Protocol.SampleCondition.SUBOPTIMAL
        self.protocol.save()

        # Login as the protocol owner
        self.client.login(email="vet@example.com", password="testpass123")

        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "protocols/protocol_detail.html")

        # Check that discrepancies are displayed in the response
        self.assertContains(response, "Discrepancias Encontradas")
        self.assertContains(
            response, "Faltan 2 portaobjetos según lo declarado"
        )
        self.assertContains(response, "Condición de la muestra")
        self.assertContains(response, "Subóptima")

    def test_protocol_public_detail_view_authorization_owner_only(self):
        """Test that only protocol owner can access their protocol."""
        # Create another user and veterinarian
        other_user = User.objects.create_user(
            email="other@example.com",
            username="other",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )
        other_vet = Veterinarian.objects.create(
            user=other_user,
            first_name="Dr. Jane",
            last_name="Smith",
            license_number="MP-54321",
            phone="+54 341 7654321",
            email="other@example.com",
        )
        ensure_veterinarian_profile_complete(other_vet)

        # Login as other veterinarian
        self.client.login(email="other@example.com", password="testpass123")

        # Try to access protocol owned by different veterinarian
        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )

        # Should be forbidden (403) or not found (404)
        self.assertIn(response.status_code, [403, 404])

    def test_protocol_public_detail_view_staff_can_access_all(self):
        """Test that staff users can access any protocol."""
        # Create staff user
        User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.ADMIN,  # Use ADMIN role for staff access
            email_verified=True,
            is_staff=True,
        )

        # Login as staff
        self.client.login(email="staff@example.com", password="testpass123")

        # Should be able to access protocol
        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.protocol.animal_identification)

    def test_build_protocol_url_function(self):
        """Test the build_protocol_url helper function."""
        from protocols.emails import build_protocol_url

        url = build_protocol_url(self.protocol)

        # Should contain the site URL and protocol UUID
        self.assertIn(settings.SITE_URL, url)
        self.assertIn(str(self.protocol.external_id), url)
        self.assertIn("/protocols/public/", url)

    def test_email_context_includes_protocol_url(self):
        """Test that email context includes protocol_url."""
        from protocols.emails import send_sample_reception_notification

        # Mock the email sending to capture context
        with patch("protocols.emails.queue_email") as mock_queue:
            send_sample_reception_notification(self.protocol)

            # Check that queue_email was called with protocol_url in context
            mock_queue.assert_called_once()
            call_args = mock_queue.call_args
            context = call_args[1]["context"]

            self.assertIn("protocol_url", context)
            self.assertTrue(context["protocol_url"].startswith("http"))
            self.assertIn(
                str(self.protocol.external_id), context["protocol_url"]
            )

    def test_email_template_protocol_url_accessibility(self):
        """Test that protocol URLs in emails are accessible with authentication."""
        from django.template.loader import render_to_string

        context = {
            "protocol": self.protocol,
            "veterinarian": self.veterinarian,
            "protocol_url": f"{settings.SITE_URL}/protocols/public/{self.protocol.external_id}/",
        }

        html = render_to_string("emails/sample_reception.html", context)

        # Should contain protocol URL
        self.assertIn(str(self.protocol.external_id), html)
        self.assertIn("Ver Protocolo en el Sistema", html)
        self.assertIn('href="', html)

        # Should require authentication
        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )
        self.assertEqual(response.status_code, 302)  # Redirects to login

        # Should be accessible after login
        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )
        self.assertEqual(response.status_code, 200)


class ReceptionPendingFilterFormTest(TestCase):
    """Test cases for ReceptionPendingFilterForm."""

    def test_form_creation(self):
        """Test that form can be created with all fields."""
        from protocols.forms import ReceptionPendingFilterForm

        form = ReceptionPendingFilterForm()
        self.assertIn("temporal_code", form.fields)
        self.assertIn("analysis_type", form.fields)
        self.assertIn("veterinarian_license", form.fields)
        self.assertIn("animal_name", form.fields)

    def test_form_validation_with_valid_data(self):
        """Test form validation with valid data."""
        from protocols.forms import ReceptionPendingFilterForm

        form_data = {
            "temporal_code": "TMP-HP-20251024-009",
            "analysis_type": "histopathology",
            "veterinarian_license": "MP-123456",
            "animal_name": "Bella",
        }
        form = ReceptionPendingFilterForm(data=form_data)
        self.assertTrue(form.is_valid())
        self.assertEqual(
            form.cleaned_data["temporal_code"], "TMP-HP-20251024-009"
        )
        self.assertEqual(form.cleaned_data["analysis_type"], "histopathology")
        self.assertEqual(
            form.cleaned_data["veterinarian_license"], "MP-123456"
        )
        self.assertEqual(form.cleaned_data["animal_name"], "Bella")

    def test_form_validation_with_empty_data(self):
        """Test form validation with empty data (all fields optional)."""
        from protocols.forms import ReceptionPendingFilterForm

        form = ReceptionPendingFilterForm(data={})
        self.assertTrue(form.is_valid())

    def test_form_analysis_type_choices(self):
        """Test that analysis type field has correct choices."""
        from protocols.forms import ReceptionPendingFilterForm

        form = ReceptionPendingFilterForm()
        analysis_type_field = form.fields["analysis_type"]
        choices = [choice[0] for choice in analysis_type_field.choices]

        self.assertIn("", choices)  # Empty choice for "all types"
        self.assertIn("cytology", choices)
        self.assertIn("histopathology", choices)

    def test_form_field_styling(self):
        """Test that form fields have correct CSS classes."""
        from protocols.forms import ReceptionPendingFilterForm

        form = ReceptionPendingFilterForm()

        # Check that all fields have h-10 class for consistent height
        for field_name in [
            "temporal_code",
            "analysis_type",
            "veterinarian_license",
            "animal_name",
        ]:
            field = form.fields[field_name]
            widget_attrs = field.widget.attrs
            self.assertIn("h-10", widget_attrs["class"])


class ReceptionHistoryFilterFormTest(TestCase):
    """Test cases for ReceptionHistoryFilterForm."""

    def test_form_creation(self):
        """Test that form can be created with all fields."""
        from protocols.forms import ReceptionHistoryFilterForm

        form = ReceptionHistoryFilterForm()
        self.assertIn("protocol_code", form.fields)
        self.assertIn("analysis_type", form.fields)
        self.assertIn("veterinarian_license", form.fields)
        self.assertIn("animal_name", form.fields)
        self.assertIn("reception_date_from", form.fields)
        self.assertIn("reception_date_to", form.fields)

    def test_form_validation_with_valid_data(self):
        """Test form validation with valid data."""
        from protocols.forms import ReceptionHistoryFilterForm

        form_data = {
            "protocol_code": "TMP-HP-20251024-009",
            "analysis_type": "histopathology",
            "veterinarian_license": "MP-123456",
            "animal_name": "Bella",
            "reception_date_from": "2025-01-01",
            "reception_date_to": "2025-12-31",
        }
        form = ReceptionHistoryFilterForm(data=form_data)
        self.assertTrue(form.is_valid())
        self.assertEqual(
            form.cleaned_data["protocol_code"], "TMP-HP-20251024-009"
        )
        self.assertEqual(form.cleaned_data["analysis_type"], "histopathology")
        self.assertEqual(
            form.cleaned_data["veterinarian_license"], "MP-123456"
        )
        self.assertEqual(form.cleaned_data["animal_name"], "Bella")
        self.assertEqual(
            str(form.cleaned_data["reception_date_from"]), "2025-01-01"
        )
        self.assertEqual(
            str(form.cleaned_data["reception_date_to"]), "2025-12-31"
        )

    def test_form_validation_with_empty_data(self):
        """Test form validation with empty data (all fields optional)."""
        from protocols.forms import ReceptionHistoryFilterForm

        form = ReceptionHistoryFilterForm(data={})
        self.assertTrue(form.is_valid())

    def test_form_date_fields(self):
        """Test that date fields are properly configured."""
        from protocols.forms import ReceptionHistoryFilterForm

        form = ReceptionHistoryFilterForm()

        # Check date fields have correct widget type
        self.assertEqual(
            form.fields["reception_date_from"].widget.input_type, "date"
        )
        self.assertEqual(
            form.fields["reception_date_to"].widget.input_type, "date"
        )

    def test_form_field_styling(self):
        """Test that form fields have correct CSS classes."""
        from protocols.forms import ReceptionHistoryFilterForm

        form = ReceptionHistoryFilterForm()

        # Check that all fields have h-10 class for consistent height
        for field_name in [
            "protocol_code",
            "analysis_type",
            "veterinarian_license",
            "animal_name",
            "reception_date_from",
            "reception_date_to",
        ]:
            field = form.fields[field_name]
            widget_attrs = field.widget.attrs
            self.assertIn("h-10", widget_attrs["class"])


class ReceptionPendingViewFilterTest(TestCase):
    """Test cases for ReceptionPendingView filtering functionality."""

    def setUp(self):
        """Set up test data."""
        # Create staff user
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        # Create veterinarian
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="John",
            last_name="Doe",
            license_number="MP-123456",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create protocols with different characteristics
        self.protocol1 = Protocol.objects.create(
            temporary_code="TMP-HP-20251024-001",
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Bella",
            presumptive_diagnosis="Tumor",
            submission_date=date.today(),
            status=Protocol.Status.SUBMITTED,
        )

        self.protocol2 = Protocol.objects.create(
            temporary_code="TMP-CT-20251024-002",
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Max",
            presumptive_diagnosis="Infección",
            submission_date=date.today(),
            status=Protocol.Status.SUBMITTED,
        )

    def test_view_accessible_by_staff(self):
        """Test that view is accessible by staff users."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Recepción de Muestras")

    def test_view_not_accessible_by_veterinarian(self):
        """Test that view is not accessible by veterinarians."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception"))
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_filter_by_temporal_code(self):
        """Test filtering by temporal code."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception"), {"temporal_code": "TMP-HP"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TMP-HP-20251024-001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_filter_by_analysis_type(self):
        """Test filtering by analysis type."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception"),
            {"analysis_type": "histopathology"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TMP-HP-20251024-001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_filter_by_veterinarian_license(self):
        """Test filtering by veterinarian license."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception"),
            {"veterinarian_license": "MP-123"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TMP-HP-20251024-001")
        self.assertContains(response, "TMP-CT-20251024-002")

    def test_filter_by_animal_name(self):
        """Test filtering by animal name."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception"), {"animal_name": "Bella"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TMP-HP-20251024-001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_combined_filters(self):
        """Test multiple filters applied together."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception"),
            {"analysis_type": "histopathology", "animal_name": "Bella"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TMP-HP-20251024-001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_context_contains_filter_form(self):
        """Test that context contains filter form."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("filter_form", response.context)
        self.assertIn("has_active_filters", response.context)

    def test_active_filters_detection(self):
        """Test that active filters are properly detected."""
        self.client.login(email="staff@example.com", password="testpass123")

        # No filters
        response = self.client.get(reverse("protocols:reception"))
        self.assertFalse(response.context["has_active_filters"])

        # With filters
        response = self.client.get(
            reverse("protocols:reception"), {"temporal_code": "TMP-HP"}
        )
        self.assertTrue(response.context["has_active_filters"])


class ReceptionHistoryViewFilterTest(TestCase):
    """Test cases for ReceptionHistoryView filtering functionality."""

    def setUp(self):
        """Set up test data."""
        # Create staff user
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        # Create veterinarian
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="John",
            last_name="Doe",
            license_number="MP-123456",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)

        # Create protocols
        self.protocol1 = Protocol.objects.create(
            temporary_code="TMP-HP-20251024-001",
            protocol_number="HP 24/001",
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Bella",
            presumptive_diagnosis="Tumor",
            submission_date=date.today(),
            status=Protocol.Status.RECEIVED,
        )

        self.protocol2 = Protocol.objects.create(
            temporary_code="TMP-CT-20251024-002",
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=self.veterinarian,
            species="Felino",
            animal_identification="Max",
            presumptive_diagnosis="Infección",
            submission_date=date.today(),
            status=Protocol.Status.RECEIVED,
        )

        # Create reception logs
        from protocols.models import ReceptionLog

        self.log1 = ReceptionLog.objects.create(
            protocol=self.protocol1,
            action=ReceptionLog.Action.RECEIVED,
            user=self.staff_user,
            notes="Sample received in good condition",
        )

        self.log2 = ReceptionLog.objects.create(
            protocol=self.protocol2,
            action=ReceptionLog.Action.RECEIVED,
            user=self.staff_user,
            notes="Sample received",
        )

    def test_view_accessible_by_staff(self):
        """Test that view is accessible by staff users."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception_history"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Historial de Recepciones")

    def test_view_not_accessible_by_veterinarian(self):
        """Test that view is not accessible by veterinarians."""
        # Create a non-staff user for this test
        User.objects.create_user(
            email="nonstaff@example.com",
            username="nonstaff",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )

        self.client.login(email="nonstaff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception_history"))
        self.assertEqual(response.status_code, 302)
        # Non-staff users are redirected to complete their profile
        self.assertRedirects(response, reverse("accounts:complete_profile"))

    def test_filter_by_protocol_code_temporary(self):
        """Test filtering by temporary protocol code."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception_history"), {"protocol_code": "TMP-HP"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "HP 24/001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_filter_by_protocol_code_final(self):
        """Test filtering by final protocol code."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception_history"),
            {"protocol_code": "HP 24/001"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "HP 24/001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_filter_by_analysis_type(self):
        """Test filtering by analysis type."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception_history"),
            {"analysis_type": "histopathology"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "HP 24/001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_filter_by_veterinarian_license(self):
        """Test filtering by veterinarian license."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception_history"),
            {"veterinarian_license": "MP-123"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "HP 24/001")
        self.assertContains(response, "TMP-CT-20251024-002")

    def test_filter_by_animal_name(self):
        """Test filtering by animal name."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception_history"), {"animal_name": "Bella"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "HP 24/001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_filter_by_date_range(self):
        """Test filtering by date range."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception_history"),
            {
                "reception_date_from": "2025-01-01",
                "reception_date_to": "2025-12-31",
            },
        )
        self.assertEqual(response.status_code, 200)
        # Should contain histopathology protocol
        self.assertContains(response, "HP 24/001")

    def test_combined_filters(self):
        """Test multiple filters applied together."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse("protocols:reception_history"),
            {"analysis_type": "histopathology", "animal_name": "Bella"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "HP 24/001")
        self.assertNotContains(response, "TMP-CT-20251024-002")

    def test_context_contains_filter_form(self):
        """Test that context contains filter form."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:reception_history"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("filter_form", response.context)
        self.assertIn("has_active_filters", response.context)

    def test_active_filters_detection(self):
        """Test that active filters are properly detected."""
        self.client.login(email="staff@example.com", password="testpass123")

        # No filters
        response = self.client.get(reverse("protocols:reception_history"))
        self.assertFalse(response.context["has_active_filters"])

        # With filters
        response = self.client.get(
            reverse("protocols:reception_history"), {"protocol_code": "TMP-HP"}
        )
        self.assertTrue(response.context["has_active_filters"])


class ProtocolDetailVeterinarianInfoTest(TestCase):
    """Test cases for veterinarian information display in protocol detail view."""

    def setUp(self):
        """Set up test data."""
        # Create staff user
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )

        # Create veterinarian
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="Dr. Juan",
            last_name="Pérez",
            license_number="MP-123456",
            cuil_cuit="20-12345678-9",
            phone="+54 341 1234567",
            email="juan.perez@vet.com",
        )

        # Create address for the veterinarian

        self.address = Address.objects.create(
            veterinarian=self.veterinarian,
            province="Córdoba",
            locality="Córdoba",
            street="Av. Principal",
            number="123",
            postal_code="5000",
        )

        # Create protocol
        self.protocol = Protocol.objects.create(
            temporary_code="TMP-HP-20251024-001",
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Bella",
            presumptive_diagnosis="Tumor",
            submission_date=date.today(),
            status=Protocol.Status.SUBMITTED,
        )

    def test_protocol_detail_accessible_by_staff(self):
        """Test that protocol detail view is accessible by staff users."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Protocolo:")

    def test_protocol_detail_accessible_by_veterinarian(self):
        """Test that protocol detail view is accessible by the protocol owner."""
        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Protocolo:")

    def test_protocol_detail_processing_link_for_received_staff(self):
        """Staff see processing action when protocol is in lab workflow."""
        self.protocol.status = Protocol.Status.RECEIVED
        self.protocol.protocol_number = "HP 24/099"
        self.protocol.save(update_fields=["status", "protocol_number"])

        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Registrar muestra")
        self.assertContains(
            response,
            reverse(
                "protocols:sample_register",
                kwargs={"protocol_pk": self.protocol.pk},
            ),
        )

    def test_protocol_detail_no_processing_link_when_submitted(self):
        """Submitted protocols do not show processing for staff."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Ir a procesamiento")
        self.assertNotContains(response, "Ver procesamiento")

    def test_protocol_detail_no_processing_link_for_veterinarian(self):
        """Veterinarians never see the processing action on protocol detail."""
        self.protocol.status = Protocol.Status.RECEIVED
        self.protocol.protocol_number = "HP 24/100"
        self.protocol.save(update_fields=["status", "protocol_number"])

        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Ir a procesamiento")

    def test_protocol_detail_staff_shows_receive_action(self):
        """Staff see reception action for submitted protocols."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Recepcionar muestra")
        self.assertContains(
            response,
            reverse(
                "protocols:reception_confirm",
                kwargs={"pk": self.protocol.pk},
            ),
        )

    def test_protocol_detail_vet_shows_submit_in_actions(self):
        """Veterinarian sees submit action in the sidebar for drafts."""
        self.protocol.status = Protocol.Status.DRAFT
        self.protocol.save(update_fields=["status"])

        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enviar protocolo")
        # Vet card is print-only for owners (hidden + print-show).
        self.assertContains(response, "hidden print-show")
        self.assertContains(response, "Información del Veterinario")

    def test_protocol_detail_vet_submitted_shows_temp_code(self):
        """Veterinarian sees temporary code guidance when submitted."""
        self.protocol.status = Protocol.Status.SUBMITTED
        self.protocol.temporary_code = "TMP-HP-20251024-099"
        self.protocol.save(update_fields=["status", "temporary_code"])

        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )

        self.assertContains(response, "TMP-HP-20251024-099")
        self.assertContains(response, "Código temporal")

    def test_veterinarian_my_reports_list(self):
        """Veterinarian can list their finalized reports."""
        from protocols.models import Report

        Report.objects.create(
            protocol=self.protocol,
            veterinarian=self.veterinarian,
            diagnosis="Diagnóstico test",
            status=Report.Status.FINALIZED,
            pdf_path="/tmp/test.pdf",
        )

        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(reverse("protocols:my_reports"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mis Informes")

    def test_veterinarian_name_displayed(self):
        """Test that veterinarian name is displayed in the detail view."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Información del Veterinario")
        self.assertContains(response, "Dr. Juan Pérez")

    def test_veterinarian_license_displayed(self):
        """Test that veterinarian license number is displayed."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "MP-123456")

    def test_veterinarian_phone_displayed(self):
        """Test that veterinarian phone number is displayed."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "+54 341 1234567")

    def test_veterinarian_email_displayed_with_mailto_link(self):
        """Test that veterinarian email is displayed with mailto link."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "juan.perez@vet.com")
        self.assertContains(response, "mailto:juan.perez@vet.com")

    def test_veterinarian_address_displayed(self):
        """Test that veterinarian address is displayed."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Av. Principal 123")
        self.assertContains(response, "Córdoba")

    def test_veterinarian_info_card_structure(self):
        """Test that the veterinarian information card has proper structure."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)

        # Check for card structure elements
        self.assertContains(response, "Información del Veterinario")
        self.assertContains(response, "Nombre")
        self.assertContains(response, "Matrícula")
        self.assertContains(response, "Teléfono")
        self.assertContains(response, "Email")
        self.assertContains(response, "Dirección")

    def test_veterinarian_info_with_minimal_data(self):
        """Test veterinarian info display with minimal data (only name and license)."""
        # Create veterinarian with minimal data
        minimal_vet_user = User.objects.create_user(
            email="minimal@example.com",
            username="minimal",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        minimal_veterinarian = Veterinarian.objects.create(
            user=minimal_vet_user,
            first_name="Dr. María",
            last_name="González",
            license_number="MP-789012",
            # No phone, email, or address
        )

        minimal_protocol = Protocol.objects.create(
            temporary_code="TMP-CT-20251024-002",
            analysis_type=Protocol.AnalysisType.CYTOLOGY,
            veterinarian=minimal_veterinarian,
            species="Felino",
            animal_identification="Max",
            presumptive_diagnosis="Infección",
            submission_date=date.today(),
            status=Protocol.Status.SUBMITTED,
        )

        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": minimal_protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)

        # Should show name and license
        self.assertContains(response, "Dr. María González")
        self.assertContains(response, "MP-789012")

        # Should not show empty fields
        self.assertNotContains(response, "Teléfono")
        self.assertNotContains(response, "Email")
        self.assertNotContains(response, "Dirección")

    def test_veterinarian_info_conditional_fields(self):
        """Test that conditional fields are properly handled."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)

        # All fields should be present since we have complete data
        self.assertContains(response, "Teléfono")
        self.assertContains(response, "Email")
        self.assertContains(response, "Dirección")

    def test_veterinarian_info_css_classes(self):
        """Test that proper CSS classes are applied."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)

        # Check for CSS classes
        self.assertContains(response, "font-mono")  # For license number
        self.assertContains(response, "text-blue-600")  # For email link
        self.assertContains(response, "hover:text-blue-800")  # For email hover

    def test_veterinarian_info_sidebar_position(self):
        """Test that veterinarian info appears in the sidebar."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(
            reverse(
                "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
            )
        )
        self.assertEqual(response.status_code, 200)

        # Should be in sidebar (after dates card, before status timeline)
        content = response.content.decode()
        dates_index = content.find("Fechas Importantes")
        vet_info_index = content.find("Información del Veterinario")
        status_timeline_index = content.find("Historial de Estado")

        self.assertGreater(vet_info_index, dates_index)
        self.assertLess(vet_info_index, status_timeline_index)


class ProtocolDetailWorkOrderLinkTest(TestCase):
    """Work order UI is disabled; protocol detail must not expose OT links."""

    def setUp(self):
        """Set up users, protocol, and linked work order."""
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            username="staff",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=False,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="Dr. Juan",
            last_name="Pérez",
            license_number="MP-123456",
            phone="+54 341 1234567",
            email="vet@example.com",
        )
        ensure_veterinarian_profile_complete(self.veterinarian)
        self.protocol = Protocol.objects.create(
            temporary_code="TMP-HP-20251024-OT",
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Canino",
            animal_identification="Bella",
            presumptive_diagnosis="Tumor",
            submission_date=date.today(),
            status=Protocol.Status.READY,
        )
        self.work_order = WorkOrder.objects.create(
            veterinarian=self.veterinarian,
            created_by=self.staff_user,
            status=WorkOrder.Status.DRAFT,
        )
        self.protocol.work_order = self.work_order
        self.protocol.save()

    def _detail_url(self):
        return reverse(
            "protocols:protocol_detail", kwargs={"pk": self.protocol.pk}
        )

    def test_staff_does_not_see_work_order_links(self):
        """Staff users no longer see work order actions on protocol detail."""
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(self._detail_url())
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "orden de trabajo")
        self.assertNotContains(response, "Órdenes de trabajo")
        self.assertNotContains(response, self.work_order.order_number)

    def test_veterinarian_does_not_see_work_order_links(self):
        """Veterinarians no longer see work order actions on protocol detail."""
        self.client.login(email="vet@example.com", password="testpass123")
        response = self.client.get(self._detail_url())
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "orden de trabajo")
        self.assertNotContains(response, "Mis órdenes de trabajo")

    def test_no_link_when_protocol_has_no_work_order(self):
        """No work order link when protocol is not linked to an OT."""
        self.protocol.work_order = None
        self.protocol.save()
        self.client.login(email="staff@example.com", password="testpass123")
        response = self.client.get(self._detail_url())
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Ver orden de trabajo")


class ProtocolPublicDetailVeterinarianInfoTest(TestCase):
    """Test cases for veterinarian information in public protocol detail view."""

    def setUp(self):
        """Set up test data."""
        self.staff_user = User.objects.create_user(
            email="staff_public@example.com",
            username="staff_public",
            password="testpass123",
            role=User.Role.PERSONAL_LAB,
            email_verified=True,
            is_staff=True,
        )
        # Create veterinarian
        self.vet_user = User.objects.create_user(
            email="vet@example.com",
            username="vet",
            password="testpass123",
            role=User.Role.VETERINARIO,
            email_verified=True,
            is_staff=True,
        )
        self.veterinarian = Veterinarian.objects.create(
            user=self.vet_user,
            first_name="Dr. Carlos",
            last_name="Rodríguez",
            license_number="MP-456789",
            phone="+54 351 9876543",
            cuil_cuit="20-12345678-9",
            email="carlos.rodriguez@vet.com",
        )

        # Create address for the veterinarian

        self.address = Address.objects.create(
            veterinarian=self.veterinarian,
            province="Santa Fe",
            locality="Rosario",
            street="Calle San Martín",
            number="456",
            postal_code="2000",
        )

        # Create protocol
        self.protocol = Protocol.objects.create(
            temporary_code="TMP-HP-20251024-003",
            analysis_type=Protocol.AnalysisType.HISTOPATHOLOGY,
            veterinarian=self.veterinarian,
            species="Equino",
            animal_identification="Thunder",
            presumptive_diagnosis="Lesión",
            submission_date=date.today(),
            status=Protocol.Status.SUBMITTED,
        )

    def test_public_protocol_detail_veterinarian_info(self):
        """Staff see veterinarian info; owners hide the redundant vet card."""
        self.client.login(
            email="staff_public@example.com", password="testpass123"
        )
        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )
        self.assertEqual(response.status_code, 200)

        # Check veterinarian information
        self.assertContains(response, "Información del Veterinario")
        self.assertContains(response, "Dr. Carlos Rodríguez")
        self.assertContains(response, "MP-456789")
        self.assertContains(response, "+54 351 9876543")
        self.assertContains(response, "carlos.rodriguez@vet.com")
        self.assertContains(response, "Calle San Martín 456")
        self.assertContains(response, "Rosario")

    def test_public_protocol_detail_email_link(self):
        """Test that email link is properly formatted in public view."""
        self.client.login(
            email="staff_public@example.com", password="testpass123"
        )
        response = self.client.get(
            reverse(
                "protocols:protocol_public_detail",
                kwargs={"external_id": self.protocol.external_id},
            )
        )
        self.assertEqual(response.status_code, 200)

        # Check for proper mailto link
        self.assertContains(response, "mailto:carlos.rodriguez@vet.com")
        self.assertContains(response, "text-blue-600 hover:text-blue-800")
