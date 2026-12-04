"""Gives existing organizations' built-in Production Planner and Machine
Operator roles the new maintenance permissions, as a new organization's
roles get them (organizations.catalog.DEFAULT_ROLES). Only adds."""
from django.db import migrations

GRANTS = {
    'maintenance.manage': ("Plan and record machine maintenance", ['production_planner']),
    'breakdown.report': ("Report a machine breakdown", ['production_planner', 'machine_operator']),
}


def grant(apps, schema_editor):
    Permission = apps.get_model('organizations', 'Permission')
    Role = apps.get_model('organizations', 'Role')
    for code, (label, roles) in GRANTS.items():
        permission, _ = Permission.objects.get_or_create(code=code, defaults={'label': label, 'module': 'Production'})
        for role in Role.objects.filter(key__in=roles, is_system=True):
            role.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [
        ('production', '0004_grant_costing_permission'),
        ('organizations', '0006_businessrelationship_msme_activity_and_more'),
    ]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
