import logging
from datetime import date
from io import BytesIO

import qrcode
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
    View,
)
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from accounts.mixins import (
    ProtocolOwnerOrStaffMixin,
    StaffRequiredMixin,
    VeterinarianProfileCompleteMixin,
    user_can_view_protocol_processing,
)
from accounts.models import Veterinarian
from protocols.choices import BREEDS_BY_SPECIES
from protocols.forms import (
    CytologyProtocolForm,
    HistopathologyProtocolForm,
    LabVeterinarianSearchForm,
    ProtocolEditForm,
    ProtocolResubmitForm,
    ReceptionForm,
    ReceptionPendingFilterForm,
)
from protocols.lab_protocol import (
    clear_lab_protocol_veterinarian,
    get_enabled_veterinarians_queryset,
    get_lab_protocol_veterinarian,
    search_enabled_veterinarians,
    set_lab_protocol_veterinarian,
)
from protocols.models import (
    Cassette,
    ProcessingLog,
    Protocol,
    ProtocolStatusHistory,
    ReceptionLog,
    Slide,
)
from protocols.protocol_detail_context import (
    build_protocol_detail_action_context,
    build_protocol_processing_context,
    build_sample_registration_context,
    build_status_history_for_user,
    protocol_detail_processing_url,
    sample_register_url,
)
from protocols.services.email_service import EmailNotificationService
from protocols.services.protocol_service import (
    ProtocolProcessingService,
    ProtocolReceptionService,
)

logger = logging.getLogger(__name__)

# ============================================================================
# CLASS-BASED VIEWS
# ============================================================================


class ProtocolListView(ListView):
    """
    Display list of protocols for veterinarians (own protocols) or admins (all).

    Laboratory staff should use /protocols/reception/ to search and receive
    samples; they are redirected there if they open this URL.
    """

    model = Protocol
    template_name = "protocols/protocol_list.html"
    context_object_name = "protocols"
    paginate_by = 20

    def get_queryset(self):
        """Get protocols based on user permissions."""
        base_qs = Protocol.objects.select_related(
            "veterinarian"
        ).prefetch_related("cytology_sample", "histopathology_sample")

        from accounts.work_modes import MODE_VET, get_active_work_mode

        user = self.request.user
        if (
            user.is_admin_user
            and get_active_work_mode(self.request) == MODE_VET
            and user.can_act_as_veterinarian
        ):
            try:
                veterinarian = user.veterinarian_profile
            except Veterinarian.DoesNotExist:
                return base_qs.none()
            protocols = base_qs.filter(veterinarian=veterinarian)
        elif user.is_admin_user:
            protocols = base_qs.all()
        elif user.can_act_as_veterinarian:
            try:
                veterinarian = user.veterinarian_profile
            except Veterinarian.DoesNotExist:
                return base_qs.none()

            protocols = base_qs.filter(veterinarian=veterinarian)
        else:
            return base_qs.none()

        # Check if user wants to see rejected protocols
        show_rejected = self.request.GET.get("show_rejected")
        if show_rejected:
            # Show only rejected protocols
            protocols = protocols.filter(status=Protocol.Status.REJECTED)
        else:
            # Exclude rejected protocols by default
            protocols = protocols.exclude(status=Protocol.Status.REJECTED)

        # Apply filters
        status_filter = self.request.GET.get("status")
        if status_filter:
            protocols = protocols.filter(status=status_filter)

        type_filter = self.request.GET.get("type")
        if type_filter:
            protocols = protocols.filter(analysis_type=type_filter)

        date_from = self.request.GET.get("date_from")
        if date_from:
            protocols = protocols.filter(submission_date__gte=date_from)

        date_to = self.request.GET.get("date_to")
        if date_to:
            protocols = protocols.filter(submission_date__lte=date_to)

        search_query = self.request.GET.get("search")
        if search_query:
            protocols = protocols.filter(
                Q(animal_identification__icontains=search_query)
                | Q(temporary_code__icontains=search_query)
                | Q(protocol_number__icontains=search_query)
                | Q(presumptive_diagnosis__icontains=search_query)
            )

        return protocols

    def get_context_data(self, **kwargs):
        """Add additional context data."""
        context = super().get_context_data(**kwargs)

        # Get current filter values
        status_filter = self.request.GET.get("status")
        type_filter = self.request.GET.get("type")
        date_from = self.request.GET.get("date_from")
        date_to = self.request.GET.get("date_to")
        search_query = self.request.GET.get("search")

        # Prepare filter fields for the UI component
        filter_fields = [
            {
                "name": "search",
                "label": "Buscar",
                "type": "text",
                "placeholder": "Animal, código, diagnóstico...",
                "value": search_query,
            },
            {
                "name": "status",
                "label": "Estado",
                "type": "select",
                "placeholder": "Todos los estados",
                "choices": Protocol.Status.choices,
                "value": status_filter,
            },
            {
                "name": "type",
                "label": "Tipo",
                "type": "select",
                "placeholder": "Todos los tipos",
                "choices": Protocol.AnalysisType.choices,
                "value": type_filter,
            },
            {
                "name": "date_from",
                "label": "Desde",
                "type": "date",
                "value": date_from,
            },
            {
                "name": "date_to",
                "label": "Hasta",
                "type": "date",
                "value": date_to,
            },
        ]

        from accounts.work_modes import MODE_VET, get_active_work_mode

        user = self.request.user
        use_vet_labels = user.can_act_as_veterinarian and (
            not user.is_admin_user
            or get_active_work_mode(self.request) == MODE_VET
        )

        context.update(
            {
                "filter_fields": filter_fields,
                "status_choices": Protocol.Status.choices,
                "type_choices": Protocol.AnalysisType.choices,
                "is_admin_user": user.is_admin_user,
                "use_veterinarian_status_labels": use_vet_labels,
                "current_filters": {
                    "status": status_filter,
                    "type": type_filter,
                    "date_from": date_from,
                    "date_to": date_to,
                    "search": search_query,
                },
            }
        )

        return context

    def dispatch(self, request, *args, **kwargs):
        """Handle permission checks and redirects."""
        if not request.user.is_authenticated:
            return redirect("accounts:login")

        from accounts.work_modes import MODE_VET, get_active_work_mode

        # Lab-only staff go to reception; lab+vet in vet mode may open
        # "Mis Protocolos".
        if (
            request.user.is_lab_staff
            and not request.user.is_admin_user
            and not (
                request.user.can_act_as_veterinarian
                and get_active_work_mode(request) == MODE_VET
            )
        ):
            return redirect("protocols:reception")

        return super().dispatch(request, *args, **kwargs)


class ProtocolDetailView(ProtocolOwnerOrStaffMixin, DetailView):
    """
    Display detailed information about a specific protocol.
    """

    model = Protocol
    template_name = "protocols/protocol_detail.html"
    context_object_name = "protocol"

    def get_queryset(self):
        """Get protocol with related objects."""
        return Protocol.objects.select_related(
            "veterinarian__user",
            "veterinarian__address",
            "billing",
            "created_by",
            "cytology_sample",
            "histopathology_sample",
            "work_order",
        ).prefetch_related(
            "status_history",
            "reception_logs",
            "processing_logs",
            "reports__images__cassette",
            "reports__images__slide",
        )

    def get_context_data(self, **kwargs):
        """Add additional context data."""
        context = super().get_context_data(**kwargs)
        protocol = self.object

        action_context = build_protocol_detail_action_context(
            self.request.user, protocol, self.request
        )
        status_history = build_status_history_for_user(
            self.request.user, protocol
        )

        sample = None
        if hasattr(protocol, "cytology_sample"):
            sample = protocol.cytology_sample
        elif hasattr(protocol, "histopathology_sample"):
            sample = protocol.histopathology_sample

        context.update(
            {
                "status_history": status_history,
                "sample": sample,
                **action_context,
                **build_protocol_processing_context(
                    self.request.user,
                    protocol,
                ),
            }
        )

        return context


