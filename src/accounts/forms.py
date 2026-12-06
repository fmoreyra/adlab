import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from .models import (
    Address,
    Histopathologist,
    LaboratoryStaff,
    User,
    Veterinarian,
)
from .services.auth_service import AuthenticationService
from .services.turnstile_service import verify_turnstile_token


def _email_already_registered(email: str) -> bool:
    """
    Return True if email is already used as User.email or User.username.

    Username is set from email on account creation, so both unique keys
    must be checked before insert.
    """
    return User.objects.filter(
        Q(email__iexact=email) | Q(username__iexact=email)
    ).exists()


class ResendVerificationEmailForm(forms.Form):
    """Form for resending verification email."""

    email = forms.EmailField(
        label=_("Email"),
        widget=forms.EmailInput(
            attrs={
                "class": "appearance-none block w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm placeholder-gray-400 focus:outline-none focus:ring-blue-500 focus:border-blue-500 sm:text-sm",
                "placeholder": "correo@ejemplo.com",
                "autofocus": True,
            }
        ),
    )


class UserLoginForm(AuthenticationForm):
    """Custom login form using email instead of username."""

    error_messages = {
        "invalid_login": _(
            "Por favor, ingrese un email y contraseña correctos. "
            "Tenga en cuenta que ambos campos pueden distinguir entre mayúsculas y minúsculas. "
            "Si los datos son incorrectos, verifique su información."
        ),
        "inactive": _("Esta cuenta está desactivada."),
    }

    def clean(self):
        """Override clean to check for inactive users and email verification before authentication."""
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")

        if username and password:
            # Check if user exists and handle verification status
            try:
                from .models import User

                user = User.objects.get(email=username)

                # Check email verification (veterinarians and laboratory staff)
                if (
                    user.role
                    in (
                        User.Role.VETERINARIO,
                        User.Role.PERSONAL_LAB,
                    )
                    and not user.email_verified
                ):
                    # Log failed login attempt for audit
                    from .models import AuthAuditLog

                    AuthAuditLog.objects.create(
                        user=user,
                        email=user.email,
                        action=AuthAuditLog.Action.LOGIN_FAILED,
                        details="Email not verified",
                    )
                    raise forms.ValidationError(
                        _("Debe verificar su email antes de iniciar sesión."),
                        code="email_not_verified",
                    )

                # Check if account is inactive (for other reasons)
                if not user.is_active:
                    raise forms.ValidationError(
                        self.error_messages["inactive"],
                        code="inactive",
                    )
            except User.DoesNotExist:
                pass  # Let the parent clean() handle this

        return super().clean()

    def confirm_login_allowed(self, user):
        """Check if the given user may log in."""
        if (
            user.role
            in (
                User.Role.VETERINARIO,
                User.Role.PERSONAL_LAB,
            )
            and not user.email_verified
        ):
            from .models import AuthAuditLog

            AuthAuditLog.objects.create(
                user=user,
                email=user.email,
                action=AuthAuditLog.Action.LOGIN_FAILED,
                details="Email not verified",
            )
            raise forms.ValidationError(
                _("Debe verificar su email antes de iniciar sesión."),
                code="email_not_verified",
            )

        if not user.is_active:
            raise forms.ValidationError(
                self.error_messages["inactive"],
                code="inactive",
            )

    username = forms.EmailField(
        label=_("Email"),
        widget=forms.EmailInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "correo@ejemplo.com",
                "autofocus": True,
            }
        ),
    )
    password = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Contraseña",
            }
        ),
    )
    remember_me = forms.BooleanField(
        label=_("Remember me"),
        required=False,
        widget=forms.CheckboxInput(
            attrs={
                "class": "h-4 w-4 text-blue-600 focus:ring-blue-500 border-gray-300 rounded transition-colors duration-200"
            }
        ),
    )


