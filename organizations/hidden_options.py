"""Options the MakeSetu technology team hides for every organization.

Hidden options are switched off, not deleted: their code, tables and tests
stay in the repository, and showing one again is taking its key off the list
(docs/hidden-features.md says what to check first, per key).

A hidden option:
  * leaves the web app's menus, tabs and buttons, and its pages show a short
    notice instead (frontend/apps/web/src/lib/options.ts, keep in step);
  * answers 404 "not available" on the API paths listed in API_PATHS below
    (HiddenApiMiddleware), so no client can reach it. Options whose endpoints
    are shared with pages that stay visible list no paths: for them hiding is
    display only;
  * may switch a workflow to its simpler form. While 'purchase.receipts' is
    hidden, bills are entered for what's ordered and not yet billed (not what's
    received), and bills move the order's status; while 'sales.dispatches' is
    hidden, invoices are raised for what's ordered and not yet invoiced.

Companies have no setting for this. The list is HIDDEN_OPTIONS in the Django
settings when set there, otherwise DEFAULT_HIDDEN below; changing it is a
release. Before a release hides more, run

    python manage.py check_hidden_options

to find organizations with open work in what would be hidden.
"""
import re

from django.conf import settings
from django.core.checks import Error, register
from django.http import JsonResponse

# Every option that can be hidden, with what people know it as.
OPTIONS = {
    'qc': 'QC (main menu)',
    'approvals': 'Approvals (main menu)',
    'production': 'Production (main menu)',
    'inventory': 'Inventory (main menu); items stay open as Part master',
    'purchase.rfqs': 'Purchase → RFQs',
    'purchase.quotations_received': 'Purchase → Quotations received',
    'purchase.receipts': 'Purchase → Goods receipts',
    'purchase.notes': 'Purchase → Supplier notes',
    'purchase.rfq_report': 'Purchase → RFQ report',
    'sales.find_work': 'Sales → Find work',
    'sales.rfqs_received': 'Sales → RFQs received',
    'sales.quotations': 'Sales → Quotations',
    'sales.orders_received': 'Sales → Orders received',
    'sales.dispatches': 'Sales → Dispatches',
    'sales.notes': 'Sales → Credit/debit notes',
    'sales.quote_report': 'Sales → Quote report',
    'accounts.tds': 'Accounts → TDS',
    'accounts.msme': 'Accounts → MSME',
    'accounts.gst_portal': 'Accounts → E-invoice & EWB',
    'accounts.gst_returns': 'Accounts → GST returns',
    'production.work_orders': 'Production → Work orders',
    'production.entries': 'Production → Production entries',
    'production.boms': 'Production → Bills of materials',
    'production.costing': 'Production → Costing',
    'production.mrp': 'Production → MRP',
    'production.maintenance': 'Production → Maintenance',
    'inventory.batches': 'Inventory → Batches',
    'partners.discover': 'Partners → Discover suppliers',
    'settings.marketplace_profile': 'Settings → Marketplace profile',
    'settings.names': 'Settings → Names and sources',
    'settings.teams': 'Settings → Teams',
    'settings.approval_rules': 'Settings → Approvals (approval rules)',
    'orders.progress_panel': 'Order progress and rating panel on order pages',
}

# Other pages depend on these, so they can never be hidden.
NEVER_HIDDEN = {
    'sales.orders': 'customer POs are entered here',
    'sales.invoices': 'Receivables and GST returns read them',
    'purchase.orders': 'bills can pre-fill from them',
    'purchase.bills': 'Payables and Purchase allocation read them',
    'purchase.allocations': 'material cost on sales orders comes from them',
    'parts': 'Part master: sales order and bill lines pick their parts here',
    'messages': 'MakeSetu partners write here',
}

# API paths (under /api/v1/) each option answers "not available" on while hidden.
# Only endpoints no visible page needs; a regular expression matched from the start.
API_PATHS = {
    'qc': [r'qc/'],
    'production': [r'production/', r'boms\b', r'work-orders\b', r'job-work\b', r'maintenance/', r'mrp\b'],
    'production.work_orders': [r'work-orders\b'],
    'production.entries': [r'production/entries\b'],
    'production.boms': [r'boms\b'],
    'production.costing': [r'production/costs\b', r'production/cost-settings\b'],
    'production.mrp': [r'mrp\b'],
    'production.maintenance': [r'maintenance/'],
    'inventory': [r'stock\b', r'batches\b', r'batch-labels/'],
    'inventory.batches': [r'batches\b', r'batch-labels/'],
    'purchase.rfqs': [r'rfqs\b'],
    'purchase.quotations_received': [r'purchase/quotations-received\b'],
    'purchase.receipts': [r'goods-receipts\b', r'purchase-orders/\d+/receipts\b'],
    'purchase.rfq_report': [r'purchase/rfq-report\b'],
    'sales.find_work': [r'sales/find-work\b'],
    'sales.rfqs_received': [r'sales/rfqs-received\b', r'sales/rfqs/', r'sales/quote-templates\b'],
    'sales.quotations': [r'quotations\b'],
    'sales.orders_received': [r'sales/orders-received\b'],
    'sales.dispatches': [r'dispatches\b', r'sales-orders/\d+/dispatches\b'],
    'sales.quote_report': [r'sales/quote-report\b'],
    'accounts.tds': [r'tds/(?:register|26q|deposits)'],  # tds/sections stays: partner settings use it
    'accounts.msme': [r'accounts/msme\b'],
    'accounts.gst_portal': [r'gst-portal/'],
    'accounts.gst_returns': [r'gst-returns/'],
    'partners.discover': [r'marketplace/suppliers\b'],
    'settings.marketplace_profile': [r'organization/marketplace-profile\b'],
    'settings.teams': [r'teams\b'],
    'settings.approval_rules': [r'approval-rules\b'],
    # Shared with visible pages, so display only:
    #   approvals (the inbox counts feed the approval chain on documents),
    #   purchase.notes / sales.notes (bill and invoice pages show their notes),
    #   settings.names (sales orders use PO names and channels),
    #   orders.progress_panel (a panel, not a page).
}

# Decided on 2026-12-12 (order to payment v2): the focused menu. Every option
# except Settings → Teams and Settings → Approvals, which stay visible.
DEFAULT_HIDDEN = tuple(key for key in OPTIONS if key not in ('settings.teams', 'settings.approval_rules'))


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


def is_hidden(key):
    return key in configured() and key in OPTIONS


def _compiled():
    keys = hidden()
    cache = getattr(_compiled, 'cache', None)
    if cache and cache[0] == keys:
        return cache[1]
    patterns = [(key, re.compile(r'/api/v1/(?:' + '|'.join(API_PATHS[key]) + ')'))
                for key in keys if API_PATHS.get(key)]
    _compiled.cache = (keys, patterns)
    return patterns


def hidden_api_option(path):
    """The hidden option whose API `path` belongs to, if any."""
    for key, pattern in _compiled():
        if pattern.match(path):
            return key
    return None


class HiddenApiMiddleware:
    """Answers 404 on the API of hidden options, before any view runs."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith('/api/v1/'):
            key = hidden_api_option(request.path)
            if key:
                return JsonResponse({'detail': f"{OPTIONS[key]} isn't available in this version.",
                                     'hidden_option': key}, status=404)
        return self.get_response(request)