class ProtocolPublicDetailView(DetailView):
    """
    Display protocol details using external ID.
    Requires authentication and ownership verification.
    Reuses the same template as ProtocolDetailView for consistency.
    """

    model = Protocol
    template_name = "protocols/protocol_detail.html"
    context_object_name = "protocol"
    slug_field = "external_id"
    slug_url_kwarg = "external_id"

    def dispatch(self, request, *args, **kwargs):
        """Handle authentication and authorization checks."""
        if not request.user.is_authenticated:
            return redirect_to_login(
                request.get_full_path(),
                login_url=reverse("accounts:login"),
            )

        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        """Get protocol with related objects, filtered by user permissions."""
        queryset = Protocol.objects.select_related(
            "veterinarian__user",
            "cytology_sample",
            "histopathology_sample",
            "work_order",
        ).prefetch_related("reports")

        if self.request.user.is_lab_staff or self.request.user.is_admin_user:
            return queryset

        if self.request.user.can_act_as_veterinarian:
            try:
                veterinarian = self.request.user.veterinarian_profile
            except Veterinarian.DoesNotExist:
                return queryset.none()
            return queryset.filter(veterinarian=veterinarian)

        return queryset.none()

    def get_object(self, queryset=None):
        """Get the protocol object and verify access permissions."""
        protocol = super().get_object(queryset)

        if self.request.user.is_lab_staff or self.request.user.is_admin_user:
            return protocol

        if not self.request.user.can_act_as_veterinarian:
            raise PermissionDenied(
                "No tiene permisos para ver este protocolo."
            )

        try:
            veterinarian = self.request.user.veterinarian_profile
        except Veterinarian.DoesNotExist:
            raise PermissionDenied(
                "No tiene permisos para ver este protocolo."
            ) from None

        if protocol.veterinarian != veterinarian:
            raise PermissionDenied(
                "No tiene permisos para ver este protocolo."
            )

        return protocol

    def get_context_data(self, **kwargs):
        """Add additional context data."""
        context = super().get_context_data(**kwargs)
        protocol = self.object

        status_history = (
            protocol.status_history.all()
            .select_related("changed_by")
            .order_by("-changed_at")
        )

        sample = None
        if hasattr(protocol, "cytology_sample"):
            sample = protocol.cytology_sample
        elif hasattr(protocol, "histopathology_sample"):
            sample = protocol.histopathology_sample

        context.update(
            {
                "status_history": status_history,
                "sample": sample,
                **build_protocol_detail_action_context(
                    self.request.user, protocol, self.request
                ),
            }
        )

        return context


def _add_protocol_breed_context(context):
    """Add breed catalog JSON for species-dependent select fields."""
    context["breeds_by_species"] = BREEDS_BY_SPECIES
    return context


LAB_VET_SEARCH_PAGE_SIZE = 20


class ProtocolCreateCytologyView(VeterinarianProfileCompleteMixin, CreateView):
    """
    Create a new cytology protocol (draft; admin approval not required).
    """

    form_class = CytologyProtocolForm
    template_name = "protocols/protocol_form.html"

    def get_form_kwargs(self):
        """Get form kwargs, excluding instance for non-ModelForm."""
        kwargs = super().get_form_kwargs()
        kwargs.pop("instance", None)  # Remove instance for forms.Form
        kwargs["veterinarian"] = self.request.user.veterinarian_profile
        return kwargs

    def get_success_url(self):
        """Redirect to protocol detail after successful creation."""
        return reverse(
            "protocols:protocol_detail", kwargs={"pk": self.object.pk}
        )

    def form_valid(self, form):
        """Save the protocol with the current veterinarian."""
        # Middleware ensures veterinarian profile exists
        veterinarian = self.request.user.veterinarian_profile

        self.object = form.save(veterinarian=veterinarian)
        messages.success(
            self.request,
            _(
                "Protocolo de citología creado exitosamente. Puede enviarlo cuando esté listo."
            ),
        )
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        """Add analysis type to context."""
        context = super().get_context_data(**kwargs)
        context["analysis_type"] = "cytology"
        return _add_protocol_breed_context(context)


class ProtocolCreateHistopathologyView(
    VeterinarianProfileCompleteMixin, CreateView
):
    """
    Create a new histopathology protocol (draft; admin approval not required).
    """

    form_class = HistopathologyProtocolForm
    template_name = "protocols/protocol_form.html"

    def get_form_kwargs(self):
        """Get form kwargs, excluding instance for non-ModelForm."""
        kwargs = super().get_form_kwargs()
        kwargs.pop("instance", None)  # Remove instance for forms.Form
        kwargs["veterinarian"] = self.request.user.veterinarian_profile
        return kwargs

    def get_success_url(self):
        """Redirect to protocol detail after successful creation."""
        return reverse(
            "protocols:protocol_detail", kwargs={"pk": self.object.pk}
        )

    def form_valid(self, form):
        """Save the protocol with the current veterinarian."""
        # Middleware ensures veterinarian profile exists
        veterinarian = self.request.user.veterinarian_profile

        self.object = form.save(veterinarian=veterinarian)
        messages.success(
            self.request,
            _(
                "Protocolo de histopatología creado exitosamente. Puede enviarlo cuando esté listo."
            ),
        )
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        """Add analysis type to context."""
        context = super().get_context_data(**kwargs)
        context["analysis_type"] = "histopathology"
        return _add_protocol_breed_context(context)


class LabProtocolVeterinarianSessionMixin:
    """
    Require a verified veterinarian selected in session for lab create flow.
    """

    selected_veterinarian = None

    def dispatch(self, request, *args, **kwargs):
        """Redirect to search when no eligible veterinarian is in session."""
        self.selected_veterinarian = get_lab_protocol_veterinarian(
            request.session
        )
        if self.selected_veterinarian is None:
            messages.warning(
                request,
                _("Debe seleccionar un veterinario comitente habilitado."),
            )
            return redirect("protocols:lab_protocol_search")
        return super().dispatch(request, *args, **kwargs)


class LabProtocolVeterinarianSearchView(StaffRequiredMixin, View):
    """
    Search and select a verified veterinarian for delegated protocol creation.
    """

    template_name = "protocols/lab_protocol_veterinarian_search.html"

    def get(self, request):
        """Show search form and paginated veterinarian list."""
        form = LabVeterinarianSearchForm(request.GET or None)
        return render(
            request, self.template_name, self._build_context(request, form)
        )

    def post(self, request):
        """Select a veterinarian or run a new search."""
        veterinarian_id = request.POST.get("veterinarian_id")
        if veterinarian_id:
            return self._select_veterinarian(request, veterinarian_id)

        form = LabVeterinarianSearchForm(request.POST)
        return render(
            request, self.template_name, self._build_context(request, form)
        )

    def _build_context(self, request, form):
        """Build template context with paginated veterinarian results."""
        queryset = self._get_veterinarians_queryset(form)
        paginator = Paginator(queryset, LAB_VET_SEARCH_PAGE_SIZE)
        page_number = request.GET.get("page", 1)

        try:
            page_obj = paginator.page(page_number)
        except PageNotAnInteger:
            page_obj = paginator.page(1)
        except EmptyPage:
            page_obj = paginator.page(paginator.num_pages)

        query = ""
        if form.is_valid():
            query = (form.cleaned_data.get("query") or "").strip()

        return {
            "form": form,
            "page_obj": page_obj,
            "veterinarians": page_obj.object_list,
            "is_search": bool(query),
            "total_count": paginator.count,
        }

    def _get_veterinarians_queryset(self, form):
        """Return full or filtered enabled veterinarians queryset."""
        if form.is_valid():
            query = (form.cleaned_data.get("query") or "").strip()
            if query:
                return search_enabled_veterinarians(query)

        return get_enabled_veterinarians_queryset()

    def _select_veterinarian(self, request, veterinarian_id):
        """Store selected veterinarian in session and continue flow."""
        veterinarian = (
            get_enabled_veterinarians_queryset()
            .filter(pk=veterinarian_id)
            .first()
        )
        if veterinarian is None:
            messages.error(
                request,
                _(
                    "El veterinario seleccionado no está habilitado. "
                    "Debe tener email verificado y estar aprobado por "
                    "un administrador."
                ),
            )
            return redirect("protocols:lab_protocol_search")

        set_lab_protocol_veterinarian(request.session, veterinarian)
        return redirect("protocols:lab_protocol_select_type")