class VeterinarianRegistrationForm(UserCreationForm):
    """Registration form for veterinarian clients."""

    email = forms.EmailField(
        label=_("Email"),
        required=True,
        widget=forms.EmailInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "correo@ejemplo.com",
            }
        ),
    )
    first_name = forms.CharField(
        label=_("First Name"),
        max_length=150,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Nombre",
            }
        ),
    )
    last_name = forms.CharField(
        label=_("Last Name"),
        max_length=150,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Apellido",
            }
        ),
    )
    password1 = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Contraseña (mínimo 8 caracteres)",
            }
        ),
        help_text=_("Su contraseña debe tener al menos 8 caracteres."),
    )
    password2 = forms.CharField(
        label=_("Password confirmation"),
        widget=forms.PasswordInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Confirmar contraseña",
            }
        ),
        strip=False,
        help_text=_(
            "Ingrese la misma contraseña que antes, para verificación."
        ),
    )

    class Meta:
        model = User
        fields = ("email", "first_name", "last_name", "password1", "password2")

    def __init__(self, *args, request=None, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)
        # Remove username field as we use email
        if "username" in self.fields:
            del self.fields["username"]

    def clean(self):
        """Validate Turnstile token when configured."""
        cleaned_data = super().clean()
        if not self.request:
            return cleaned_data

        token = self.data.get("cf-turnstile-response", "")
        remote_ip = AuthenticationService()._get_client_ip(self.request)
        if not verify_turnstile_token(token, remote_ip):
            raise ValidationError(
                _(
                    "Verificación de seguridad no completada. "
                    "Intente de nuevo."
                )
            )
        return cleaned_data

    def clean_email(self):
        """Validate email is unique as both email and username."""
        email = self.cleaned_data.get("email")
        if not email:
            return email
        email = email.lower()
        if _email_already_registered(email):
            raise ValidationError(_("Este email ya está registrado."))
        return email

    def save(self, commit=True):
        """
        Save user with veterinarian role.

        Uses a transaction so a uniqueness collision rolls back cleanly
        instead of leaving a partial account.
        """
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"].lower()
        user.username = user.email  # Use email as username
        user.role = User.Role.VETERINARIO
        if not commit:
            return user

        try:
            with transaction.atomic():
                user.save()
        except IntegrityError as exc:
            raise ValidationError(
                {"email": _("Este email ya está registrado.")}
            ) from exc
        return user


