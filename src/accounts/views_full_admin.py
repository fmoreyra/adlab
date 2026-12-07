"""
Views for full administrator onboarding and work-mode switching.
"""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import FormView

from accounts.forms_full_admin import FullAdministratorOnboardingForm
from accounts.mixins import AdminRequiredMixin
from accounts.models import AuthAuditLog
from accounts.services.auth_service import AuthenticationService
from accounts.work_modes import (
    MODE_LABELS,
    get_active_work_mode,
    set_active_work_mode,
)


class CreateFullAdministratorView(AdminRequiredMixin, FormView):
    """
    Wizard to create a full admin or complete missing Lab/Vet profiles.
    """

    form_class = FullAdministratorOnboardingForm
    template_name = "accounts/create_full_administrator.html"
    success_url = reverse_lazy("pages:dashboard_admin")

    def get_form_kwargs(self):
        """Pass acting admin as created_by."""
        kwargs = super().get_form_kwargs()
        kwargs["created_by"] = self.request.user
        return kwargs

    def form_valid(self, form):
        """Persist onboarding and audit the action."""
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
                f"Full administrator onboarded by {self.request.user.email}"
            ),
        )
        messages.success(
            self.request,
            _(
                "Administrador completo listo: %(email)s. "
                "Perfiles de laboratorio y/o veterinario actualizados."
            )
            % {"email": user.email},
        )
        return super().form_valid(form)


class SwitchWorkModeView(LoginRequiredMixin, View):
    """
    Persist the selected work mode and redirect to its dashboard.
    """

    def post(self, request, *args, **kwargs):
        """Set mode from POST and redirect."""
        mode = (request.POST.get("mode") or "").strip()
        if not set_active_work_mode(request, mode):
            messages.error(
                request,
                _("No puede activar ese modo de trabajo."),
            )
            return redirect("pages:dashboard")

        label = MODE_LABELS.get(mode, mode)
        messages.success(
            request,
            _("Modo activo: %(mode)s.") % {"mode": label},
        )
        return redirect(self._dashboard_url_for_mode(mode))

    def _dashboard_url_for_mode(self, mode: str) -> str:
        """Map work mode to dashboard URL name."""
        from accounts.work_modes import MODE_ADMIN, MODE_LAB, MODE_VET

        mapping = {
            MODE_ADMIN: "pages:dashboard_admin",
            MODE_LAB: "pages:dashboard_lab_staff",
            MODE_VET: "pages:dashboard_veterinarian",
        }
        return reverse(mapping.get(mode, "pages:dashboard"))


def work_mode_context(request):
    """Template context for work-mode switcher (also used as processor)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {
            "active_work_mode": None,
            "available_work_modes": [],
            "work_mode_labels": MODE_LABELS,
        }

    from accounts.work_modes import available_work_modes

    modes = available_work_modes(user)
    return {
        "active_work_mode": get_active_work_mode(request),
        "available_work_modes": modes,
        "show_work_mode_switcher": len(modes) > 1,
        "work_mode_labels": MODE_LABELS,
    }
