import { createRootRoute, createRoute, createRouter, lazyRouteComponent, Link, redirect } from "@tanstack/react-router";

import { AppShell } from "./components/AppShell";
import { AccountsLayout } from "./pages/accounts/AccountsLayout";
import { PayablesPage, ReceivablesPage } from "./pages/accounts/OutstandingPage";
import { PaymentsPage } from "./pages/accounts/PaymentsPage";
import { HomePage } from "./pages/HomePage";
import { ProductionIndex, ProductionLayout } from "./pages/production/ProductionLayout";
import { InventoryLayout } from "./pages/inventory/InventoryLayout";
import { ItemsPage, PartMasterPage } from "./pages/inventory/ItemsPage";
import { AllocationsPage } from "./pages/allocation/AllocationsPage";
import { GstPortalPage } from "./components/GstPortal";
import { PartnersPage } from "./pages/PartnersPage";
import { ProfilePage } from "./pages/ProfilePage";
import { BillsPage } from "./pages/purchase/BillsPage";
import { BillEditor } from "./pages/purchase/BillEditor";
import { OrderDetailPage } from "./pages/purchase/OrderDetailPage";
import { OrderEditor } from "./pages/purchase/OrderEditor";
import { OrdersPage } from "./pages/purchase/OrdersPage";
import { PurchaseLayout } from "./pages/purchase/PurchaseLayout";
import { InvoicesPage } from "./pages/sales/InvoicesPage";
import { SalesLayout } from "./pages/sales/SalesLayout";
import { SalesOrderDetailPage } from "./pages/sales/SalesOrderDetailPage";
import { SalesOrderEditor } from "./pages/sales/SalesOrderEditor";
import { SalesOrdersPage } from "./pages/sales/SalesOrdersPage";
import { BillingPage } from "./pages/settings/BillingPage";
import { CompanyPage } from "./pages/settings/CompanyPage";
import { PeoplePage } from "./pages/settings/PeoplePage";
import { RolesPage } from "./pages/settings/RolesPage";
import { SettingsLayout } from "./pages/settings/SettingsLayout";
import { AuditPage } from "./pages/settings/AuditPage";
import { ApprovalRulesPage, ApprovalsInboxPage } from "./components/Approvals";
import { TeamsPage } from "./pages/settings/TeamsPage";
import { MessagesPage } from "./pages/MessagesPage";