class LaboratoryStaffCreationForm(forms.Form):
    """
    Form for creating laboratory staff users with a unified profile.

    Creates both User account and LaboratoryStaff profile in a single form.
    Used by administrators to onboard internal laboratory personnel.
    """

    INPUT_CLASS = (
        "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg "
        "shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 "
        "focus:ring-blue-500 focus:border-blue-500 transition-colors "
        "duration-200"
    )

    # User account fields
    email = forms.EmailField(
        label=_("Email"),
        required=True,
        widget=forms.EmailInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "correo@ejemplo.com",
            }
        ),
        help_text=_("Email que usará para iniciar sesión"),
    )
    first_name = forms.CharField(
        label=_("Nombre"),
        max_length=150,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Nombre",
            }
        ),
    )
    last_name = forms.CharField(
        label=_("Apellido"),
        max_length=150,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Apellido",
            }
        ),
    )
    password1 = forms.CharField(
        label=_("Contraseña"),
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Contraseña (mínimo 8 caracteres)",
            }
        ),
        help_text=_("La contraseña debe tener al menos 8 caracteres."),
    )
    password2 = forms.CharField(
        label=_("Confirmar contraseña"),
        widget=forms.PasswordInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Confirmar contraseña",
            }
        ),
        strip=False,
        help_text=_(
            "Ingrese la misma contraseña que antes, para verificación."
        ),
    )

    # Histopathologist profile fields
    license_number = forms.CharField(
        label=_("Número de matrícula"),
        max_length=50,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Ej: HP-12345",
            }
        ),
        help_text=_("Número de matrícula profesional único"),
    )
    position = forms.CharField(
        label=_("Cargo"),
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Ej: Profesor Titular, Jefe de TP",
            }
        ),
        help_text=_("Cargo o posición en el laboratorio"),
    )
    specialty = forms.CharField(
        label=_("Especialidad"),
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Ej: Patología Veterinaria",
            }
        ),
        help_text=_("Especialidad o área de expertise"),
    )
    phone_number = forms.CharField(
        label=_("Teléfono"),
        max_length=20,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "+54 341 1234567",
            }
        ),
        help_text=_("Número de teléfono de contacto"),
    )
    signature_image = forms.ImageField(
        label=_("Firma digital"),
        required=False,
        widget=forms.FileInput(
            attrs={
                "class": "block w-full text-sm text-gray-500 file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-semibold file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100",
                "accept": "image/*",
            }
        ),
        help_text=_(
            "Opcional: si no se carga ahora, el empleado deberá subirla "
            "en su primer ingreso."
        ),
    )
    signature_affiliation_text = forms.CharField(
        label=_("Texto bajo la firma"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": (
                    "block w-full rounded-md border-gray-300 shadow-sm "
                    "focus:border-blue-500 focus:ring-blue-500"
                ),
                "rows": 3,
                "placeholder": (
                    "Laboratorio de Anatomía Patológica\n"
                    "Facultad de Ciencias Veterinarias"
                ),
            }
        ),
        help_text=_(
            "Texto completo bajo la imagen de la firma en el PDF "
            "(nombre, matrícula, afiliación). Una línea por renglón. "
            "Ejemplo: Dr./Dra. Nombre / Mat. MP-XXXXX / "
            "Laboratorio de Anatomía Patológica / "
            "Facultad de Ciencias Veterinarias."
        ),
        initial=(
            "Laboratorio de Anatomía Patológica\n"
            "Facultad de Ciencias Veterinarias"
        ),
    )
    can_create_reports = forms.BooleanField(
        label=_("Puede crear informes"),
        required=False,
        initial=False,
        help_text=_("Habilita elaboración y firma de informes patológicos."),
    )
    grant_staff_status = forms.BooleanField(
        label=_("Acceso a órdenes de trabajo y panel admin"),
        required=False,
        initial=False,
        help_text=_(
            "Activa el permiso de staff de Django (órdenes de trabajo y "
            "acceso al panel de administración)."
        ),
    )

    def clean_email(self):
        """Validate email is unique as both email and username."""
        email = self.cleaned_data.get("email")
        if not email:
            return email
        email = email.lower()
        if _email_already_registered(email):
            raise ValidationError(_("Este email ya está registrado."))
        return email

    def clean_license_number(self):
        """Validate license number is unique across staff profiles."""
        license_number = self.cleaned_data.get("license_number")
        if not license_number:
            return license_number

        if LaboratoryStaff.objects.filter(
            license_number=license_number
        ).exists():
            raise ValidationError(
                _("Este número de matrícula ya está registrado.")
            )

        if Histopathologist.objects.filter(
            license_number=license_number
        ).exists():
            raise ValidationError(
                _("Este número de matrícula ya está registrado.")
            )

        return license_number

    def clean(self):
        """Validate password confirmation."""
        cleaned_data = super().clean()
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")

        if password1 and password2 and password1 != password2:
            raise ValidationError(_("Las contraseñas no coinciden."))

        return cleaned_data

    def save(self):
        """
        Create User account and LaboratoryStaff profile atomically.

        Returns:
            tuple: (user, laboratory_staff) instances created

        Raises:
            ValidationError: If a uniqueness collision races past clean_*()
        """
        email = self.cleaned_data["email"].lower()
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    email=email,
                    username=email,
                    password=self.cleaned_data["password1"],
                    first_name=self.cleaned_data["first_name"],
                    last_name=self.cleaned_data["last_name"],
                    role=User.Role.PERSONAL_LAB,
                    is_active=True,
                    email_verified=False,
                    is_staff=self.cleaned_data.get(
                        "grant_staff_status", False
                    ),
                )

                laboratory_staff = LaboratoryStaff.objects.create(
                    user=user,
                    first_name=self.cleaned_data["first_name"],
                    last_name=self.cleaned_data["last_name"],
                    license_number=self.cleaned_data["license_number"],
                    position=self.cleaned_data.get("position", ""),
                    specialty=self.cleaned_data.get("specialty", ""),
                    phone_number=self.cleaned_data.get("phone_number", ""),
                    signature_image=self.cleaned_data.get("signature_image"),
                    signature_affiliation_text=self.cleaned_data.get(
                        "signature_affiliation_text",
                        "",
                    )
                    or (
                        "Laboratorio de Anatomía Patológica\n"
                        "Facultad de Ciencias Veterinarias"
                    ),
                    can_create_reports=self.cleaned_data.get(
                        "can_create_reports", False
                    ),
                )
        except IntegrityError as exc:
            raise ValidationError(
                _(
                    "No se pudo crear la cuenta porque algunos datos "
                    "ya están registrados. Revise email y matrícula."
                )
            ) from exc

        return user, laboratory_staff


class PasswordResetRequestForm(forms.Form):
    """Form for requesting password reset."""

    email = forms.EmailField(
        label=_("Email"),
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "correo@ejemplo.com",
                "autofocus": True,
            }
        ),
    )