class LabProtocolSelectTypeView(
    StaffRequiredMixin, LabProtocolVeterinarianSessionMixin, TemplateView
):
    """
    Select cytology or histopathology for lab-delegated protocol creation.
    """

    template_name = "protocols/lab_protocol_select_type.html"

    def get_context_data(self, **kwargs):
        """Add selected veterinarian to template context."""
        context = super().get_context_data(**kwargs)
        context["selected_veterinarian"] = self.selected_veterinarian
        return context


class LabProtocolCreateCytologyView(
    StaffRequiredMixin, LabProtocolVeterinarianSessionMixin, CreateView
):
    """
    Create a cytology protocol on behalf of a selected veterinarian.
    """

    form_class = CytologyProtocolForm
    template_name = "protocols/protocol_form.html"

    def get_form_kwargs(self):
        """Get form kwargs, excluding instance for non-ModelForm."""
        kwargs = super().get_form_kwargs()
        kwargs.pop("instance", None)
        kwargs["veterinarian"] = self.selected_veterinarian
        return kwargs

    def get_success_url(self):
        """Redirect to protocol detail after successful creation."""
        clear_lab_protocol_veterinarian(self.request.session)
        return reverse(
            "protocols:protocol_detail", kwargs={"pk": self.object.pk}
        )

    def form_valid(self, form):
        """Save protocol for the selected veterinarian and audit creator."""
        veterinarian = self.selected_veterinarian

        self.object = form.save(veterinarian=veterinarian)
        self.object.created_by = self.request.user
        self.object.save(update_fields=["created_by"])

        ProtocolStatusHistory.log_status_change(
            protocol=self.object,
            new_status=Protocol.Status.DRAFT,
            changed_by=self.request.user,
            description="Cargado por personal de laboratorio",
        )

        messages.success(
            self.request,
            _(
                "Protocolo de citología creado para %(vet)s. "
                "Puede enviarlo cuando esté listo."
            )
            % {"vet": veterinarian.get_full_name()},
        )
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        """Add lab create context for the shared protocol form."""
        context = super().get_context_data(**kwargs)
        context["analysis_type"] = "cytology"
        context["is_lab_create"] = True
        context["selected_veterinarian"] = self.selected_veterinarian
        context["cancel_url"] = reverse("protocols:lab_protocol_select_type")
        return _add_protocol_breed_context(context)


class LabProtocolCreateHistopathologyView(
    StaffRequiredMixin, LabProtocolVeterinarianSessionMixin, CreateView
):
    """
    Create a histopathology protocol on behalf of a selected veterinarian.
    """

    form_class = HistopathologyProtocolForm
    template_name = "protocols/protocol_form.html"

    def get_form_kwargs(self):
        """Get form kwargs, excluding instance for non-ModelForm."""
        kwargs = super().get_form_kwargs()
        kwargs.pop("instance", None)
        kwargs["veterinarian"] = self.selected_veterinarian
        return kwargs

    def get_success_url(self):
        """Redirect to protocol detail after successful creation."""
        clear_lab_protocol_veterinarian(self.request.session)
        return reverse(
            "protocols:protocol_detail", kwargs={"pk": self.object.pk}
        )

    def form_valid(self, form):
        """Save protocol for the selected veterinarian and audit creator."""
        veterinarian = self.selected_veterinarian

        self.object = form.save(veterinarian=veterinarian)
        self.object.created_by = self.request.user
        self.object.save(update_fields=["created_by"])

        ProtocolStatusHistory.log_status_change(
            protocol=self.object,
            new_status=Protocol.Status.DRAFT,
            changed_by=self.request.user,
            description="Cargado por personal de laboratorio",
        )

        messages.success(
            self.request,
            _(
                "Protocolo de histopatología creado para %(vet)s. "
                "Puede enviarlo cuando esté listo."
            )
            % {"vet": veterinarian.get_full_name()},
        )
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        """Add lab create context for the shared protocol form."""
        context = super().get_context_data(**kwargs)
        context["analysis_type"] = "histopathology"
        context["is_lab_create"] = True
        context["selected_veterinarian"] = self.selected_veterinarian
        context["cancel_url"] = reverse("protocols:lab_protocol_select_type")
        return _add_protocol_breed_context(context)


