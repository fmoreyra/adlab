"""
Helpers for protocol billing («Facturar a») defaults and persistence.
"""

from accounts.models import Address, Veterinarian
from protocols.models import Protocol, ProtocolBilling


def billing_defaults_from_veterinarian(veterinarian: Veterinarian) -> dict:
    """
    Build initial billing field values from a veterinarian profile.

    Args:
        veterinarian: Veterinarian whose profile supplies defaults.

    Returns:
        dict: Keys full_name, cuil_cuit, address, email, phone.
    """
    address_text = ""
    try:
        address_text = veterinarian.address.get_full_address()
    except Address.DoesNotExist:
        address_text = ""

    return {
        "full_name": veterinarian.get_full_name(),
        "cuil_cuit": veterinarian.cuil_cuit or "",
        "address": address_text,
        "email": veterinarian.email or "",
        "phone": veterinarian.phone or "",
    }


def billing_form_data_from_veterinarian(veterinarian: Veterinarian) -> dict:
    """
    Return POST-ready billing_* keys from veterinarian defaults.

    Useful for tests and programmatic form submissions.
    """
    defaults = billing_defaults_from_veterinarian(veterinarian)
    return {
        "billing_full_name": defaults["full_name"],
        "billing_cuil_cuit": defaults["cuil_cuit"],
        "billing_address": defaults["address"],
        "billing_email": defaults["email"],
        "billing_phone": defaults["phone"],
    }


def save_protocol_billing(
    protocol: Protocol, cleaned_data: dict
) -> ProtocolBilling:
    """
    Create or update ProtocolBilling from form cleaned_data.

    Args:
        protocol: Protocol instance to attach billing to.
        cleaned_data: Form data including billing fields.

    Returns:
        ProtocolBilling: Saved billing row.
    """
    defaults = {
        "full_name": cleaned_data["billing_full_name"],
        "cuil_cuit": cleaned_data["billing_cuil_cuit"],
        "address": cleaned_data["billing_address"],
        "email": cleaned_data["billing_email"],
        "phone": cleaned_data["billing_phone"],
    }
    billing, _created = ProtocolBilling.objects.update_or_create(
        protocol=protocol,
        defaults=defaults,
    )
    return billing