class PasswordResetConfirmForm(forms.Form):
    """Form for setting new password."""

    password1 = forms.CharField(
        label=_("New password"),
        widget=forms.PasswordInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Nueva contraseña",
                "autofocus": True,
            }
        ),
        strip=False,
        help_text=_("Su contraseña debe tener al menos 8 caracteres."),
    )
    password2 = forms.CharField(
        label=_("New password confirmation"),
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200",
                "placeholder": "Confirmar nueva contraseña",
            }
        ),
    )

    def clean_password2(self):
        """Validate passwords match."""
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise ValidationError(_("Las contraseñas no coinciden."))
        return password2

    def clean_password1(self):
        """Validate password strength."""
        password1 = self.cleaned_data.get("password1")
        if len(password1) < 8:
            raise ValidationError(
                _("La contraseña debe tener al menos 8 caracteres.")
            )
        return password1


class UserProfileForm(forms.ModelForm):
    """Form for updating user profile information."""

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        widgets = {
            "first_name": forms.TextInput(
                attrs={
                    "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200"
                }
            ),
            "last_name": forms.TextInput(
                attrs={
                    "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200"
                }
            ),
            "email": forms.EmailInput(
                attrs={
                    "class": "block w-full h-10 px-3 py-2 border border-gray-300 rounded-lg shadow-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-colors duration-200"
                }
            ),
        }

    def clean_email(self):
        """Validate email is unique (excluding current user)."""
        email = self.cleaned_data.get("email")
        if (
            User.objects.filter(email=email)
            .exclude(pk=self.instance.pk)
            .exists()
        ):
            raise ValidationError(_("Este email ya está en uso."))
        return email.lower()


class VeterinarianProfileForm(forms.ModelForm):
    """Form for creating/editing veterinarian profile."""

    class Meta:
        model = Veterinarian
        fields = [
            "first_name",
            "last_name",
            "license_number",
            "dni",
            "cuil_cuit",
            "phone",
            "email",
        ]
        widgets = {
            "first_name": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "Juan",
                }
            ),
            "last_name": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "Pérez",
                }
            ),
            "license_number": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "MP-12345",
                }
            ),
            "dni": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "12345678",
                }
            ),
            "cuil_cuit": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "20-12345678-9",
                }
            ),
            "phone": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "+54 342 1234567",
                }
            ),
            "email": forms.EmailInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "vet@example.com",
                }
            ),
        }
        labels = {
            "first_name": _("First Name"),
            "last_name": _("Last Name"),
            "license_number": _("License Number (Matrícula)"),
            "dni": _("DNI"),
            "cuil_cuit": _("CUIL/CUIT"),
            "phone": _("Phone"),
            "email": _("Email"),
        }
        help_texts = {
            "license_number": _(
                "Format: MP-XXXXX (example: MP-12345) (optional)"
            ),
            "dni": _("Documento Nacional de Identidad (7-8 dígitos)"),
            "cuil_cuit": _(
                "Código Único de Identificación Laboral. Formato: XX-XXXXXXXX-X"
            ),
            "phone": _("Argentine format: +54 XXX XXXXXXX"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Model allows blank, but business rules require DNI
        self.fields["dni"].required = True

    def clean_license_number(self):
        """Validate license number format (optional)."""
        license_number = (
            self.cleaned_data.get("license_number", "").strip().upper()
        )

        # Store NULL instead of "" so unique constraint allows many unset values
        if not license_number:
            return None

        # Validate format (MP-XXXXX or similar provincial patterns)
        # Accept various provincial prefixes followed by numbers
        pattern = r"^[A-Z]{2,3}-\d{4,6}$"
        if not re.match(pattern, license_number):
            raise ValidationError(
                _(
                    "Invalid license number format. Expected format: MP-12345 (province code + dash + numbers)"
                )
            )

        return license_number

    def clean_dni(self):
        """Validate DNI format (mandatory)."""
        dni = self.cleaned_data.get("dni", "").strip()

        # DNI is mandatory
        if not dni:
            raise ValidationError(_("DNI is required"))

        # Validate DNI format (7-8 digits)
        if not re.match(r"^\d{7,8}$", dni):
            raise ValidationError(_("DNI must contain 7-8 digits"))

        return dni

    def clean_cuil_cuit(self):
        """Validate CUIL/CUIT format (optional)."""
        cuil_cuit = self.cleaned_data.get("cuil_cuit", "").strip()

        # If empty, return empty (field is optional)
        if not cuil_cuit:
            return cuil_cuit

        # Validate format XX-XXXXXXXX-X
        pattern = r"^\d{2}-\d{8}-\d{1}$"
        if not re.match(pattern, cuil_cuit):
            raise ValidationError(
                _("Invalid CUIL/CUIT format. Expected format: XX-XXXXXXXX-X")
            )

        return cuil_cuit

    def clean_phone(self):
        """Validate phone number format."""
        phone = self.cleaned_data.get("phone", "").strip()

        # Basic validation for Argentine phone format
        # Accept formats like: +54 342 1234567, +54 11 12345678, etc.
        pattern = r"^\+54\s\d{2,4}\s\d{6,8}$"
        if not re.match(pattern, phone):
            raise ValidationError(
                _(
                    "Invalid phone format. Expected: +54 XXX XXXXXXX (example: +54 342 1234567)"
                )
            )

        return phone

    def clean_email(self):
        """Validate email uniqueness."""
        email = self.cleaned_data.get("email", "").strip().lower()

        # Check uniqueness (excluding current instance if editing)
        qs = Veterinarian.objects.filter(email=email)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)

        if qs.exists():
            raise ValidationError(_("This email is already registered."))

        return email


class AddressForm(forms.ModelForm):
    """Form for creating/editing address."""

    class Meta:
        model = Address
        fields = [
            "province",
            "locality",
            "street",
            "number",
            "floor",
            "apartment",
            "postal_code",
            "notes",
        ]
        widgets = {
            "province": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "Santa Fe",
                }
            ),
            "locality": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "Esperanza",
                }
            ),
            "street": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "San Martín",
                }
            ),
            "number": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "1234",
                }
            ),
            "floor": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "2",
                }
            ),
            "apartment": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "A",
                }
            ),
            "postal_code": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "3080",
                }
            ),
            "notes": forms.Textarea(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "rows": "3",
                    "placeholder": "Additional address information...",
                }
            ),
        }
        labels = {
            "province": _("Province"),
            "locality": _("Locality"),
            "street": _("Street"),
            "number": _("Number"),
            "floor": _("Floor"),
            "apartment": _("Apartment"),
            "postal_code": _("Postal Code"),
            "notes": _("Notes"),
        }


