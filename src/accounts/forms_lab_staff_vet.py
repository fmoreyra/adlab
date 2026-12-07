"""
Forms to attach a Veterinarian profile to laboratory staff.
"""

from django import forms
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.utils.translation import gettext_lazy as _

from accounts.models import User, Veterinarian
from accounts.services.lab_staff_vet_onboarding import (
    complete_lab_staff_veterinarian_profile,
    get_lab_staff_needing_vet_profile,
    user_is_lab_staff_role,
)
from accounts.work_modes import user_has_veterinarian_profile

_INPUT = (
    "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg "
    "shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 "
    "focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200"
)


class LabStaffVeterinarianOnboardingForm(forms.Form):
    """
    Complete Veterinarian data for self (lab staff) or a selected staff user.
    """

    existing_staff = forms.ModelChoiceField(
        label=_("Personal de laboratorio"),
        queryset=User.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": _INPUT}),
        help_text=_(
            "Solo personal de lab/histo sin perfil veterinario. "
            "Si usted es personal de lab, puede dejar vacío y completar el suyo."
        ),
    )

    first_name = forms.CharField(
        label=_("Nombre"),
        max_length=100,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    last_name = forms.CharField(
        label=_("Apellido"),
        max_length=100,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    vet_license_number = forms.CharField(
        label=_("Matrícula veterinaria (opcional)"),
        max_length=50,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    vet_dni = forms.CharField(
        label=_("DNI"),
        max_length=20,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    vet_cuil_cuit = forms.CharField(
        label=_("CUIL/CUIT"),
        max_length=20,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    vet_phone = forms.CharField(
        label=_("Teléfono"),
        max_length=50,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    province = forms.CharField(
        label=_("Provincia"),
        max_length=100,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    locality = forms.CharField(
        label=_("Localidad"),
        max_length=100,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    street = forms.CharField(
        label=_("Calle"),
        max_length=200,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    number = forms.CharField(
        label=_("Número"),
        max_length=20,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    postal_code = forms.CharField(
        label=_("Código postal"),
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )

    def __init__(self, *args, acting_user=None, **kwargs):
        """Bind acting user and staff queryset for admins."""
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        needs_vet = get_lab_staff_needing_vet_profile()
        self.fields["existing_staff"].queryset = needs_vet

        if (
            acting_user
            and user_is_lab_staff_role(acting_user)
            and not user_has_veterinarian_profile(acting_user)
        ):
            self.fields["existing_staff"].required = False
            self.fields["first_name"].initial = acting_user.first_name
            self.fields["last_name"].initial = acting_user.last_name
            self.fields["existing_staff"].widget = forms.HiddenInput()
        elif acting_user and acting_user.is_admin_user:
            self.fields["existing_staff"].required = True
        else:
            self.fields["existing_staff"].required = True

    def _resolve_target_user(self, cleaned_data) -> User | None:
        """Pick target staff user: selected or self."""
        selected = cleaned_data.get("existing_staff")
        if selected is not None:
            return selected
        if (
            self.acting_user
            and user_is_lab_staff_role(self.acting_user)
            and not user_has_veterinarian_profile(self.acting_user)
        ):
            return self.acting_user
        return None

    def clean(self):
        """Require a valid lab staff target without vet profile."""
        cleaned_data = super().clean()
        target = self._resolve_target_user(cleaned_data)
        if target is None:
            self.add_error(
                "existing_staff",
                _("Seleccione personal de laboratorio o complete su perfil."),
            )
            return cleaned_data

        if not user_is_lab_staff_role(target):
            self.add_error(
                "existing_staff",
                _("El usuario seleccionado no es personal de laboratorio."),
            )
        elif user_has_veterinarian_profile(target):
            self.add_error(
                "existing_staff",
                _("Ese usuario ya tiene perfil veterinario."),
            )

        vet_license = cleaned_data.get("vet_license_number")
        if (
            vet_license
            and Veterinarian.objects.filter(
                license_number=vet_license
            ).exists()
        ):
            self.add_error(
                "vet_license_number",
                _("Esta matrícula veterinaria ya está registrada."),
            )

        cleaned_data["target_user"] = target
        return cleaned_data

    def save(self) -> User:
        """
        Create Veterinarian for the target lab staff user.

        Returns:
            User: Target laboratory staff user.
        """
        data = self.cleaned_data
        target = data["target_user"]
        try:
            complete_lab_staff_veterinarian_profile(
                user=target,
                first_name=data["first_name"],
                last_name=data["last_name"],
                vet_license_number=data.get("vet_license_number") or None,
                vet_dni=data.get("vet_dni") or None,
                vet_cuil_cuit=data["vet_cuil_cuit"],
                vet_phone=data["vet_phone"],
                province=data["province"],
                locality=data["locality"],
                street=data["street"],
                number=data["number"],
                postal_code=data.get("postal_code") or "",
                completed_by=self.acting_user,
            )
        except IntegrityError as exc:
            raise ValidationError(
                _(
                    "No se pudo guardar: algún dato único ya está registrado "
                    "(matrícula o DNI)."
                )
            ) from exc
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        return target