// Pages of options hidden for everyone (lib/options.ts, organizations/hidden_options.py) are
// lazy: their code is only downloaded if someone opens one. The routes stay, so showing an
// option again is taking its key off the hidden list.
const GstReturnsPage = lazyRouteComponent(() => import("./pages/accounts/GstReturnsPage"), "GstReturnsPage");
const TdsPage = lazyRouteComponent(() => import("./pages/accounts/TdsPage"), "TdsPage");
const QcPage = lazyRouteComponent(() => import("./pages/quality/QcPage"), "QcPage");
const BomsPage = lazyRouteComponent(() => import("./pages/production/BomsPage"), "BomsPage");
const CostingPage = lazyRouteComponent(() => import("./pages/production/CostingPage"), "CostingPage");
const MaintenancePage = lazyRouteComponent(() => import("./pages/production/MaintenancePage"), "MaintenancePage");
const MrpPage = lazyRouteComponent(() => import("./pages/production/MrpPage"), "MrpPage");
const JobsPage = lazyRouteComponent(() => import("./pages/production/JobsPage"), "JobsPage");
const JobReportPage = lazyRouteComponent(() => import("./pages/production/JobReportPage"), "JobReportPage");
const JobWorkPage = lazyRouteComponent(() => import("./pages/production/JobWorkPage"), "JobWorkPage");
const WorkOrdersPage = lazyRouteComponent(() => import("./pages/production/WorkOrdersPage"), "WorkOrdersPage");
const ProductionPage = lazyRouteComponent(() => import("./pages/production/ProductionPage"), "ProductionPage");
const SalesNotesPage = lazyRouteComponent(() => import("./pages/notes/NotesPage"), "SalesNotesPage");
const SupplierNotesPage = lazyRouteComponent(() => import("./pages/notes/NotesPage"), "SupplierNotesPage");
const BatchesPage = lazyRouteComponent(() => import("./pages/inventory/BatchesPage"), "BatchesPage");
const MsmePage = lazyRouteComponent(() => import("./pages/accounts/MsmePage"), "MsmePage");
const QuotationReceivedPage = lazyRouteComponent(() => import("./pages/purchase/QuotationsReceivedPage"), "QuotationReceivedPage");
const QuotationsReceivedPage = lazyRouteComponent(() => import("./pages/purchase/QuotationsReceivedPage"), "QuotationsReceivedPage");
const RfqDetailPage = lazyRouteComponent(() => import("./pages/purchase/RfqsPage"), "RfqDetailPage");
const RfqEditor = lazyRouteComponent(() => import("./pages/purchase/RfqsPage"), "RfqEditor");
const RfqsPage = lazyRouteComponent(() => import("./pages/purchase/RfqsPage"), "RfqsPage");
const QuotationDetailPage = lazyRouteComponent(() => import("./pages/sales/QuotationsPage"), "QuotationDetailPage");
const QuotationEditor = lazyRouteComponent(() => import("./pages/sales/QuotationsPage"), "QuotationEditor");
const QuotationsPage = lazyRouteComponent(() => import("./pages/sales/QuotationsPage"), "QuotationsPage");
const RfqsReceivedPage = lazyRouteComponent(() => import("./pages/sales/RfqsReceivedPage"), "RfqsReceivedPage");
const StockPage = lazyRouteComponent(() => import("./pages/inventory/StockPage"), "StockPage");
const WarehousesPage = lazyRouteComponent(() => import("./pages/inventory/WarehousesPage"), "WarehousesPage");
const ReceiptsPage = lazyRouteComponent(() => import("./pages/purchase/ReceiptsPage"), "ReceiptsPage");
const DispatchesPage = lazyRouteComponent(() => import("./pages/sales/DispatchesPage"), "DispatchesPage");
const OrdersReceivedPage = lazyRouteComponent(() => import("./pages/sales/OrdersReceivedPage"), "OrdersReceivedPage");
const MarketplaceProfilePage = lazyRouteComponent(() => import("./pages/settings/MarketplaceProfilePage"), "MarketplaceProfilePage");
const NamesSourcesPage = lazyRouteComponent(() => import("./pages/settings/NamesSourcesPage"), "NamesSourcesPage");
const DiscoverPage = lazyRouteComponent(() => import("./pages/DiscoverPage"), "DiscoverPage");
const FindWorkPage = lazyRouteComponent(() => import("./pages/sales/FindWorkPage"), "FindWorkPage");
const QuoteReportPage = lazyRouteComponent(() => import("./pages/MarketplaceReports"), "QuoteReportPage");
const RfqReportPage = lazyRouteComponent(() => import("./pages/MarketplaceReports"), "RfqReportPage");

function NotFound() {
  return (
    <div className="py-16 text-center">
      <p className="text-lg font-bold">That page doesn't exist</p>
      <Link to="/" className="btn-link mt-2">Go to Home</Link>
    </div>
  );
}

