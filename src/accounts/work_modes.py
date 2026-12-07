"""
Active work-mode helpers for multi-profile users (admin + lab + vet).

Session key stores the current UI mode so dashboards and create flows
can present the right surface without changing User.role.
"""

from __future__ import annotations

MODE_ADMIN = "admin"
MODE_LAB = "lab"
MODE_VET = "vet"

SESSION_KEY = "active_work_mode"

VALID_MODES = frozenset({MODE_ADMIN, MODE_LAB, MODE_VET})

MODE_LABELS = {
    MODE_ADMIN: "Administración",
    MODE_LAB: "Laboratorio",
    MODE_VET: "Veterinario",
}


def user_has_laboratory_staff_profile(user) -> bool:
    """Return True if a LaboratoryStaff row exists for the user."""
    if not getattr(user, "is_authenticated", False):
        return False
    from accounts.models import LaboratoryStaff

    return LaboratoryStaff.objects.filter(user_id=user.pk).exists()


def user_has_veterinarian_profile(user) -> bool:
    """Return True if a Veterinarian row exists for the user."""
    if not getattr(user, "is_authenticated", False):
        return False
    from accounts.models import Veterinarian

    return Veterinarian.objects.filter(user_id=user.pk).exists()


def user_can_act_as_veterinarian(user) -> bool:
    """
    Return True when the user may act as protocol comitente.

    Pure veterinarians (role), or trusted internals (admin / lab / histo)
    with a linked Veterinarian profile on the same User.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if user.role == user.Role.VETERINARIO:
        return True
    if not user_has_veterinarian_profile(user):
        return False
    if user.is_admin_user:
        return True
    return user.role in (user.Role.PERSONAL_LAB, user.Role.HISTOPATOLOGO)


def available_work_modes(user) -> list[str]:
    """Return ordered work modes the user may switch into."""
    if not getattr(user, "is_authenticated", False):
        return []

    modes: list[str] = []
    if user.is_admin_user:
        modes.append(MODE_ADMIN)
    if user.is_lab_staff:
        modes.append(MODE_LAB)
    if user_can_act_as_veterinarian(user):
        modes.append(MODE_VET)
    return modes


def default_work_mode(user) -> str | None:
    """Pick a sensible default mode for the user."""
    modes = available_work_modes(user)
    if not modes:
        return None
    if user.is_admin_user and MODE_ADMIN in modes:
        return MODE_ADMIN
    if user.role == user.Role.VETERINARIO and MODE_VET in modes:
        return MODE_VET
    return modes[0]


def get_active_work_mode(request) -> str | None:
    """
    Return the active work mode from the session, normalizing if invalid.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None

    modes = available_work_modes(user)
    if not modes:
        return None

    current = request.session.get(SESSION_KEY)
    if current in modes:
        return current

    chosen = default_work_mode(user)
    if chosen:
        request.session[SESSION_KEY] = chosen
    return chosen


def set_active_work_mode(request, mode: str) -> bool:
    """
    Persist a work mode in the session if the user is allowed to use it.

    Returns:
        bool: True when the mode was stored.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return False
    if mode not in available_work_modes(user):
        return False
    request.session[SESSION_KEY] = mode
    return True