class ProtocolEditView(ProtocolOwnerOrStaffMixin, UpdateView):
    """
    Edit an existing protocol.
    """

    model = Protocol
    form_class = ProtocolEditForm
    template_name = "protocols/protocol_edit.html"

    def get_queryset(self):
        """Prefetch billing for edit form initials."""
        return Protocol.objects.select_related(
            "veterinarian__user",
            "veterinarian__address",
            "billing",
            "cytology_sample",
            "histopathology_sample",
        )

    def dispatch(self, request, *args, **kwargs):
        """Check if protocol can be edited before processing the request."""
        self.object = self.get_object()

        # Check if protocol is editable - only draft protocols can be edited
        if not self.object.is_editable:
            messages.warning(
                request,
                _("Solo los protocolos en borrador pueden ser editados."),
            )
            return redirect("protocols:protocol_detail", pk=self.object.pk)

        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Add protocol and sample forms to context."""
        context = super().get_context_data(**kwargs)
        protocol = self.object

        # Add protocol form as protocol_form for template compatibility
        context["protocol_form"] = context["form"]

        # Add sample form based on analysis type
        if protocol.analysis_type == Protocol.AnalysisType.CYTOLOGY:
            from protocols.forms import CytologySampleEditForm

            try:
                sample = protocol.cytology_sample
                context["sample_form"] = CytologySampleEditForm(
                    instance=sample
                )
            except protocol.cytology_sample.RelatedObjectDoesNotExist:
                context["sample_form"] = CytologySampleEditForm()
        else:  # HISTOPATHOLOGY
            from protocols.forms import HistopathologySampleEditForm

            try:
                sample = protocol.histopathology_sample
                context["sample_form"] = HistopathologySampleEditForm(
                    instance=sample
                )
            except protocol.histopathology_sample.RelatedObjectDoesNotExist:
                context["sample_form"] = HistopathologySampleEditForm()

        # Add analysis type for template
        context["analysis_type"] = protocol.analysis_type

        return _add_protocol_breed_context(context)

    def get_success_url(self):
        """Redirect to protocol detail after successful update."""
        return reverse(
            "protocols:protocol_detail", kwargs={"pk": self.object.pk}
        )

    def form_valid(self, form):
        """Save the protocol and show success message."""
        response = super().form_valid(form)
        messages.success(
            self.request,
            _("Protocolo actualizado exitosamente."),
        )
        return response


class ProtocolDeleteView(ProtocolOwnerOrStaffMixin, DeleteView):
    """
    Delete a protocol.
    """

    model = Protocol
    template_name = "protocols/protocol_confirm_delete.html"

    def get_success_url(self):
        """Redirect to protocol list after successful deletion."""
        return reverse("protocols:protocol_list")

    def delete(self, request, *args, **kwargs):
        """Delete the protocol and show success message."""
        response = super().delete(request, *args, **kwargs)
        messages.success(
            self.request,
            _("Protocolo eliminado exitosamente."),
        )
        return response


class ReceptionPendingView(StaffRequiredMixin, ListView):
    """
    Display list of protocols pending reception with filtering capabilities.
    """

    model = Protocol
    template_name = "protocols/reception_pending.html"
    context_object_name = "protocols"

    def get_queryset(self):
        """Get protocols pending reception with optional filtering."""

        # Get base queryset
        protocols = Protocol.objects.filter(
            status=Protocol.Status.SUBMITTED
        ).select_related(
            "veterinarian__user",
            "cytology_sample",
            "histopathology_sample",
        )

        # Apply filters based on GET parameters
        temporal_code = self.request.GET.get("temporal_code", "").strip()
        analysis_type = self.request.GET.get("analysis_type", "").strip()
        veterinarian_license = self.request.GET.get(
            "veterinarian_license", ""
        ).strip()
        animal_name = self.request.GET.get("animal_name", "").strip()

        # Filter by temporal code (case-insensitive partial match)
        if temporal_code:
            protocols = protocols.filter(
                temporary_code__icontains=temporal_code
            )

        # Filter by analysis type
        if analysis_type:
            protocols = protocols.filter(analysis_type=analysis_type)

        # Filter by veterinarian identifier (license_number, cuil_cuit, or dni)
        if veterinarian_license:
            protocols = protocols.filter(
                Q(veterinarian__license_number__icontains=veterinarian_license)
                | Q(veterinarian__cuil_cuit__icontains=veterinarian_license)
                | Q(veterinarian__dni__icontains=veterinarian_license)
            )

        # Filter by animal name (case-insensitive partial match)
        if animal_name:
            protocols = protocols.filter(
                animal_identification__icontains=animal_name
            )

        # Order by submission date
        protocols = protocols.order_by("submission_date")

        # Calculate days pending for each protocol
        for protocol in protocols:
            days_pending = (date.today() - protocol.submission_date).days
            protocol.days_pending = days_pending

        return protocols

    def get_context_data(self, **kwargs):
        """Add filter form to context."""
        context = super().get_context_data(**kwargs)

        filter_form = ReceptionPendingFilterForm(self.request.GET)
        context["filter_form"] = filter_form

        # Check if any filters are active
        has_active_filters = any(
            [
                self.request.GET.get("temporal_code", "").strip(),
                self.request.GET.get("analysis_type", "").strip(),
                self.request.GET.get("veterinarian_license", "").strip(),
                self.request.GET.get("animal_name", "").strip(),
            ]
        )
        context["has_active_filters"] = has_active_filters

        return context


class ReceptionHistoryView(StaffRequiredMixin, ListView):
    """
    Display list of reception logs with filtering capabilities.
    """

    model = ReceptionLog
    template_name = "protocols/reception_history.html"
    context_object_name = "logs"
    paginate_by = 20

    def get_queryset(self):
        """Get reception logs with optional filtering."""

        # Get base queryset
        logs = ReceptionLog.objects.select_related(
            "protocol__veterinarian__user",
            "protocol__cytology_sample",
            "protocol__histopathology_sample",
            "user",
        )

        # Apply filters based on GET parameters
        protocol_code = self.request.GET.get("protocol_code", "").strip()
        analysis_type = self.request.GET.get("analysis_type", "").strip()
        veterinarian_license = self.request.GET.get(
            "veterinarian_license", ""
        ).strip()
        animal_name = self.request.GET.get("animal_name", "").strip()
        reception_date_from = self.request.GET.get(
            "reception_date_from", ""
        ).strip()
        reception_date_to = self.request.GET.get(
            "reception_date_to", ""
        ).strip()

        # Filter by protocol code (search both temporary and final codes)
        if protocol_code:
            logs = logs.filter(
                Q(protocol__temporary_code__icontains=protocol_code)
                | Q(protocol__protocol_number__icontains=protocol_code)
            )

        # Filter by analysis type
        if analysis_type:
            logs = logs.filter(protocol__analysis_type=analysis_type)

        # Filter by veterinarian identifier (license_number, cuil_cuit, or dni)
        if veterinarian_license:
            logs = logs.filter(
                Q(
                    protocol__veterinarian__license_number__icontains=veterinarian_license
                )
                | Q(
                    protocol__veterinarian__cuil_cuit__icontains=veterinarian_license
                )
                | Q(
                    protocol__veterinarian__dni__icontains=veterinarian_license
                )
            )

        # Filter by animal name
        if animal_name:
            logs = logs.filter(
                protocol__animal_identification__icontains=animal_name
            )

        # Filter by reception date range
        if reception_date_from:
            logs = logs.filter(created_at__date__gte=reception_date_from)

        if reception_date_to:
            logs = logs.filter(created_at__date__lte=reception_date_to)

        # Order by creation date (most recent first)
        logs = logs.order_by("-created_at")

        return logs

    def get_context_data(self, **kwargs):
        """Add filter form to context."""
        context = super().get_context_data(**kwargs)
        from protocols.forms import ReceptionHistoryFilterForm

        # Initialize form with current GET parameters
        filter_form = ReceptionHistoryFilterForm(self.request.GET)
        context["filter_form"] = filter_form

        # Check if any filters are active
        has_active_filters = any(
            [
                self.request.GET.get("protocol_code", "").strip(),
                self.request.GET.get("analysis_type", "").strip(),
                self.request.GET.get("veterinarian_license", "").strip(),
                self.request.GET.get("animal_name", "").strip(),
                self.request.GET.get("reception_date_from", "").strip(),
                self.request.GET.get("reception_date_to", "").strip(),
            ]
        )
        context["has_active_filters"] = has_active_filters

        return context


class RejectedProtocolsView(StaffRequiredMixin, ListView):
    """
    Display list of rejected protocols.
    """

    model = Protocol
    template_name = "protocols/rejected_list.html"
    context_object_name = "protocols"
    paginate_by = 20

    def get_queryset(self):
        """Get rejected protocols."""
        return (
            Protocol.objects.filter(status=Protocol.Status.REJECTED)
            .select_related("veterinarian__user", "received_by")
            .order_by("-reception_date")
        )


class ProtocolSubmitView(ProtocolOwnerOrStaffMixin, View):
    """
    Submit a draft protocol.
    Generates temporary code and changes status to SUBMITTED.

    Veterinarians must be admin-approved before submitting (drafts are OK).
    """

    def post(self, request, *args, **kwargs):
        """Handle protocol submission with service integration."""
        protocol = self.get_object()

        if request.user.can_act_as_veterinarian:
            veterinarian = Veterinarian.objects.filter(
                user=request.user
            ).first()
            if veterinarian is None or not veterinarian.is_verified:
                return redirect("accounts:veterinarian_pending_approval")

        try:
            protocol.submit()

            if request.user.is_lab_staff:
                description = "Protocolo enviado por personal de laboratorio"
            else:
                description = "Protocol submitted by veterinarian"

            ProtocolStatusHistory.log_status_change(
                protocol=protocol,
                new_status=Protocol.Status.SUBMITTED,
                changed_by=request.user,
                description=description,
            )

            # In-app only: vet already sees success + temporary code on screen
            from protocols.services.notification_service import (
                NotificationService,
            )

            NotificationService().create_for_protocol_submitted(protocol)

            messages.success(
                request,
                _(
                    "¡Protocolo enviado exitosamente! Código temporal: %(code)s. Por favor incluya este código con su muestra."
                )
                % {"code": protocol.temporary_code},
            )
        except ValueError as e:
            messages.error(request, str(e))

        return redirect("protocols:protocol_detail", pk=protocol.pk)

    def get_object(self):
        """Get the protocol object."""
        return get_object_or_404(Protocol, pk=self.kwargs["pk"])


class ReceptionDetailView(StaffRequiredMixin, DetailView):
    """
    Show reception confirmation and label printing options.
    """

    model = Protocol
    template_name = "protocols/reception_detail.html"
    context_object_name = "protocol"

    def get_queryset(self):
        """Get protocol with related objects."""
        return Protocol.objects.select_related(
            "veterinarian__user",
            "cytology_sample",
            "histopathology_sample",
        )

    def get_context_data(self, **kwargs):
        """Add processing link when the sample is ready for lab processing."""
        context = super().get_context_data(**kwargs)
        protocol = self.object
        context["can_view_protocol_processing"] = (
            user_can_view_protocol_processing(self.request.user, protocol)
        )
        return context


class ProcessingDashboardView(StaffRequiredMixin, TemplateView):
    """
    Display processing dashboard with statistics and queue information.
    """

    template_name = "protocols/processing/dashboard.html"

    def get_context_data(self, **kwargs):
        """Add processing statistics to context."""
        context = super().get_context_data(**kwargs)

        # Get received protocols that need processing
        protocols_received = (
            Protocol.objects.filter(status=Protocol.Status.RECEIVED)
            .select_related(
                "veterinarian__user",
                "cytology_sample",
                "histopathology_sample",
            )
            .count()
        )

        # Get protocols currently in processing
        protocols_processing = (
            Protocol.objects.filter(status=Protocol.Status.PROCESSING)
            .select_related(
                "veterinarian__user",
                "cytology_sample",
                "histopathology_sample",
            )
            .count()
        )

        # Get protocols ready for analysis
        protocols_ready = Protocol.objects.filter(
            status=Protocol.Status.READY
        ).count()

        # Get cassettes by status
        cassettes_pending = Cassette.objects.filter(
            estado=Cassette.Status.PENDIENTE
        ).count()
        cassettes_processing = Cassette.objects.filter(
            estado=Cassette.Status.EN_PROCESO
        ).count()
        cassettes_completed = Cassette.objects.filter(
            estado=Cassette.Status.COMPLETADO
        ).count()

        # Get slides by status
        slides_pending = Slide.objects.filter(
            estado=Slide.Status.PENDIENTE
        ).count()
        slides_mounted = Slide.objects.filter(
            estado=Slide.Status.MONTADO
        ).count()
        slides_stained = Slide.objects.filter(
            estado=Slide.Status.COLOREADO
        ).count()
        slides_ready = Slide.objects.filter(estado=Slide.Status.LISTO).count()

        # Recent processing activity
        recent_logs = ProcessingLog.objects.select_related(
            "protocol",
            "cassette",
            "slide",
            "usuario",
        ).order_by("-created_at")[:10]

        context.update(
            {
                "protocols_received": protocols_received,
                "protocols_processing": protocols_processing,
                "protocols_ready": protocols_ready,
                "cassettes_pending": cassettes_pending,
                "cassettes_processing": cassettes_processing,
                "cassettes_completed": cassettes_completed,
                "slides_pending": slides_pending,
                "slides_mounted": slides_mounted,
                "slides_stained": slides_stained,
                "slides_ready": slides_ready,
                "recent_logs": recent_logs,
            }
        )

        return context


class ProcessingQueueView(StaffRequiredMixin, ListView):
    """
    Display processing queue with protocols ready for processing.
    """

    model = Protocol
    template_name = "protocols/processing/queue.html"
    context_object_name = "protocols"
    paginate_by = 20

    def get_queryset(self):
        """Get protocols in processing queue with filtering."""
        # Get filter parameters
        analysis_type = self.request.GET.get("type", "all")
        status_filter = self.request.GET.get("status", "all")

        # Base queryset - received and processing protocols
        protocols = (
            Protocol.objects.filter(
                status__in=[
                    Protocol.Status.RECEIVED,
                    Protocol.Status.PROCESSING,
                ]
            )
            .select_related(
                "veterinarian__user",
                "cytology_sample",
                "histopathology_sample",
            )
            .prefetch_related(
                "slides",
                "histopathology_sample__cassettes",
            )
            .order_by("reception_date")
        )

        # Apply type filter
        if analysis_type != "all":
            protocols = protocols.filter(analysis_type=analysis_type)

        # Apply status filter
        if status_filter != "all":
            protocols = protocols.filter(status=status_filter)

        for protocol in protocols:
            self._annotate_protocol_queue_flags(protocol)

        return protocols

    def _annotate_protocol_queue_flags(self, protocol):
        """Attach queue display flags for cassettes, slides, and quick actions."""
        protocol.days_in_process = (
            (date.today() - protocol.reception_date.date()).days
            if protocol.reception_date
            else 0
        )

        slides = list(protocol.slides.all())
        protocol.slides_count = len(slides)
        protocol.slides_ready = sum(
            1 for slide in slides if slide.estado == Slide.Status.LISTO
        )
        protocol.missing_slides = protocol.slides_count == 0
        protocol.needs_cassettes = False
        protocol.needs_slides = False
        protocol.cassettes_count = 0
        protocol.cassettes_completed = 0

        if protocol.analysis_type != Protocol.AnalysisType.HISTOPATHOLOGY:
            return

        cassettes = (
            list(protocol.histopathology_sample.cassettes.all())
            if hasattr(protocol, "histopathology_sample")
            else []
        )
        protocol.cassettes_count = len(cassettes)
        protocol.cassettes_completed = sum(
            1
            for cassette in cassettes
            if cassette.estado == Cassette.Status.COMPLETADO
        )
        protocol.needs_cassettes = protocol.cassettes_count == 0
        protocol.needs_slides = (
            not protocol.needs_cassettes and protocol.missing_slides
        )

    def get_context_data(self, **kwargs):
        """Add filter context."""
        context = super().get_context_data(**kwargs)

        # Get current filter values
        analysis_type = self.request.GET.get("type", "all")
        status_filter = self.request.GET.get("status", "all")

        # Prepare filter fields for the UI component
        filter_fields = [
            {
                "name": "type",
                "label": "Tipo",
                "type": "select",
                "placeholder": "Todos los tipos",
                "choices": [
                    ("all", "Todos"),
                    ("cytology", "Citología"),
                    ("histopathology", "Histopatología"),
                ],
                "value": analysis_type,
            },
            {
                "name": "status",
                "label": "Estado",
                "type": "select",
                "placeholder": "Todos los estados",
                "choices": [
                    ("all", "Todos"),
                    ("received", "Recibido"),
                    ("processing", "En procesamiento"),
                ],
                "value": status_filter,
            },
        ]

        context.update(
            {
                "filter_fields": filter_fields,
                "current_filters": {
                    "type": analysis_type,
                    "status": status_filter,
                },
            }
        )

        return context


class ProtocolProcessingStatusView(StaffRequiredMixin, View):
    """Legacy URL: redirect to registration or protocol detail summary."""

    def get(self, request, *args, **kwargs):
        """Send staff to the right processing screen for this protocol."""
        protocol = get_object_or_404(Protocol, pk=kwargs["pk"])

        if (
            protocol.analysis_type == Protocol.AnalysisType.HISTOPATHOLOGY
            and protocol.status
            in (Protocol.Status.RECEIVED, Protocol.Status.PROCESSING)
        ):
            return redirect(sample_register_url(protocol))

        return redirect(protocol_detail_processing_url(protocol))


def _parse_cytology_slide_observations_from_post(request, protocol):
    """
    Extract per-slide observation fields from a mark-ready POST (cytology only).

    Args:
        request: HTTP request
        protocol: Protocol being closed

    Returns:
        dict[int, str] | None: Slide PK to text, or None for non-cytology
    """
    if protocol.analysis_type != Protocol.AnalysisType.CYTOLOGY:
        return None

    observations = {}
    prefix = "slide_observaciones_"
    for key, value in request.POST.items():
        if not key.startswith(prefix):
            continue
        try:
            slide_id = int(key.removeprefix(prefix))
        except ValueError:
            continue
        observations[slide_id] = value
    return observations


class ProtocolMarkReadyView(StaffRequiredMixin, View):
    """Mark protocol technical processing complete (READY for diagnosis)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.processing_service = ProtocolProcessingService()

    def post(self, request, *args, **kwargs):
        """Transition protocol to READY and redirect to processing status."""
        protocol = get_object_or_404(Protocol, pk=self.kwargs["pk"])

        if protocol.status == Protocol.Status.REJECTED:
            messages.error(
                request,
                _(
                    "No se puede procesar un protocolo rechazado. "
                    "Cambie el estado primero."
                ),
            )
            return redirect(protocol_detail_processing_url(protocol))

        success, error_message = (
            self.processing_service.mark_ready_for_diagnosis(
                protocol,
                request.user,
                slide_observations=_parse_cytology_slide_observations_from_post(
                    request, protocol
                ),
            )
        )

        if success:
            messages.success(
                request,
                _("Protocolo %(number)s marcado como listo para diagnóstico.")
                % {"number": protocol.protocol_number},
            )
        else:
            messages.error(request, error_message)

        return redirect(protocol_detail_processing_url(protocol))