const rootRoute = createRootRoute({ component: AppShell, notFoundComponent: NotFound });
const homeRoute = createRoute({ getParentRoute: () => rootRoute, path: "/", component: HomePage });
const partnersRoute = createRoute({ getParentRoute: () => rootRoute, path: "partners", component: PartnersPage });
const inventoryRoute = createRoute({ getParentRoute: () => rootRoute, path: "inventory", component: InventoryLayout });
const inventoryIndexRoute = createRoute({
  getParentRoute: () => inventoryRoute,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/inventory/items" });
  },
});
const itemsRoute = createRoute({ getParentRoute: () => inventoryRoute, path: "items", component: ItemsPage });
const warehousesRoute = createRoute({ getParentRoute: () => inventoryRoute, path: "warehouses", component: WarehousesPage });
const stockRoute = createRoute({ getParentRoute: () => inventoryRoute, path: "stock", component: StockPage });
const batchesRoute = createRoute({ getParentRoute: () => inventoryRoute, path: "batches", component: BatchesPage });
const purchaseRoute = createRoute({ getParentRoute: () => rootRoute, path: "purchase", component: PurchaseLayout });
const purchaseIndexRoute = createRoute({
  getParentRoute: () => purchaseRoute,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/purchase/orders" });
  },
});
const ordersRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "orders", component: OrdersPage });
const newOrderRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "orders/new", component: OrderEditor });
const orderRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "orders/$orderId", component: OrderDetailPage });
const editOrderRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "orders/$orderId/edit", component: OrderEditor });
const receiptsRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "receipts", component: ReceiptsPage });
const rfqsRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "rfqs", component: RfqsPage });
const newRfqRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "rfqs/new", component: RfqEditor });
const rfqRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "rfqs/$rfqId", component: RfqDetailPage });
const editRfqRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "rfqs/$rfqId/edit", component: RfqEditor });
const quotationsReceivedRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "quotations-received", component: QuotationsReceivedPage });
const quotationReceivedRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "quotations-received/$quotationId", component: QuotationReceivedPage });
const billsRoute = createRoute({
  getParentRoute: () => purchaseRoute,
  path: "bills",
  component: BillsPage,
  // ?bill=12 opens that bill.
  validateSearch: (search: Record<string, unknown>): { bill?: number } => (search.bill ? { bill: Number(search.bill) } : {}),
});
const newBillRoute = createRoute({
  getParentRoute: () => purchaseRoute,
  path: "bills/new",
  component: BillEditor,
  // ?order=12 pre-fills the bill from that purchase order.
  validateSearch: (search: Record<string, unknown>): { order?: number } => (search.order ? { order: Number(search.order) } : {}),
});
const editBillRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "bills/$billId/edit", component: BillEditor });
const salesRoute = createRoute({ getParentRoute: () => rootRoute, path: "sales", component: SalesLayout });
const salesIndexRoute = createRoute({
  getParentRoute: () => salesRoute,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/sales/orders" });
  },
});
// ?note=12 opens that note.
const noteSearch = (search: Record<string, unknown>): { note?: number } => (search.note ? { note: Number(search.note) } : {});
const salesNotesRoute = createRoute({ getParentRoute: () => salesRoute, path: "notes", component: SalesNotesPage, validateSearch: noteSearch });
const supplierNotesRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "notes", component: SupplierNotesPage, validateSearch: noteSearch });
const ordersReceivedRoute = createRoute({ getParentRoute: () => salesRoute, path: "orders-received", component: OrdersReceivedPage });
const salesOrdersRoute = createRoute({ getParentRoute: () => salesRoute, path: "orders", component: SalesOrdersPage });
const newSalesOrderRoute = createRoute({ getParentRoute: () => salesRoute, path: "orders/new", component: SalesOrderEditor });
const salesOrderRoute = createRoute({ getParentRoute: () => salesRoute, path: "orders/$orderId", component: SalesOrderDetailPage });
const editSalesOrderRoute = createRoute({ getParentRoute: () => salesRoute, path: "orders/$orderId/edit", component: SalesOrderEditor });
const dispatchesRoute = createRoute({ getParentRoute: () => salesRoute, path: "dispatches", component: DispatchesPage });
const quotationsRoute = createRoute({ getParentRoute: () => salesRoute, path: "quotations", component: QuotationsPage });
const newQuotationRoute = createRoute({ getParentRoute: () => salesRoute, path: "quotations/new", component: QuotationEditor });
const quotationRoute = createRoute({ getParentRoute: () => salesRoute, path: "quotations/$quotationId", component: QuotationDetailPage });
const editQuotationRoute = createRoute({ getParentRoute: () => salesRoute, path: "quotations/$quotationId/edit", component: QuotationEditor });
const rfqsReceivedRoute = createRoute({ getParentRoute: () => salesRoute, path: "rfqs-received", component: RfqsReceivedPage });
const invoicesRoute = createRoute({
  getParentRoute: () => salesRoute,
  path: "invoices",
  component: InvoicesPage,
  // ?invoice=12 opens that invoice.
  validateSearch: (search: Record<string, unknown>): { invoice?: number } => (search.invoice ? { invoice: Number(search.invoice) } : {}),
});
const accountsRoute = createRoute({ getParentRoute: () => rootRoute, path: "accounts", component: AccountsLayout });
const accountsIndexRoute = createRoute({
  getParentRoute: () => accountsRoute,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/accounts/payments" });
  },
});
const receivablesRoute = createRoute({ getParentRoute: () => accountsRoute, path: "receivables", component: ReceivablesPage });
const payablesRoute = createRoute({ getParentRoute: () => accountsRoute, path: "payables", component: PayablesPage });
const paymentsRoute = createRoute({ getParentRoute: () => accountsRoute, path: "payments", component: PaymentsPage });
const tdsRoute = createRoute({ getParentRoute: () => accountsRoute, path: "tds", component: TdsPage });
const msmeRoute = createRoute({ getParentRoute: () => accountsRoute, path: "msme", component: MsmePage });
const gstPortalRoute = createRoute({ getParentRoute: () => accountsRoute, path: "gst-portal", component: GstPortalPage });
const gstReturnsRoute = createRoute({ getParentRoute: () => accountsRoute, path: "gst-returns", component: GstReturnsPage });
const productionRoute = createRoute({ getParentRoute: () => rootRoute, path: "production", component: ProductionLayout });
const productionIndexRoute = createRoute({ getParentRoute: () => productionRoute, path: "/", component: ProductionIndex });
const productionEntriesRoute = createRoute({ getParentRoute: () => productionRoute, path: "entries", component: ProductionPage });
const bomsRoute = createRoute({ getParentRoute: () => productionRoute, path: "boms", component: BomsPage });
const workOrdersRoute = createRoute({ getParentRoute: () => productionRoute, path: "work-orders", component: WorkOrdersPage });
const jobWorkRoute = createRoute({ getParentRoute: () => productionRoute, path: "job-work", component: JobWorkPage });
const costingRoute = createRoute({ getParentRoute: () => productionRoute, path: "costing", component: CostingPage });
const maintenanceRoute = createRoute({ getParentRoute: () => productionRoute, path: "maintenance", component: MaintenancePage });
const mrpRoute = createRoute({ getParentRoute: () => productionRoute, path: "mrp", component: MrpPage });
const jobsRoute = createRoute({ getParentRoute: () => productionRoute, path: "jobs", component: JobsPage });
const jobReportRoute = createRoute({ getParentRoute: () => productionRoute, path: "job-report", component: JobReportPage });
const qcRoute = createRoute({ getParentRoute: () => rootRoute, path: "qc", component: QcPage });
const profileRoute = createRoute({ getParentRoute: () => rootRoute, path: "profile", component: ProfilePage });
const settingsRoute = createRoute({ getParentRoute: () => rootRoute, path: "settings", component: SettingsLayout });
const settingsIndexRoute = createRoute({
  getParentRoute: () => settingsRoute,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/settings/company" });
  },
});
const companyRoute = createRoute({ getParentRoute: () => settingsRoute, path: "company", component: CompanyPage });
const namesRoute = createRoute({ getParentRoute: () => settingsRoute, path: "names", component: NamesSourcesPage });
const peopleRoute = createRoute({ getParentRoute: () => settingsRoute, path: "people", component: PeoplePage });
const rolesRoute = createRoute({ getParentRoute: () => settingsRoute, path: "roles", component: RolesPage });
const teamsRoute = createRoute({ getParentRoute: () => settingsRoute, path: "teams", component: TeamsPage });
const billingRoute = createRoute({ getParentRoute: () => settingsRoute, path: "billing", component: BillingPage });
const auditRoute = createRoute({ getParentRoute: () => settingsRoute, path: "audit", component: AuditPage });
const approvalRulesRoute = createRoute({ getParentRoute: () => settingsRoute, path: "approvals", component: ApprovalRulesPage });
const approvalsRoute = createRoute({ getParentRoute: () => rootRoute, path: "approvals", component: ApprovalsInboxPage });
const marketplaceProfileRoute = createRoute({ getParentRoute: () => settingsRoute, path: "marketplace", component: MarketplaceProfilePage });
const discoverRoute = createRoute({ getParentRoute: () => rootRoute, path: "partners/discover", component: DiscoverPage,
  validateSearch: (search: Record<string, unknown>): { rfq?: number } => (search.rfq ? { rfq: Number(search.rfq) } : {}) });
