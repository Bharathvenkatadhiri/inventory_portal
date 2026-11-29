"""Gives existing organizations' built-in Production Planner role the new
MRP permission (organizations.catalog.DEFAULT_ROLES). Only adds."""
from django.db import migrations


def grant(apps, schema_editor):
    Permission = apps.get_model('organizations', 'Permission')
    Role = apps.get_model('organizations', 'Role')
    permission, _ = Permission.objects.get_or_create(code='mrp.plan', defaults={'label': "See MRP: what to make and buy", 'module': 'Production'})
    for role in Role.objects.filter(key='production_planner', is_system=True):
        role.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [('production', '0005_grant_maintenance_permissions')]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