class CassetteProcessingHistoryView(StaffRequiredMixin, DetailView):
    """Processing timeline and audit log for a single cassette."""

    model = Cassette
    template_name = "protocols/processing/cassette_processing_history.html"
    context_object_name = "cassette"
    pk_url_kwarg = "cassette_pk"

    def get_queryset(self):
        """Load cassette with protocol for navigation."""
        return Cassette.objects.select_related(
            "histopathology_sample__protocol__veterinarian__user"
        )

    def get_context_data(self, **kwargs):
        """Add protocol and processing logs for this cassette."""
        context = super().get_context_data(**kwargs)
        protocol = self.object.histopathology_sample.protocol
        processing_logs = (
            ProcessingLog.objects.filter(cassette=self.object)
            .select_related("usuario")
            .order_by("created_at")
        )
        context.update(
            {
                "protocol": protocol,
                "processing_logs": processing_logs,
            }
        )
        return context


class SlideProcessingHistoryView(StaffRequiredMixin, DetailView):
    """Processing timeline and audit log for a single slide."""

    model = Slide
    template_name = "protocols/processing/slide_processing_history.html"
    context_object_name = "slide"
    pk_url_kwarg = "slide_pk"

    def get_queryset(self):
        """Load slide with protocol and cassette links."""
        return Slide.objects.select_related(
            "protocol__veterinarian__user"
        ).prefetch_related("cassette_slides__cassette")

    def get_context_data(self, **kwargs):
        """Add protocol and processing logs for this slide."""
        context = super().get_context_data(**kwargs)
        processing_logs = (
            ProcessingLog.objects.filter(slide=self.object)
            .select_related("usuario")
            .order_by("created_at")
        )
        context.update(
            {
                "protocol": self.object.protocol,
                "processing_logs": processing_logs,
            }
        )
        return context


