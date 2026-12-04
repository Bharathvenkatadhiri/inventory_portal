"""Options the MakeSetu technology team hides for every organization.

Hiding is display only: a hidden option leaves the web app's menus, tabs and
buttons, and its pages show a short notice instead. Its API endpoints, data,
plan features and permissions are untouched, so the mobile app, integrations
and any open work keep working, and showing an option again is just taking
its key off the list.

Companies have no setting for this. The list is HIDDEN_OPTIONS in the Django
settings when set there, otherwise DEFAULT_HIDDEN below; changing it is a
release. Before a release hides more, run

    python manage.py check_hidden_options

to find organizations with open work in what would be hidden.

The web app maps each key to its page (frontend/apps/web/src/lib/options.ts);
keep the two lists in step.
"""
from django.conf import settings
from django.core.checks import Error, register

# Every option that can be hidden, with what people know it as.
OPTIONS = {
    'qc': 'QC (main menu)',
    'approvals': 'Approvals (main menu)',
    'purchase.rfqs': 'Purchase → RFQs',
    'purchase.quotations_received': 'Purchase → Quotations received',
    'purchase.rfq_report': 'Purchase → RFQ report',
    'sales.find_work': 'Sales → Find work',
    'sales.rfqs_received': 'Sales → RFQs received',
    'sales.quote_report': 'Sales → Quote report',
    'production.work_orders': 'Production → Work orders',
    'production.entries': 'Production → Production entries',
    'production.boms': 'Production → Bills of materials',
    'production.costing': 'Production → Costing',
    'production.mrp': 'Production → MRP',
    'production.maintenance': 'Production → Maintenance',
    'inventory.batches': 'Inventory → Batches',
    'partners.discover': 'Partners → Discover suppliers',
    'settings.marketplace_profile': 'Settings → Marketplace profile',
    'settings.teams': 'Settings → Teams',
    'settings.approval_rules': 'Settings → Approvals (approval rules)',
    'orders.progress_panel': 'Order progress and rating panel on order pages',
}

# Other pages depend on these, so they can never be hidden.
NEVER_HIDDEN = {
    'sales.orders': 'customer POs are entered here',
    'sales.orders_received': 'MakeSetu orders arrive here',
    'sales.invoices': 'Receivables and GST returns read them',
    'purchase.orders': 'goods receipts and bills hang off them',
    'purchase.bills': 'Payables, TDS and MSME read them',
    'inventory.items': 'every document picks its lines from Items',
    'inventory.warehouses': 'stock is kept in them',
    'messages': 'MakeSetu partners write here',
}

# Decided on 2026-12-04: all of them, for every organization.
DEFAULT_HIDDEN = tuple(OPTIONS)


def configured():
    """The list as configured, before checking it."""
    return list(getattr(settings, 'HIDDEN_OPTIONS', DEFAULT_HIDDEN))


def hidden():
    """The keys hidden for everyone, sorted. Unknown keys are left out (the
    system check below reports them)."""
    return sorted({key for key in configured() if key in OPTIONS})


@register()
def check_hidden_options(app_configs, **kwargs):
    errors = []
    for key in configured():
        if key in NEVER_HIDDEN:
            errors.append(Error(f"HIDDEN_OPTIONS lists {key!r}, which can't be hidden: {NEVER_HIDDEN[key]}.",
                                hint="Take it off the list.", id='options.E001'))
        elif key not in OPTIONS:
            errors.append(Error(f"HIDDEN_OPTIONS lists {key!r}, which isn't an option.",
                                hint="Use a key from organizations.hidden_options.OPTIONS.", id='options.E002'))
    return errors
