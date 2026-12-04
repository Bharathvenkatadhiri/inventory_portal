"""Every permission in the ERP and the default roles a new organization
starts with. A role is a set of these permission codes; organizations can
change their roles, or add their own, later.

Each permission belongs to a plan feature (plans.erp), and to a side when
it only makes sense for a company that buys (purchase) or sells (sales).
organizations.access checks all three: the role, the side being switched
on, and the plan.
"""
from plans import erp

BUYING, SELLING = 'buying', 'selling'

# code: (label, module shown in the roles screen, plan feature, side or None)
PERMISSIONS = {
    'org.manage': ("Manage company settings", 'Admin', erp.ADMIN, None),
    'users.manage': ("Invite people and assign roles", 'Admin', erp.ADMIN, None),
    'roles.manage': ("Create and edit roles", 'Admin', erp.ADMIN, None),
    'partners.manage': ("Invite and approve customers and suppliers", 'Admin', erp.ADMIN, None),
    'billing.manage': ("Manage the plan and payments", 'Admin', erp.ADMIN, None),
    'audit.view': ("See the audit log (who changed what)", 'Admin', erp.MAINTENANCE_AUDIT, None),

    'po.create': ("Create purchase orders", 'Purchase', erp.PURCHASE, BUYING),
    'po.approve': ("Approve purchase orders", 'Purchase', erp.APPROVALS, BUYING),
    'purchase_bill.create': ("Enter purchase bills", 'Purchase', erp.GST_INVOICING, BUYING),
    'purchase_bill.approve': ("Approve purchase bills", 'Purchase', erp.APPROVALS, BUYING),

    'quotation.create': ("Create quotations", 'Sales', erp.SALES, SELLING),
    'so.create': ("Create sales orders", 'Sales', erp.SALES, SELLING),
    'so.approve': ("Approve sales orders", 'Sales', erp.APPROVALS, SELLING),

    'grn.post': ("Post goods receipts (GRN)", 'Store', erp.INVENTORY, BUYING),
    'stock.issue': ("Issue stock", 'Store', erp.INVENTORY, None),
    'dispatch.post': ("Post dispatches", 'Store', erp.INVENTORY, SELLING),
    'stock.view': ("View stock", 'Store', erp.INVENTORY, None),
    'items.manage': ("Create and edit items", 'Store', erp.MASTERS, None),
    'warehouses.manage': ("Manage warehouses", 'Store', erp.MASTERS, None),
    'stock.adjust': ("Enter opening stock and stock adjustments", 'Store', erp.INVENTORY, None),
    'gate_entry.record': ("Record gate entries (vehicles in and out)", 'Store', erp.INVENTORY, None),

    'bom.manage': ("Manage bills of materials", 'Production', erp.BOM, None),
    'production.record': ("Record production", 'Production', erp.BOM, None),
    'work_order.manage': ("Create and update work orders", 'Production', erp.MULTI_LEVEL_BOM, None),
    'job_work.manage': ("Send goods for job work and receive them back", 'Production', erp.JOB_WORK, BUYING),
    'costing.manage': ("Set cost rates and see production costs", 'Production', erp.PRODUCTION_COSTING, None),
    'maintenance.manage': ("Plan and record machine maintenance", 'Production', erp.MAINTENANCE_AUDIT, None),
    'breakdown.report': ("Report a machine breakdown", 'Production', erp.MAINTENANCE_AUDIT, None),
    'mrp.plan': ("See MRP: what to make and buy", 'Production', erp.MRP, None),
    'job.manage': ("Run job costing: jobs, their costs and margins", 'Production', erp.PRODUCTION_COSTING, None),

    'inspection.record': ("Record QC inspections", 'QC', erp.QC, None),

    # The marketplace: a feature of every plan (plans.erp.MARKETPLACE).
    'marketplace.rfq': ("Post RFQs to the marketplace and find suppliers", 'Marketplace', erp.MARKETPLACE, BUYING),
    'marketplace.quote': ("Find work on the marketplace and quote", 'Marketplace', erp.MARKETPLACE, SELLING),
    'marketplace.profile': ("Edit the company's marketplace profile", 'Marketplace', erp.MARKETPLACE, None),
    'order.progress': ("Post progress, photos and shipment on orders received", 'Marketplace', erp.MARKETPLACE, SELLING),

    'invoice.create': ("Raise GST invoices", 'Accounts', erp.GST_INVOICING, SELLING),
    'payment.record': ("Record payments", 'Accounts', erp.GST_INVOICING, None),
    'payment.approve': ("Approve payments", 'Accounts', erp.APPROVALS, None),
    'ledger.view': ("View ledgers", 'Accounts', erp.GST_INVOICING, None),
}