class SampleRegistrationView(StaffRequiredMixin, View):
    """
    Unified histopathology sample registration: cassettes and slides in one step.
    """

    template_name = "protocols/processing/sample_register.html"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.processing_service = ProtocolProcessingService()

    def get(self, request, *args, **kwargs):
        """Show dedicated registration form for cassettes and slides."""
        protocol = self._get_protocol()
        if protocol is None:
            return redirect(
                "protocols:protocol_detail",
                pk=self.kwargs["protocol_pk"],
            )

        if protocol.analysis_type == Protocol.AnalysisType.CYTOLOGY:
            messages.info(
                request,
                _(
                    "Los portaobjetos de citología se registran al confirmar "
                    "la recepción de la muestra."
                ),
            )
            return redirect(protocol_detail_processing_url(protocol))

        return render(
            request,
            self.template_name,
            self._build_context(protocol),
        )

    def post(self, request, *args, **kwargs):
        """Create cassettes and slides atomically."""
        protocol = self._get_protocol()
        if protocol is None:
            return redirect(
                "protocols:protocol_detail",
                pk=self.kwargs["protocol_pk"],
            )

        if protocol.analysis_type == Protocol.AnalysisType.CYTOLOGY:
            messages.info(
                request,
                _(
                    "Los portaobjetos de citología se registran al confirmar "
                    "la recepción de la muestra."
                ),
            )
            return redirect(protocol_detail_processing_url(protocol))

        try:
            cassette_rows = self._parse_cassette_rows(request)
            slide_rows = self._parse_slide_rows(request)
            existing_slide_updates = self._parse_existing_slide_updates(
                request, protocol
            )
            self._validate_registration_rows(
                protocol,
                cassette_rows,
                slide_rows,
                existing_slide_updates,
            )

            with transaction.atomic():
                updated_slides = 0
                for update in existing_slide_updates:
                    slide = get_object_or_404(
                        Slide,
                        pk=update["slide_id"],
                        protocol=protocol,
                    )
                    success, error = (
                        self.processing_service.update_histopathology_slide(
                            protocol,
                            slide,
                            update,
                            request.user,
                        )
                    )
                    if not success:
                        raise ValueError(error)
                    updated_slides += 1

                created_cassettes = []
                if cassette_rows:
                    success, created_cassettes, error = (
                        self.processing_service.create_cassettes(
                            protocol, cassette_rows, request.user
                        )
                    )
                    if not success:
                        raise ValueError(error)

                if slide_rows:
                    cassette_map = self._build_cassette_reference_map(
                        protocol, created_cassettes
                    )
                    slide_payload = []
                    for row in slide_rows:
                        cassette_ids = [
                            cassette_map[ref]
                            for ref in row["cassette_refs"]
                            if ref in cassette_map
                        ]
                        if not cassette_ids:
                            raise ValueError(
                                _(
                                    "Cada portaobjetos debe tener al menos "
                                    "un cassette asignado."
                                )
                            )
                        slide_payload.append(
                            {
                                "cassette_ids": cassette_ids,
                                "tecnica_coloracion": row[
                                    "tecnica_coloracion"
                                ],
                                "observaciones": row["observaciones"],
                            }
                        )

                    success, _slides, error = (
                        self.processing_service.register_histopathology_slides(
                            protocol, slide_payload, request.user
                        )
                    )
                    if not success:
                        raise ValueError(error)

            parts = []
            if updated_slides:
                parts.append(
                    _("%(count)s portaobjetos actualizados")
                    % {"count": updated_slides}
                )
            if cassette_rows:
                parts.append(
                    _("%(count)s cassettes") % {"count": len(cassette_rows)}
                )
            if slide_rows:
                parts.append(
                    _("%(count)s portaobjetos") % {"count": len(slide_rows)}
                )
            messages.success(
                request,
                _("Registro exitoso: %(summary)s.")
                % {"summary": ", ".join(parts)},
            )

        except (ValueError, TypeError) as exc:
            messages.error(
                request,
                _("Error al registrar muestra: %(error)s")
                % {"error": str(exc)},
            )

        return redirect(sample_register_url(protocol))

    def _build_context(self, protocol):
        """Build template context for registration form."""
        context = build_sample_registration_context(protocol)
        context["protocol"] = protocol
        context["protocol_detail_processing_url"] = (
            protocol_detail_processing_url(protocol)
        )
        return context

    def _get_protocol(self):
        """Get and validate histopathology protocol."""
        protocol = get_object_or_404(
            Protocol.objects.select_related(
                "histopathology_sample",
                "veterinarian__user",
            ),
            pk=self.kwargs["protocol_pk"],
        )

        if protocol.status == Protocol.Status.REJECTED:
            messages.error(
                self.request,
                _(
                    "No se puede procesar un protocolo rechazado. "
                    "Cambie el estado primero."
                ),
            )
            return None

        if protocol.analysis_type != Protocol.AnalysisType.HISTOPATHOLOGY:
            messages.error(
                self.request,
                _("Esta pantalla es solo para protocolos de histopatología."),
            )
            return None

        if not hasattr(protocol, "histopathology_sample"):
            messages.error(
                self.request,
                _("Este protocolo no tiene muestra de histopatología."),
            )
            return None

        return protocol

    @staticmethod
    def _parse_cassette_rows(request):
        """Parse new cassette rows from POST data."""
        count = int(request.POST.get("cassette_count", 0) or 0)
        if count < 0 or count > 20:
            raise ValueError(_("Cantidad de cassettes inválida."))

        rows = []
        for index in range(count):
            material = (request.POST.get(f"material_{index}") or "").strip()
            if not material:
                raise ValueError(
                    _("Debe describir el material de cada cassette nuevo.")
                )
            rows.append(
                {
                    "material": material,
                    "observaciones": request.POST.get(
                        f"observaciones_{index}", ""
                    ),
                }
            )
        return rows

    @staticmethod
    def _parse_slide_rows(request):
        """Parse slide rows from POST data."""
        count = int(request.POST.get("slide_count", 0) or 0)
        if count < 0 or count > 50:
            raise ValueError(_("Cantidad de portaobjetos inválida."))

        general_comments = request.POST.get("comments", "")
        rows = []
        for index in range(count):
            cassette_refs = request.POST.getlist(f"slide_{index}_cassettes")
            if not cassette_refs:
                continue

            row_observaciones = request.POST.get(
                f"slide_{index}_observaciones", ""
            )
            rows.append(
                {
                    "cassette_refs": cassette_refs,
                    "tecnica_coloracion": request.POST.get(
                        f"slide_{index}_coloracion", ""
                    ),
                    "observaciones": row_observaciones or general_comments,
                }
            )

        if count > 0 and not rows:
            raise ValueError(
                _(
                    "Cada portaobjetos debe tener al menos un cassette "
                    "seleccionado."
                )
            )
        return rows

    @staticmethod
    def _parse_existing_slide_updates(request, protocol):
        """Parse updates for existing histopathology slides from POST data."""
        updates = []
        for slide_id in request.POST.getlist("existing_slide_ids"):
            try:
                slide_pk = int(slide_id)
            except (TypeError, ValueError):
                continue

            cassette_refs = request.POST.getlist(
                f"existing_slide_{slide_pk}_cassettes"
            )
            cassette_ids = []
            for ref in cassette_refs:
                if ref.startswith("existing_"):
                    try:
                        cassette_ids.append(int(ref.split("_", 1)[1]))
                    except (TypeError, ValueError):
                        continue

            updates.append(
                {
                    "slide_id": slide_pk,
                    "cassette_ids": cassette_ids,
                    "tecnica_coloracion": request.POST.get(
                        f"existing_slide_{slide_pk}_coloracion",
                        "",
                    ),
                    "observaciones": request.POST.get(
                        f"existing_slide_{slide_pk}_observaciones",
                        "",
                    ),
                }
            )

        if updates and not protocol.slides.filter(
            pk__in=[item["slide_id"] for item in updates]
        ).count() == len(updates):
            raise ValueError(_("Uno o más portaobjetos no son válidos."))

        return updates

    @staticmethod
    def _validate_registration_rows(
        protocol, cassette_rows, slide_rows, existing_slide_updates=None
    ):
        """Validate that POST includes meaningful registration data."""
        existing_slide_updates = existing_slide_updates or []
        has_existing_cassettes = (
            hasattr(protocol, "histopathology_sample")
            and protocol.histopathology_sample.cassettes.exists()
        )

        if not cassette_rows and not slide_rows and not existing_slide_updates:
            raise ValueError(_("Debe registrar al menos un cassette o slide."))

        if not has_existing_cassettes and not cassette_rows:
            raise ValueError(_("Debe crear al menos un cassette."))

        if not has_existing_cassettes and not slide_rows:
            raise ValueError(_("Debe registrar al menos un portaobjetos."))

    @staticmethod
    def _build_cassette_reference_map(protocol, created_cassettes):
        """Map form cassette refs (existing_ID / new_INDEX) to database IDs."""
        cassette_map = {}
        for cassette in protocol.histopathology_sample.cassettes.all():
            cassette_map[f"existing_{cassette.id}"] = cassette.id
        for index, cassette in enumerate(created_cassettes):
            cassette_map[f"new_{index}"] = cassette.id
        return cassette_map


