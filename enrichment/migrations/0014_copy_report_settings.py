from django.db import migrations
from django_safemigrate import Safe

MODELS = {
    "advisee_signups": "AdviseeSignupsSettings",
    "advisor_signups": "AdvisorSignupsSettings",
    "facilitator_signups": "FacilitatorSignupsSettings",
    "all_signups": "AllSignupsSettings",
    "unassigned_advisor": "UnassignedAdvisorsSettings",
    "unassigned_admin_week": "UnassignedAdminsWeekSettings",
    "unassigned_admin_day": "UnassignedAdminsDaySettings",
}

ADDRESS_FIELDS = {
    "to": "to_addresses",
    "cc": "cc_addresses",
    "bcc": "bcc_addresses",
    "reply-to": "reply_to_addresses",
}


def _addresses(config) -> dict[str, str]:
    lines: dict[str, set[str]] = {field: set() for field in ADDRESS_FIELDS.values()}

    for address in config.addresses.all():
        line = address.address
        if address.name:
            line = f"{address.name} <{address.address}>"
        lines[ADDRESS_FIELDS[address.field]].add(line)

    return {field: "\n".join(sorted(values)) for field, values in lines.items()}


def copy_settings(apps, schema_editor):
    EmailConfig = apps.get_model("enrichment", "EmailConfig")
    copied: dict[str, dict] = {}

    # Enabled configs first, so a disabled one never takes the place of one
    for config in EmailConfig.objects.order_by("-enabled", "pk"):
        key = config.report

        # There were two of these, told apart by the days they covered
        if key == "unassigned_admin":
            key += "_week" if config.end > config.start else "_day"

        if key not in MODELS:
            continue

        values = {
            "enabled": config.enabled,
            "from_name": config.from_name,
            "from_address": config.from_address,
            **_addresses(config),
        }

        if key not in copied:
            copied[key] = values
        elif config.enabled and values != copied[key]:
            # Stop the deploy rather than silently change who gets an email
            raise ValueError(f"The {key} email configs have different settings")

    for key, name in MODELS.items():
        model = apps.get_model("enrichment", name)
        model.objects.update_or_create(pk=1, defaults=copied.get(key, {}))


class Migration(migrations.Migration):
    safe = Safe.before_deploy

    dependencies = [("enrichment", "0013_report_settings")]

    operations = [migrations.RunPython(copy_settings, migrations.RunPython.noop)]