class VeterinarianProfileCompleteForm(forms.Form):
    """
    Combined form for completing veterinarian profile during registration.
    Includes both veterinarian details and address.
    """

    # Veterinarian fields
    first_name = forms.CharField(
        label=_("First Name"),
        max_length=100,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "Juan",
            }
        ),
    )
    last_name = forms.CharField(
        label=_("Last Name"),
        max_length=100,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "Pérez",
            }
        ),
    )
    license_number = forms.CharField(
        label=_("License Number (Matrícula)"),
        max_length=50,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "MP-12345",
            }
        ),
        help_text=_("Format: MP-XXXXX (example: MP-12345) (optional)"),
    )
    dni = forms.CharField(
        label=_("DNI"),
        max_length=20,
        required=True,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "12345678",
            }
        ),
        help_text=_("Documento Nacional de Identidad (7-8 dígitos)"),
    )
    cuil_cuit = forms.CharField(
        label=_("CUIL/CUIT"),
        max_length=20,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "20-12345678-9",
            }
        ),
        help_text=_(
            "Código Único de Identificación Laboral. Formato: XX-XXXXXXXX-X"
        ),
    )
    phone = forms.CharField(
        label=_("Phone"),
        max_length=50,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "+54 342 1234567",
            }
        ),
        help_text=_("Argentine format: +54 XXX XXXXXXX"),
    )

    # Address fields
    province = forms.CharField(
        label=_("Province"),
        max_length=100,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "Santa Fe",
            }
        ),
    )
    locality = forms.CharField(
        label=_("Locality"),
        max_length=100,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "Esperanza",
            }
        ),
    )
    street = forms.CharField(
        label=_("Street"),
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "San Martín",
            }
        ),
    )
    number = forms.CharField(
        label=_("Number"),
        max_length=20,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "1234",
            }
        ),
    )
    floor = forms.CharField(
        label=_("Floor"),
        max_length=10,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "2",
            }
        ),
    )
    apartment = forms.CharField(
        label=_("Apartment"),
        max_length=10,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "A",
            }
        ),
    )
    postal_code = forms.CharField(
        label=_("Postal Code"),
        max_length=20,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "3080",
            }
        ),
    )
    notes = forms.CharField(
        label=_("Additional Notes"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "rows": "3",
                "placeholder": "Additional address information...",
            }
        ),
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

        # Pre-fill email from user account
        if hasattr(user, "email"):
            self.initial["email"] = user.email

    def clean_license_number(self):
        """Validate license number format and uniqueness (optional)."""
        license_number = (
            self.cleaned_data.get("license_number", "").strip().upper()
        )

        # Store NULL instead of "" so unique constraint allows many unset values
        if not license_number:
            return None

        # Validate format (MP-XXXXX or similar provincial patterns)
        pattern = r"^[A-Z]{2,3}-\d{4,6}$"
        if not re.match(pattern, license_number):
            raise ValidationError(
                _(
                    "Invalid license number format. Expected format: MP-12345 (province code + dash + numbers)"
                )
            )

        # Check uniqueness
        if Veterinarian.objects.filter(license_number=license_number).exists():
            raise ValidationError(
                _("This license number is already registered.")
            )

        return license_number

    def clean_dni(self):
        """Validate DNI format (mandatory)."""
        dni = self.cleaned_data.get("dni", "").strip()

        # DNI is mandatory
        if not dni:
            raise ValidationError(_("DNI is required"))

        # Validate DNI format (7-8 digits)
        if not re.match(r"^\d{7,8}$", dni):
            raise ValidationError(_("DNI must contain 7-8 digits"))

        # Check uniqueness
        if Veterinarian.objects.filter(dni=dni).exists():
            raise ValidationError(_("This DNI is already registered."))

        return dni

    def clean_phone(self):
        """Validate phone number format."""
        phone = self.cleaned_data.get("phone", "").strip()

        # Basic validation for Argentine phone format
        pattern = r"^\+54\s\d{2,4}\s\d{6,8}$"
        if not re.match(pattern, phone):
            raise ValidationError(
                _(
                    "Invalid phone format. Expected: +54 XXX XXXXXXX (example: +54 342 1234567)"
                )
            )

        return phone

    def clean_cuil_cuit(self):
        """Validate CUIL/CUIT format."""
        cuil_cuit = self.cleaned_data.get("cuil_cuit", "").strip()

        # Validate format XX-XXXXXXXX-X
        pattern = r"^\d{2}-\d{8}-\d{1}$"
        if not re.match(pattern, cuil_cuit):
            raise ValidationError(
                _("Invalid CUIL/CUIT format. Expected format: XX-XXXXXXXX-X")
            )

        return cuil_cuit

    def save(self):
        """
        Create veterinarian profile and address atomically.

        Raises:
            ValidationError: If a uniqueness constraint fails after clean_*()
        """
        try:
            with transaction.atomic():
                veterinarian = Veterinarian.objects.create(
                    user=self.user,
                    first_name=self.cleaned_data["first_name"],
                    last_name=self.cleaned_data["last_name"],
                    license_number=(
                        self.cleaned_data.get("license_number") or None
                    ),
                    dni=self.cleaned_data.get("dni") or None,
                    cuil_cuit=self.cleaned_data["cuil_cuit"],
                    phone=self.cleaned_data["phone"],
                    email=self.user.email,
                )

                Address.objects.create(
                    veterinarian=veterinarian,
                    province=self.cleaned_data["province"],
                    locality=self.cleaned_data["locality"],
                    street=self.cleaned_data["street"],
                    number=self.cleaned_data["number"],
                    floor=self.cleaned_data.get("floor", ""),
                    apartment=self.cleaned_data.get("apartment", ""),
                    postal_code=self.cleaned_data.get("postal_code", ""),
                    notes=self.cleaned_data.get("notes", ""),
                )
        except IntegrityError as exc:
            raise ValidationError(
                _(
                    "No se pudo guardar el perfil porque algunos datos "
                    "ya están registrados. Revise matrícula y DNI."
                )
            ) from exc

        return veterinarian


