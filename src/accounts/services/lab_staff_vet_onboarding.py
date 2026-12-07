"""
Attach a Veterinarian profile to existing laboratory staff users.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from accounts.models import Address, LaboratoryStaff, User, Veterinarian
from accounts.work_modes import user_has_veterinarian_profile


def get_lab_staff_needing_vet_profile():
    """
    Return lab/histo users that still lack a Veterinarian profile.

    Returns:
        QuerySet[User]
    """
    vet_ids = set(Veterinarian.objects.values_list("user_id", flat=True))
    candidates = User.objects.filter(
        role__in=[User.Role.PERSONAL_LAB, User.Role.HISTOPATOLOGO],
        is_active=True,
    ).order_by("email")
    missing_ids = [u.pk for u in candidates if u.pk not in vet_ids]
    return User.objects.filter(pk__in=missing_ids).order_by("email")


def user_is_lab_staff_role(user: User) -> bool:
    """Return True for PERSONAL_LAB or HISTOPATOLOGO (not admin-as-lab)."""
    return user.role in (User.Role.PERSONAL_LAB, User.Role.HISTOPATOLOGO)


@transaction.atomic
def complete_lab_staff_veterinarian_profile(
    *,
    user: User,
    first_name: str,
    last_name: str,
    vet_license_number: str | None,
    vet_dni: str | None,
    vet_cuil_cuit: str,
    vet_phone: str,
    province: str,
    locality: str,
    street: str,
    number: str,
    postal_code: str,
    completed_by: User,
) -> Veterinarian:
    """
    Create a verified Veterinarian (+ Address) for an existing lab staff user.

    Keeps User.role unchanged. Raises ValueError on invalid targets.
    """
    if not user_is_lab_staff_role(user):
        raise ValueError(
            "Solo personal de laboratorio puede completar perfil veterinario "
            "con este flujo"
        )
    if user_has_veterinarian_profile(user):
        raise ValueError("Este usuario ya tiene perfil veterinario")
    if not LaboratoryStaff.objects.filter(user_id=user.pk).exists():
        raise ValueError(
            "El usuario debe tener perfil de personal de laboratorio"
        )

    veterinarian = Veterinarian.objects.create(
        user=user,
        first_name=first_name or user.first_name,
        last_name=last_name or user.last_name,
        license_number=vet_license_number or None,
        dni=vet_dni or None,
        cuil_cuit=vet_cuil_cuit,
        phone=vet_phone,
        email=user.email,
        is_verified=True,
        verified_by=completed_by,
        verified_at=timezone.now(),
        verification_notes=(
            "Habilitado al completar perfil veterinario de personal de lab"
        ),
    )
    Address.objects.create(
        veterinarian=veterinarian,
        province=province,
        locality=locality,
        street=street,
        number=number,
        postal_code=postal_code or "",
    )
    return veterinarian