ORG_ADMIN = 'org_admin'

# Full users are office staff. Light users are shop-floor and support staff
# who do one or two simple tasks; they cost much less, so a factory gives
# everyone their own login instead of sharing one. A light role can only
# ever hold these permissions (enforced on Role, and again by access.check).
FULL, LIGHT = 'full', 'light'
USER_TYPE_CHOICES = [(FULL, 'Full user'), (LIGHT, 'Light user')]
LIGHT_PERMISSIONS = {
    'grn.post', 'stock.issue', 'stock.view', 'production.record', 'inspection.record', 'gate_entry.record',
    'so.create', 'breakdown.report',
}

# key: (name, description, permission codes, user type). The Org Admin has everything.
DEFAULT_ROLES = {
    ORG_ADMIN: ("Org Admin", "Manages company settings, people and roles", list(PERMISSIONS), FULL),
    'purchase_manager': ("Purchase Manager", "Creates and approves purchase orders and bills", [
        'po.create', 'po.approve', 'purchase_bill.create', 'purchase_bill.approve', 'stock.view', 'items.manage',
        'marketplace.rfq',
    ], FULL),
    'purchase_executive': ("Purchase Executive", "Creates purchase orders and enters bills", [
        'po.create', 'purchase_bill.create', 'stock.view', 'marketplace.rfq',
    ], FULL),
    'sales_manager': ("Sales Manager", "Handles and approves quotations and sales orders", [
        'quotation.create', 'so.create', 'so.approve', 'invoice.create', 'stock.view', 'marketplace.quote',
        'order.progress',
    ], FULL),
    'sales_executive': ("Sales Executive", "Prepares quotations and sales orders", [
        'quotation.create', 'so.create', 'stock.view', 'marketplace.quote',
    ], FULL),
    'store': ("Store / Warehouse", "Receives goods, issues stock and dispatches", [
        'grn.post', 'stock.issue', 'dispatch.post', 'stock.view', 'items.manage', 'warehouses.manage', 'stock.adjust',
        'job_work.manage', 'order.progress',
    ], FULL),
    'production_planner': ("Production Planner", "Maintains BOMs and work orders", [
        'bom.manage', 'production.record', 'work_order.manage', 'stock.view', 'items.manage', 'job_work.manage',
        'costing.manage', 'maintenance.manage', 'breakdown.report', 'mrp.plan', 'job.manage', 'order.progress',
    ], FULL),
    'accounts': ("Accounts", "Invoices, payments and ledgers", [
        'invoice.create', 'purchase_bill.create', 'purchase_bill.approve', 'payment.record', 'payment.approve',
        'ledger.view', 'costing.manage', 'job.manage',
    ], FULL),
    'qc': ("QC", "Records inspections", ['inspection.record', 'stock.view'], FULL),

    # Light users.
    'store_keeper': ("Store Keeper", "Records material received (GRN) and stock issued", [
        'grn.post', 'stock.issue', 'stock.view',
    ], LIGHT),
    'machine_operator': ("Machine Operator", "Enters quantity produced and rejected, reports breakdowns",
                         ['production.record', 'breakdown.report'], LIGHT),
    'qc_inspector': ("QC Inspector", "Marks inspections pass or fail", ['inspection.record'], LIGHT),
    'security': ("Security / Gate", "Records vehicles in and out at the gate", ['gate_entry.record'], LIGHT),
    'field_sales': ("Field Sales", "Checks stock and books orders on the phone", ['stock.view', 'so.create'], LIGHT),
}


def feature_of(code):
    return PERMISSIONS[code][2]


def side_of(code):
    return PERMISSIONS[code][3]


def sync_permissions(**kwargs):
    """Makes the Permission table match PERMISSIONS after every migrate, so
    adding a permission here needs no data migration. Codes no longer listed
    are left alone (roles may still hold them); they just never pass a check."""
    from django.db import connections

    from .models import Permission

    using = kwargs.get('using', 'default')
    # post_migrate also fires after migrating backwards (migration tests),
    # when this table may not exist yet.
    if Permission._meta.db_table not in connections[using].introspection.table_names():
        return
    for code, (label, module, _feature, _side) in PERMISSIONS.items():
        Permission.objects.using(using).update_or_create(code=code, defaults={'label': label, 'module': module})
    # The Org Admin has everything, including permissions added later.
    from .models import Role
    every = list(Permission.objects.using(using).filter(code__in=PERMISSIONS))
    for role in Role.objects.using(using).filter(key=ORG_ADMIN):
        role.permissions.add(*every)