class VeterinarianProfileEditForm(forms.ModelForm):
    """
    Form for editing veterinarian profile with address.
    """

    # Address fields
    province = forms.CharField(
        label=_("Province"),
        max_length=100,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "Santa Fe",
            }
        ),
    )
    locality = forms.CharField(
        label=_("Locality"),
        max_length=100,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "Esperanza",
            }
        ),
    )
    street = forms.CharField(
        label=_("Street"),
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "San Martín",
            }
        ),
    )
    number = forms.CharField(
        label=_("Number"),
        max_length=20,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "1234",
            }
        ),
    )
    floor = forms.CharField(
        label=_("Floor"),
        max_length=10,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "2",
            }
        ),
    )
    apartment = forms.CharField(
        label=_("Apartment"),
        max_length=10,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "A",
            }
        ),
    )
    postal_code = forms.CharField(
        label=_("Postal Code"),
        max_length=10,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "placeholder": "3080",
            }
        ),
    )
    notes = forms.CharField(
        label=_("Notes"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                "rows": "3",
                "placeholder": "Additional address information...",
            }
        ),
    )

    class Meta:
        model = Veterinarian
        fields = [
            "first_name",
            "last_name",
            "license_number",
            "dni",
            "cuil_cuit",
            "phone",
            "email",
        ]
        widgets = {
            "first_name": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "Juan",
                }
            ),
            "last_name": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "Pérez",
                }
            ),
            "license_number": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "MP-12345",
                }
            ),
            "dni": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "12345678",
                }
            ),
            "cuil_cuit": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "20-12345678-9",
                }
            ),
            "phone": forms.TextInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "+54 342 1234567",
                }
            ),
            "email": forms.EmailInput(
                attrs={
                    "class": "mt-1 block w-full rounded-md border-gray-300 shadow-sm focus:border-blue-500 focus:ring-blue-500",
                    "placeholder": "vet@example.com",
                }
            ),
        }
        labels = {
            "first_name": _("First Name"),
            "last_name": _("Last Name"),
            "license_number": _("License Number (Matrícula)"),
            "dni": _("DNI"),
            "cuil_cuit": _("CUIL/CUIT"),
            "phone": _("Phone"),
            "email": _("Email"),
        }
        help_texts = {
            "license_number": _(
                "Format: MP-XXXXX (example: MP-12345) (optional)"
            ),
            "dni": _("Documento Nacional de Identidad (7-8 dígitos)"),
            "cuil_cuit": _(
                "Código Único de Identificación Laboral. Formato: XX-XXXXXXXX-X"
            ),
            "phone": _("Argentine format: +54 XXX XXXXXXX"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Model allows blank, but business rules require DNI
        self.fields["dni"].required = True

        # Initialize address fields with current values
        if self.instance and self.instance.pk:
            try:
                address = self.instance.address
                if address:
                    self.fields["province"].initial = address.province
                    self.fields["locality"].initial = address.locality
                    self.fields["street"].initial = address.street
                    self.fields["number"].initial = address.number
                    self.fields["floor"].initial = address.floor
                    self.fields["apartment"].initial = address.apartment
                    self.fields["postal_code"].initial = address.postal_code
                    self.fields["notes"].initial = address.notes
            except Address.DoesNotExist:
                pass

    def clean_license_number(self):
        """Validate license number format (optional)."""
        license_number = (
            self.cleaned_data.get("license_number", "").strip().upper()
        )

        # Store NULL instead of "" so unique constraint allows many unset values
        if not license_number:
            return None

        # Validate format (MP-XXXXX or similar provincial patterns)
        # Accept various provincial prefixes followed by numbers
        pattern = r"^[A-Z]{2,3}-\d{4,6}$"
        if not re.match(pattern, license_number):
            raise ValidationError(
                _(
                    "Invalid license number format. Expected format: MP-12345 (province code + dash + numbers)"
                )
            )

        return license_number

    def clean_dni(self):
        """Validate DNI format (mandatory)."""
        dni = self.cleaned_data.get("dni", "").strip()

        if not dni:
            raise ValidationError(_("DNI is required"))

        if not re.match(r"^\d{7,8}$", dni):
            raise ValidationError(_("DNI must contain 7-8 digits"))

        return dni

    def clean_cuil_cuit(self):
        """Validate CUIL/CUIT format."""
        cuil_cuit = self.cleaned_data.get("cuil_cuit", "").strip()

        # Validate format XX-XXXXXXXX-X
        pattern = r"^\d{2}-\d{8}-\d{1}$"
        if not re.match(pattern, cuil_cuit):
            raise ValidationError(
                _("Invalid CUIL/CUIT format. Expected format: XX-XXXXXXXX-X")
            )

        return cuil_cuit

    def clean_phone(self):
        """Validate phone number format."""
        phone = self.cleaned_data.get("phone", "").strip()

        # Basic validation for Argentine phone format
        # Accept formats like: +54 342 1234567, +54 11 12345678, etc.
        pattern = r"^\+54\s\d{2,4}\s\d{6,8}$"
        if not re.match(pattern, phone):
            raise ValidationError(
                _(
                    "Invalid phone format. Expected: +54 XXX XXXXXXX (example: +54 342 1234567)"
                )
            )

        return phone

    def clean_email(self):
        """Validate email uniqueness."""
        email = self.cleaned_data.get("email", "").strip().lower()

        # Check uniqueness (excluding current instance if editing)
        qs = Veterinarian.objects.filter(email=email)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)

        if qs.exists():
            raise ValidationError(_("This email is already registered."))

        return email

    def save(self, commit=True):
        """Save veterinarian and address."""
        veterinarian = super().save(commit=commit)

        if commit:
            # Update or create address
            try:
                address = veterinarian.address
                address.province = self.cleaned_data["province"]
                address.locality = self.cleaned_data["locality"]
                address.street = self.cleaned_data["street"]
                address.number = self.cleaned_data["number"]
                address.floor = self.cleaned_data.get("floor", "")
                address.apartment = self.cleaned_data.get("apartment", "")
                address.postal_code = self.cleaned_data.get("postal_code", "")
                address.notes = self.cleaned_data.get("notes", "")
                address.save()
            except Address.DoesNotExist:
                # Create new address
                Address.objects.create(
                    veterinarian=veterinarian,
                    province=self.cleaned_data["province"],
                    locality=self.cleaned_data["locality"],
                    street=self.cleaned_data["street"],
                    number=self.cleaned_data["number"],
                    floor=self.cleaned_data.get("floor", ""),
                    apartment=self.cleaned_data.get("apartment", ""),
                    postal_code=self.cleaned_data.get("postal_code", ""),
                    notes=self.cleaned_data.get("notes", ""),
                )

        return veterinarian


class LaboratoryStaffSignatureForm(forms.ModelForm):
    """Upload or update the digital signature required for pathology reports."""

    class Meta:
        model = LaboratoryStaff
        fields = ["signature_image", "signature_affiliation_text"]
        labels = {
            "signature_image": _("Firma digital"),
            "signature_affiliation_text": _("Texto bajo la firma"),
        }
        help_texts = {
            "signature_image": _(
                "Imagen de su firma (PNG o JPG). Es obligatoria para "
                "completar su incorporación al laboratorio."
            ),
            "signature_affiliation_text": _(
                "Texto completo bajo la imagen de la firma en el PDF "
                "(reemplaza nombre, matrícula y afiliación). Una línea por "
                "renglón. Ejemplo:\n"
                "Dr./Dra. Facundo Moreyra\n"
                "Mat. MP-12345\n"
                "Laboratorio de Anatomía Patológica\n"
                "Facultad de Ciencias Veterinarias"
            ),
        }
        widgets = {
            "signature_image": forms.FileInput(
                attrs={
                    "class": (
                        "block w-full text-sm text-gray-500 file:mr-4 "
                        "file:py-2 file:px-4 file:rounded-lg file:border-0 "
                        "file:text-sm file:font-semibold file:bg-blue-50 "
                        "file:text-blue-700 hover:file:bg-blue-100"
                    ),
                    "accept": "image/*",
                }
            ),
            "signature_affiliation_text": forms.Textarea(
                attrs={
                    "class": (
                        "mt-1 block w-full rounded-md border-gray-300 "
                        "shadow-sm focus:border-blue-500 focus:ring-blue-500"
                    ),
                    "rows": 5,
                    "placeholder": (
                        "Dr./Dra. Nombre Apellido\n"
                        "Mat. MP-12345\n"
                        "Laboratorio de Anatomía Patológica\n"
                        "Facultad de Ciencias Veterinarias"
                    ),
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.signature_image:
            self.fields["signature_image"].required = True
        self.fields["signature_affiliation_text"].required = False

    def clean_signature_image(self):
        """Require a signature when none is stored yet; keep current otherwise."""
        signature = self.cleaned_data.get("signature_image")
        if signature:
            return signature

        if self.instance.signature_image:
            return self.instance.signature_image

        raise ValidationError(
            _("Debe cargar una imagen de firma para continuar.")
        )
