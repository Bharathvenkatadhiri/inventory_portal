"""Gives existing organizations' built-in roles the marketplace permissions
(organizations.catalog.DEFAULT_ROLES). Only adds; the Org Admin gets every
permission anyway (catalog.sync_permissions after migrate)."""
from django.db import migrations

GRANTS = {
    'marketplace.rfq': ("Post RFQs to the marketplace and find suppliers", ['purchase_manager', 'purchase_executive']),
    'marketplace.quote': ("Find work on the marketplace and quote", ['sales_manager', 'sales_executive']),
    'marketplace.profile': ("Edit the company's marketplace profile", []),
    'order.progress': ("Post progress, photos and shipment on orders received", ['sales_manager', 'store', 'production_planner']),
}


def grant(apps, schema_editor):
    Permission = apps.get_model('organizations', 'Permission')
    Role = apps.get_model('organizations', 'Role')
    for code, (label, roles) in GRANTS.items():
        permission, _ = Permission.objects.get_or_create(code=code, defaults={'label': label, 'module': 'Marketplace'})
        for role in Role.objects.filter(key__in=roles, is_system=True):
            role.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [('organizations', '0006_businessrelationship_msme_activity_and_more')]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
