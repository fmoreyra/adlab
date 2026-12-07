"""
Create or complete full administrator profiles (Lab + Vet).
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from accounts.models import Address, LaboratoryStaff, User, Veterinarian
from accounts.work_modes import (
    user_has_laboratory_staff_profile,
    user_has_veterinarian_profile,
)


def get_admins_needing_onboarding():
    """
    Return ADMIN users missing at least one of Lab/Vet profiles.

    Returns:
        QuerySet[User]
    """
    lab_ids = set(LaboratoryStaff.objects.values_list("user_id", flat=True))
    vet_ids = set(Veterinarian.objects.values_list("user_id", flat=True))
    admin_ids = list(
        User.objects.filter(role=User.Role.ADMIN).values_list("pk", flat=True)
    )
    incomplete = [
        pk for pk in admin_ids if pk not in lab_ids or pk not in vet_ids
    ]
    return User.objects.filter(pk__in=incomplete).order_by("email")


def missing_profiles_for_user(user: User) -> dict[str, bool]:
    """Return which profiles are missing for an admin user."""
    return {
        "laboratory_staff": not user_has_laboratory_staff_profile(user),
        "veterinarian": not user_has_veterinarian_profile(user),
    }


@transaction.atomic
def create_full_administrator(
    *,
    email: str,
    password: str,
    first_name: str,
    last_name: str,
    lab_license_number: str,
    lab_position: str,
    lab_specialty: str,
    lab_phone: str,
    can_create_reports: bool,
    vet_license_number: str | None,
    vet_dni: str | None,
    vet_cuil_cuit: str,
    vet_phone: str,
    province: str,
    locality: str,
    street: str,
    number: str,
    postal_code: str,
    created_by: User,
) -> tuple[User, LaboratoryStaff, Veterinarian]:
    """
    Create a new ADMIN user with LaboratoryStaff and Veterinarian profiles.

    Veterinarian is created already enabled (is_verified=True).
    """
    email_normalized = email.lower().strip()
    user = User.objects.create_user(
        email=email_normalized,
        username=email_normalized,
        password=password,
        first_name=first_name,
        last_name=last_name,
        role=User.Role.ADMIN,
        is_active=True,
        email_verified=True,
    )

    lab_staff = LaboratoryStaff.objects.create(
        user=user,
        first_name=first_name,
        last_name=last_name,
        license_number=lab_license_number,
        position=lab_position or "",
        specialty=lab_specialty or "",
        phone_number=lab_phone or "",
        can_create_reports=can_create_reports,
    )

    veterinarian = Veterinarian.objects.create(
        user=user,
        first_name=first_name,
        last_name=last_name,
        license_number=vet_license_number or None,
        dni=vet_dni or None,
        cuil_cuit=vet_cuil_cuit,
        phone=vet_phone,
        email=email_normalized,
        is_verified=True,
        verified_by=created_by,
        verified_at=timezone.now(),
        verification_notes="Habilitado al crear administrador completo",
    )
    Address.objects.create(
        veterinarian=veterinarian,
        province=province,
        locality=locality,
        street=street,
        number=number,
        postal_code=postal_code or "",
    )
    return user, lab_staff, veterinarian


@transaction.atomic
def complete_admin_profiles(
    *,
    user: User,
    first_name: str,
    last_name: str,
    lab_license_number: str,
    lab_position: str,
    lab_specialty: str,
    lab_phone: str,
    can_create_reports: bool,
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
) -> tuple[User, LaboratoryStaff | None, Veterinarian | None]:
    """
    Create missing Lab/Vet profiles for an existing ADMIN user.

    Existing profiles are left untouched.
    """
    if user.role != User.Role.ADMIN:
        raise ValueError(
            "Solo se pueden completar perfiles de administradores"
        )

    missing = missing_profiles_for_user(user)
    lab_staff = None
    veterinarian = None

    if missing["laboratory_staff"]:
        lab_staff = LaboratoryStaff.objects.create(
            user=user,
            first_name=first_name or user.first_name,
            last_name=last_name or user.last_name,
            license_number=lab_license_number,
            position=lab_position or "",
            specialty=lab_specialty or "",
            phone_number=lab_phone or "",
            can_create_reports=can_create_reports,
        )

    if missing["veterinarian"]:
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
                "Habilitado al completar administrador completo"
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

    return user, lab_staff, veterinarian
