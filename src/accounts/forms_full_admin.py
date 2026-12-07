"""
Forms for full administrator onboarding (ADMIN + Lab + Vet profiles).
"""

from django import forms
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.utils.translation import gettext_lazy as _

from accounts.forms import _email_already_registered
from accounts.models import LaboratoryStaff, User, Veterinarian
from accounts.services.full_admin_onboarding import (
    complete_admin_profiles,
    create_full_administrator,
    get_admins_needing_onboarding,
    missing_profiles_for_user,
)

_INPUT = (
    "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg "
    "shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 "
    "focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200"
)


class FullAdministratorOnboardingForm(forms.Form):
    """Create a new full admin or complete missing profiles on an existing one."""

    MODE_NEW = "new"
    MODE_EXISTING = "existing"
    MODE_CHOICES = (
        (MODE_NEW, _("Crear administrador nuevo")),
        (MODE_EXISTING, _("Completar perfiles de un admin existente")),
    )

    onboarding_mode = forms.ChoiceField(
        label=_("Tipo de alta"),
        choices=MODE_CHOICES,
        initial=MODE_NEW,
        widget=forms.RadioSelect,
    )
    existing_admin = forms.ModelChoiceField(
        label=_("Administrador existente"),
        queryset=User.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": _INPUT}),
        help_text=_(
            "Solo admins a los que les falta perfil de laboratorio y/o veterinario."
        ),
    )

    email = forms.EmailField(
        label=_("Email"),
        required=False,
        widget=forms.EmailInput(attrs={"class": _INPUT}),
    )
    password1 = forms.CharField(
        label=_("Contraseña"),
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
    )
    password2 = forms.CharField(
        label=_("Confirmar contraseña"),
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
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

    lab_license_number = forms.CharField(
        label=_("Matrícula (personal de lab)"),
        max_length=50,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    lab_position = forms.CharField(
        label=_("Cargo"),
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    lab_specialty = forms.CharField(
        label=_("Especialidad"),
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    lab_phone = forms.CharField(
        label=_("Teléfono lab"),
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    can_create_reports = forms.BooleanField(
        label=_("Puede crear informes"),
        required=False,
        initial=True,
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
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    vet_cuil_cuit = forms.CharField(
        label=_("CUIL/CUIT"),
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    vet_phone = forms.CharField(
        label=_("Teléfono veterinario"),
        max_length=50,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )

    province = forms.CharField(
        label=_("Provincia"),
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    locality = forms.CharField(
        label=_("Localidad"),
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    street = forms.CharField(
        label=_("Calle"),
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    number = forms.CharField(
        label=_("Número"),
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )
    postal_code = forms.CharField(
        label=_("Código postal"),
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"class": _INPUT}),
    )

    def __init__(self, *args, created_by=None, **kwargs):
        """Bind creator and existing-admin queryset."""
        super().__init__(*args, **kwargs)
        self.created_by = created_by
        self.fields[
            "existing_admin"
        ].queryset = get_admins_needing_onboarding()

    def _needs_lab(self, cleaned_data) -> bool:
        mode = cleaned_data.get("onboarding_mode")
        if mode == self.MODE_NEW:
            return True
        existing = cleaned_data.get("existing_admin")
        if existing is None:
            return False
        return missing_profiles_for_user(existing)["laboratory_staff"]

    def _needs_vet(self, cleaned_data) -> bool:
        mode = cleaned_data.get("onboarding_mode")
        if mode == self.MODE_NEW:
            return True
        existing = cleaned_data.get("existing_admin")
        if existing is None:
            return False
        return missing_profiles_for_user(existing)["veterinarian"]

    def clean(self):
        """Validate mode-specific required fields."""
        cleaned_data = super().clean()
        mode = cleaned_data.get("onboarding_mode")

        if mode == self.MODE_NEW:
            email = (cleaned_data.get("email") or "").strip()
            password1 = cleaned_data.get("password1")
            password2 = cleaned_data.get("password2")
            if not email:
                self.add_error("email", _("Este campo es obligatorio."))
            elif _email_already_registered(email):
                self.add_error(
                    "email",
                    _("Ya existe una cuenta con este email."),
                )
            if not password1:
                self.add_error("password1", _("Este campo es obligatorio."))
            elif len(password1) < 8:
                self.add_error(
                    "password1",
                    _("La contraseña debe tener al menos 8 caracteres."),
                )
            if password1 and password2 and password1 != password2:
                self.add_error(
                    "password2",
                    _("Las contraseñas no coinciden."),
                )
        else:
            if not cleaned_data.get("existing_admin"):
                self.add_error(
                    "existing_admin",
                    _("Seleccione un administrador existente."),
                )

        if self._needs_lab(cleaned_data):
            license_number = cleaned_data.get("lab_license_number")
            if not license_number:
                self.add_error(
                    "lab_license_number",
                    _("Matrícula de laboratorio obligatoria."),
                )
            elif LaboratoryStaff.objects.filter(
                license_number=license_number
            ).exists():
                self.add_error(
                    "lab_license_number",
                    _("Este número de matrícula ya está registrado."),
                )

        if self._needs_vet(cleaned_data):
            required_vet = {
                "vet_cuil_cuit": _("CUIL/CUIT obligatorio."),
                "vet_phone": _("Teléfono veterinario obligatorio."),
                "vet_dni": _("DNI obligatorio."),
                "province": _("Provincia obligatoria."),
                "locality": _("Localidad obligatoria."),
                "street": _("Calle obligatoria."),
                "number": _("Número obligatorio."),
            }
            for field_name, message in required_vet.items():
                if not cleaned_data.get(field_name):
                    self.add_error(field_name, message)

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

        return cleaned_data

    def save(self):
        """
        Persist new full admin or complete missing profiles.

        Returns:
            User: Target administrator user.
        """
        data = self.cleaned_data
        common = {
            "first_name": data["first_name"],
            "last_name": data["last_name"],
            "lab_license_number": data.get("lab_license_number") or "",
            "lab_position": data.get("lab_position") or "",
            "lab_specialty": data.get("lab_specialty") or "",
            "lab_phone": data.get("lab_phone") or "",
            "can_create_reports": bool(data.get("can_create_reports")),
            "vet_license_number": data.get("vet_license_number") or None,
            "vet_dni": data.get("vet_dni") or None,
            "vet_cuil_cuit": data.get("vet_cuil_cuit") or "",
            "vet_phone": data.get("vet_phone") or "",
            "province": data.get("province") or "",
            "locality": data.get("locality") or "",
            "street": data.get("street") or "",
            "number": data.get("number") or "",
            "postal_code": data.get("postal_code") or "",
        }

        try:
            if data["onboarding_mode"] == self.MODE_NEW:
                user, _lab, _vet = create_full_administrator(
                    email=data["email"],
                    password=data["password1"],
                    created_by=self.created_by,
                    **common,
                )
                return user

            user, _lab, _vet = complete_admin_profiles(
                user=data["existing_admin"],
                completed_by=self.created_by,
                **common,
            )
            return user
        except IntegrityError as exc:
            raise ValidationError(
                _(
                    "No se pudo guardar: algún dato único ya está registrado "
                    "(email o matrícula)."
                )
            ) from exc