class CassetteCreateView(StaffRequiredMixin, View):
    """
    Legacy URL — redirects to unified sample registration.
    """

    def get(self, request, *args, **kwargs):
        return redirect(
            "protocols:sample_register",
            protocol_pk=self.kwargs["protocol_pk"],
        )

    def post(self, request, *args, **kwargs):
        view = SampleRegistrationView.as_view()
        return view(request, protocol_pk=self.kwargs["protocol_pk"])


class SlideRegisterView(StaffRequiredMixin, View):
    """
    Legacy URL — redirects to unified sample registration.
    """

    def get(self, request, *args, **kwargs):
        return redirect(
            "protocols:sample_register",
            protocol_pk=self.kwargs["protocol_pk"],
        )

    def post(self, request, *args, **kwargs):
        view = SampleRegistrationView.as_view()
        return view(request, protocol_pk=self.kwargs["protocol_pk"])


class ReceptionConfirmView(StaffRequiredMixin, FormView):
    """
    Confirm reception of a protocol and assign final protocol number.
    """

    form_class = ReceptionForm
    template_name = "protocols/reception_confirm.html"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reception_service = ProtocolReceptionService()
        self.email_service = EmailNotificationService()

    def get_success_url(self):
        """Redirect to reception detail after successful confirmation."""
        return reverse(
            "protocols:reception_detail", kwargs={"pk": self.kwargs["pk"]}
        )

    def get(self, request, *args, **kwargs):
        """Handle GET request with protocol validation."""
        protocol = self.get_protocol()
        if protocol is None:
            return redirect("protocols:reception")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Add protocol to context."""
        context = super().get_context_data(**kwargs)
        context["protocol"] = self.get_protocol()
        return context

    def get_form_kwargs(self):
        """Pass protocol so analysis-specific fields and validation apply."""
        kwargs = super().get_form_kwargs()
        kwargs["protocol"] = self.get_protocol()
        return kwargs

    def get_protocol(self):
        """Get and validate protocol."""
        protocol = get_object_or_404(
            Protocol.objects.select_related(
                "veterinarian__user",
                "cytology_sample",
                "histopathology_sample",
            ),
            pk=self.kwargs["pk"],
        )

        # Early return for invalid protocol status
        is_valid, error_message = (
            self.reception_service.validate_protocol_for_reception(protocol)
        )
        if not is_valid:
            messages.warning(self.request, error_message)
            return None

        return protocol

    def form_valid(self, form):
        """Process reception confirmation with early returns and service integration."""
        protocol = self.get_protocol()
        if protocol is None:
            return redirect("protocols:reception")

        # Process reception using service
        form_data = form.cleaned_data
        success, error_message = self.reception_service.process_reception(
            protocol, form_data, self.request.user
        )

        if not success:
            messages.error(
                self.request, f"Error al procesar recepción: {error_message}"
            )
            return redirect("protocols:reception")

        # Check if protocol was rejected and send appropriate email
        if protocol.status == Protocol.Status.REJECTED:
            self.email_service.send_rejection_email(protocol)
            from protocols.services.notification_service import (
                NotificationService,
            )

            NotificationService().create_for_rejection(protocol)
            messages.warning(
                self.request,
                _(
                    "Muestra rechazada. Protocolo: %(number)s. Se ha notificado al veterinario."
                )
                % {"number": protocol.protocol_number},
            )
        else:
            # Single reception notice (discrepancies included when present)
            discrepancies = form_data.get("discrepancies", "")
            self.email_service.send_reception_email(
                protocol, discrepancies=discrepancies
            )

            from protocols.services.notification_service import (
                NotificationService,
            )

            NotificationService().create_for_reception(
                protocol, discrepancies=discrepancies
            )

            messages.success(
                self.request,
                _("Muestra recibida exitosamente. Protocolo: %(number)s")
                % {"number": protocol.protocol_number},
            )

        return redirect(self.get_success_url())


class ProtocolSelectTypeView(VeterinarianProfileCompleteMixin, TemplateView):
    """
    Show a page to select the type of protocol to create.

    Draft creation is allowed before admin approval.
    """

    template_name = "protocols/protocol_select_type.html"


class ReceptionLabelPDFView(StaffRequiredMixin, View):
    """
    Generate printable labels for a received sample.
    Returns a PDF with QR code and protocol information for 39x20mm tickets.
    """

    def get(self, request, *args, **kwargs):
        """Generate PDF label."""
        protocol = self.get_protocol()

        if protocol is None:
            return redirect("protocols:reception")

        # 39x20 mm ticket paper configuration
        page_width = 39 * mm
        page_height = 20 * mm

        # Create PDF buffer
        buffer = BytesIO()
        p = canvas.Canvas(buffer, pagesize=(page_width, page_height))

        # Generate QR code
        qr_data = f"PROTOCOLO:{protocol.protocol_number}"
        qr = qrcode.QRCode(version=1, box_size=2, border=1)
        qr.add_data(qr_data)
        qr.make()

        # Create QR code image
        qr_image = qr.make_image(fill_color="black", back_color="white")
        qr_buffer = BytesIO()
        qr_image.save(qr_buffer, format="PNG")
        qr_buffer.seek(0)
        qr_image_reader = ImageReader(qr_buffer)

        # QR code size (small for 39x20mm)
        qr_size = 12 * mm
        qr_x = 1 * mm
        qr_y = 4 * mm

        # Text area
        text_x = qr_x + qr_size + 1 * mm

        # Protocol number (top line)
        protocol_text = (
            protocol.protocol_number[:8]
            if len(protocol.protocol_number) > 8
            else protocol.protocol_number
        )
        p.drawString(text_x, qr_y + qr_size - 3 * mm, protocol_text)

        # Animal ID (second line)
        animal_text = (
            protocol.animal_identification[:10]
            if len(protocol.animal_identification) > 10
            else protocol.animal_identification
        )
        p.drawString(text_x, qr_y + qr_size - 6 * mm, animal_text)

        # Species (third line)
        species_text = (
            protocol.species[:8]
            if len(protocol.species) > 8
            else protocol.species
        )
        p.drawString(text_x, qr_y + qr_size - 9 * mm, species_text)

        # Analysis type (bottom line)
        analysis_type = (
            "CT"
            if protocol.analysis_type == Protocol.AnalysisType.CYTOLOGY
            else "HP"
        )
        p.drawString(text_x, qr_y + 1 * mm, analysis_type)

        # Draw QR code
        p.drawImage(qr_image_reader, qr_x, qr_y, width=qr_size, height=qr_size)

        p.showPage()
        p.save()

        buffer.seek(0)
        filename = f"label_{protocol.protocol_number.replace(' ', '_')}.pdf"
        return FileResponse(
            buffer,
            as_attachment=True,
            filename=filename,
        )

    def get_protocol(self):
        """Get and validate protocol."""
        protocol = get_object_or_404(
            Protocol.objects.select_related(
                "veterinarian__user",
                "cytology_sample",
                "histopathology_sample",
            ),
            pk=self.kwargs["pk"],
        )

        if not protocol.protocol_number:
            messages.error(
                self.request, _("Este protocolo aún no tiene número asignado.")
            )
            return None

        return protocol


class CassetteUpdateStageView(StaffRequiredMixin, View):
    """Advance or revert a cassette processing stage."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.processing_service = ProtocolProcessingService()

    def post(self, request, *args, **kwargs):
        """Update cassette stage and redirect to protocol processing status."""
        cassette = get_object_or_404(
            Cassette.objects.select_related("histopathology_sample__protocol"),
            pk=self.kwargs["cassette_pk"],
        )
        protocol = cassette.histopathology_sample.protocol

        if protocol.status == Protocol.Status.REJECTED:
            messages.error(
                request,
                _(
                    "No se puede procesar un protocolo rechazado. "
                    "Cambie el estado primero."
                ),
            )
            return redirect(protocol_detail_processing_url(protocol))

        action = request.POST.get("action", "")
        observaciones = request.POST.get("observaciones", "")

        success, error_message = self.processing_service.update_cassette_stage(
            cassette, action, request.user, observaciones
        )

        if success:
            if action == "revert":
                messages.success(
                    request,
                    _("Cassette %(code)s: etapa revertida.")
                    % {"code": cassette.codigo_cassette},
                )
            else:
                messages.success(
                    request,
                    _("Cassette %(code)s: etapa actualizada.")
                    % {"code": cassette.codigo_cassette},
                )
        else:
            messages.error(request, error_message)

        return redirect(protocol_detail_processing_url(protocol))


