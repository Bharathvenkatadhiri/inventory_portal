"""Gives existing organizations' built-in Production Planner and Accounts
roles the job costing permission (organizations.catalog.DEFAULT_ROLES). Only adds."""
from django.db import migrations


def grant(apps, schema_editor):
    Permission = apps.get_model('organizations', 'Permission')
    Role = apps.get_model('organizations', 'Role')
    permission, _ = Permission.objects.get_or_create(
        code='job.manage', defaults={'label': "Run job costing: jobs, their costs and margins", 'module': 'Production'})
    for role in Role.objects.filter(key__in=['production_planner', 'accounts'], is_system=True):
        role.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [('jobs', '0001_initial'), ('organizations', '0006_businessrelationship_msme_activity_and_more')]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