const rfqReportRoute = createRoute({ getParentRoute: () => purchaseRoute, path: "rfq-report", component: RfqReportPage });
const quoteReportRoute = createRoute({ getParentRoute: () => salesRoute, path: "quote-report", component: QuoteReportPage });
const findWorkRoute = createRoute({ getParentRoute: () => salesRoute, path: "find-work", component: FindWorkPage });
const partsRoute = createRoute({ getParentRoute: () => rootRoute, path: "parts", component: PartMasterPage });
const allocationsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "purchase-allocation",
  component: AllocationsPage,
  // ?line=12 opens a new allocation for that bill line; ?sales_order=3 filters by a sales order.
  validateSearch: (search: Record<string, unknown>): { line?: number; sales_order?: number } => ({
    ...(search.line ? { line: Number(search.line) } : {}),
    ...(search.sales_order ? { sales_order: Number(search.sales_order) } : {}),
  }),
});
const messagesRoute = createRoute({ getParentRoute: () => rootRoute, path: "messages", component: MessagesPage });
const messageThreadRoute = createRoute({ getParentRoute: () => rootRoute, path: "messages/$threadId", component: MessagesPage });

const routeTree = rootRoute.addChildren([
  homeRoute,
  partnersRoute,
  discoverRoute,
  qcRoute,
  productionRoute.addChildren([productionIndexRoute, workOrdersRoute, productionEntriesRoute, bomsRoute, jobWorkRoute, costingRoute, maintenanceRoute, mrpRoute, jobsRoute, jobReportRoute]),
  accountsRoute.addChildren([accountsIndexRoute, receivablesRoute, payablesRoute, paymentsRoute, tdsRoute, gstReturnsRoute, msmeRoute, gstPortalRoute]),
  purchaseRoute.addChildren([purchaseIndexRoute, rfqReportRoute, ordersRoute, newOrderRoute, orderRoute, editOrderRoute, receiptsRoute, billsRoute, newBillRoute, editBillRoute, supplierNotesRoute, rfqsRoute, newRfqRoute, rfqRoute, editRfqRoute, quotationsReceivedRoute, quotationReceivedRoute]),
  salesRoute.addChildren([salesIndexRoute, findWorkRoute, quoteReportRoute, ordersReceivedRoute, salesOrdersRoute, newSalesOrderRoute, salesOrderRoute, editSalesOrderRoute, dispatchesRoute, invoicesRoute, salesNotesRoute, quotationsRoute, newQuotationRoute, quotationRoute, editQuotationRoute, rfqsReceivedRoute]),
  inventoryRoute.addChildren([inventoryIndexRoute, itemsRoute, warehousesRoute, stockRoute, batchesRoute]),
  allocationsRoute,
  partsRoute,
  profileRoute,
  settingsRoute.addChildren([settingsIndexRoute, companyRoute, marketplaceProfileRoute, namesRoute, peopleRoute, rolesRoute, teamsRoute, billingRoute, auditRoute, approvalRulesRoute]),
  approvalsRoute,
  messagesRoute,
  messageThreadRoute,
]);

// Every app path is under /app (Django serves the page there, organizations.views.app_shell).
export const router = createRouter({ routeTree, basepath: "/app" });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