class SlideUpdateStageView(StaffRequiredMixin, View):
    """Advance or revert a slide processing stage."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.processing_service = ProtocolProcessingService()

    def post(self, request, *args, **kwargs):
        """Update slide stage and redirect to protocol processing status."""
        slide = get_object_or_404(
            Slide.objects.select_related("protocol"),
            pk=self.kwargs["slide_pk"],
        )

        if slide.protocol.status == Protocol.Status.REJECTED:
            messages.error(
                request,
                _(
                    "No se puede procesar un protocolo rechazado. "
                    "Cambie el estado primero."
                ),
            )
            return redirect(protocol_detail_processing_url(slide.protocol))

        action = request.POST.get("action", "")
        observaciones = request.POST.get("observaciones", "")

        success, error_message = self.processing_service.update_slide_stage(
            slide, action, request.user, observaciones
        )

        if success:
            if action == "revert":
                messages.success(
                    request,
                    _("Portaobjetos %(code)s: etapa revertida.")
                    % {"code": slide.codigo_portaobjetos},
                )
            else:
                messages.success(
                    request,
                    _("Portaobjetos %(code)s: etapa actualizada.")
                    % {"code": slide.codigo_portaobjetos},
                )
        else:
            messages.error(request, error_message)

        return redirect(protocol_detail_processing_url(slide.protocol))


class SlideUpdateQualityView(StaffRequiredMixin, View):
    """
    Update slide quality assessment with service integration.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.processing_service = ProtocolProcessingService()

    def post(self, request, *args, **kwargs):
        """Update slide quality using service."""
        slide = get_object_or_404(Slide, pk=self.kwargs["slide_pk"])

        quality = request.POST.get("quality")
        observaciones = request.POST.get("observaciones", "")

        # Use service to update slide quality
        success, error_message = self.processing_service.update_slide_quality(
            slide, quality, observaciones
        )

        if success:
            messages.success(
                request,
                _(
                    f"Calidad de slide {slide.codigo_portaobjetos} actualizada."
                ),
            )
        else:
            messages.error(request, error_message)

        return redirect(protocol_detail_processing_url(slide.protocol))


class SlideDeleteView(StaffRequiredMixin, View):
    """Delete a histopathology slide with audit logging."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.processing_service = ProtocolProcessingService()

    def post(self, request, *args, **kwargs):
        """Delete slide if protocol is still in active processing."""
        slide = get_object_or_404(
            Slide.objects.select_related("protocol"),
            pk=self.kwargs["slide_pk"],
        )
        protocol = slide.protocol

        success, error_message = (
            self.processing_service.delete_histopathology_slide(
                protocol, slide, request.user
            )
        )

        if success:
            messages.success(
                request,
                _("Portaobjetos eliminado correctamente."),
            )
        else:
            messages.error(request, error_message)

        return redirect(sample_register_url(protocol))


class ProtocolResubmitView(StaffRequiredMixin, FormView):
    """
    Handle resubmission of rejected protocols.
    Changes status from REJECTED to SUBMITTED with a reason.
    """

    form_class = ProtocolResubmitForm
    template_name = "protocols/resubmit_form.html"

    def get_protocol(self):
        """Get and validate protocol."""
        protocol = get_object_or_404(
            Protocol.objects.select_related("veterinarian__user"),
            pk=self.kwargs["pk"],
        )

        # Validate protocol is in REJECTED status
        if protocol.status != Protocol.Status.REJECTED:
            raise ValueError("Solo se pueden reenviar protocolos rechazados")

        return protocol

    def get_context_data(self, **kwargs):
        """Add protocol to context."""
        context = super().get_context_data(**kwargs)
        context["protocol"] = self.get_protocol()
        return context

    def form_valid(self, form):
        """Process resubmission with status change and logging."""
        try:
            protocol = self.get_protocol()
            reason = form.cleaned_data["reason"]

            # Change status from REJECTED to SUBMITTED
            protocol.status = Protocol.Status.SUBMITTED
            protocol.save(update_fields=["status"])

            # Log status change
            ProtocolStatusHistory.log_status_change(
                protocol=protocol,
                new_status=Protocol.Status.SUBMITTED,
                changed_by=self.request.user,
                description=f"Protocolo reenviado desde rechazado. Motivo: {reason}",
            )

            messages.success(
                self.request,
                f"Protocolo {protocol.temporary_code} reenviado exitosamente.",
            )

            return redirect("protocols:rejected_list")

        except ValueError as e:
            messages.error(self.request, str(e))
            return redirect("protocols:rejected_list")
        except Exception as e:
            logger.error(
                f"Error resubmitting protocol {self.kwargs['pk']}: {e}"
            )
            messages.error(self.request, "Error interno del servidor")
            return redirect("protocols:rejected_list")
