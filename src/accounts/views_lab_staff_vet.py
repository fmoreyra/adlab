"""
Views to complete a Veterinarian profile for laboratory staff.
"""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views.generic import FormView

from accounts.forms_lab_staff_vet import LabStaffVeterinarianOnboardingForm
from accounts.models import AuthAuditLog
from accounts.report_access import user_requires_lab_staff_signature
from accounts.services.auth_service import AuthenticationService
from accounts.services.lab_staff_vet_onboarding import (
    get_lab_staff_needing_vet_profile,
    user_is_lab_staff_role,
)
from accounts.work_modes import (
    MODE_VET,
    set_active_work_mode,
    user_has_veterinarian_profile,
)


class CompleteLabStaffVeterinarianProfileView(
    LoginRequiredMixin, UserPassesTestMixin, FormView
):
    """
    Create a linked Veterinarian profile for lab staff (self or admin-assisted).
    """

    form_class = LabStaffVeterinarianOnboardingForm
    template_name = "accounts/complete_lab_staff_veterinarian.html"
    success_url = reverse_lazy("pages:dashboard_veterinarian")

    def test_func(self):
        """Allow admins or lab staff still missing a vet profile."""
        user = self.request.user
        if not user.is_authenticated:
            return False
        if user.is_admin_user:
            return True
        return user_is_lab_staff_role(
            user
        ) and not user_has_veterinarian_profile(user)

    def handle_no_permission(self):
        """Redirect users who cannot use this wizard."""
        messages.error(
            self.request,
            _(
                "No puede completar un perfil veterinario de laboratorio "
                "desde aquí."
            ),
        )
        return redirect("pages:dashboard")

    def get_form_kwargs(self):
        """Pass acting user into the form."""
        kwargs = super().get_form_kwargs()
        kwargs["acting_user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        """Expose whether the form is self-service."""
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context["is_self_service"] = user_is_lab_staff_role(
            user
        ) and not user_has_veterinarian_profile(user)
        context["staff_needing_vet_count"] = (
            get_lab_staff_needing_vet_profile().count()
        )
        return context

    def form_valid(self, form):
        """Persist Veterinarian profile and switch to vet mode when self."""
        try:
            user = form.save()
        except ValidationError as exc:
            form.add_error(None, exc)
            return self.form_invalid(form)
        except IntegrityError:
            form.add_error(
                None,
                _(
                    "No se pudo guardar porque algunos datos ya estaban "
                    "registrados."
                ),
            )
            return self.form_invalid(form)

        auth_service = AuthenticationService()
        AuthAuditLog.objects.create(
            user=user,
            email=user.email,
            action=AuthAuditLog.Action.USER_CREATED,
            ip_address=auth_service._get_client_ip(self.request),
            user_agent=auth_service._get_user_agent(self.request),
            details=(
                "Lab staff veterinarian profile completed by "
                f"{self.request.user.email}"
            ),
        )
        messages.success(
            self.request,
            _(
                "Perfil veterinario listo para %(email)s. "
                "Ya puede usar el modo Veterinario."
            )
            % {"email": user.email},
        )
        if user.pk == self.request.user.pk:
            set_active_work_mode(self.request, MODE_VET)
            if user_requires_lab_staff_signature(user):
                messages.info(
                    self.request,
                    _(
                        "Para usar el panel completo, cargue también su "
                        "firma digital."
                    ),
                )
                return redirect("accounts:lab_staff_signature")
            return redirect("pages:dashboard_veterinarian")
        return redirect("pages:dashboard_admin")
