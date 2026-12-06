"""Backfill ProtocolBilling for existing protocols from veterinarian profile."""

from django.db import migrations


def backfill_protocol_billing(apps, schema_editor):
    """Create billing rows for protocols that do not have one yet."""
    Protocol = apps.get_model("protocols", "Protocol")
    ProtocolBilling = apps.get_model("protocols", "ProtocolBilling")
    Address = apps.get_model("accounts", "Address")

    address_by_vet = {
        address.veterinarian_id: address for address in Address.objects.all()
    }

    to_create = []
    for protocol in Protocol.objects.select_related("veterinarian").iterator():
        if ProtocolBilling.objects.filter(protocol_id=protocol.pk).exists():
            continue
        vet = protocol.veterinarian
        address = address_by_vet.get(vet.pk)
        if address is not None:
            parts = [f"{address.street} {address.number}"]
            if address.floor:
                parts.append(f"Floor {address.floor}")
            if address.apartment:
                parts.append(f"Apt {address.apartment}")
            parts.append(f"{address.locality}, {address.province}")
            address_text = ", ".join(parts)
            if address.postal_code:
                address_text += f" ({address.postal_code})"
        else:
            address_text = ""

        to_create.append(
            ProtocolBilling(
                protocol=protocol,
                full_name=f"{vet.first_name} {vet.last_name}".strip(),
                cuil_cuit=vet.cuil_cuit or "",
                address=address_text,
                email=vet.email or "",
                phone=vet.phone or "",
            )
        )

    if to_create:
        ProtocolBilling.objects.bulk_create(to_create, batch_size=500)


def noop_reverse(apps, schema_editor):
    """Keep billing rows on reverse; schema migration removes the table."""
    pass


class Migration(migrations.Migration):
    """Data migration for ProtocolBilling backfill."""

    dependencies = [
        ("protocols", "0026_protocol_billing"),
        ("accounts", "0012_expand_signature_affiliation_captions"),
    ]

    operations = [
        migrations.RunPython(backfill_protocol_billing, noop_reverse),
    ]
