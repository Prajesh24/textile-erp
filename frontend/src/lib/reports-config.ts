export interface ReportFilter {
  name: string;
  label: string;
  type: "date" | "select" | "item";
  endpoint?: string; // options source for select filters
  options?: { value: string; label: string }[];
  defaultValue?: string;
}

export interface ReportConf {
  slug: string;
  title: string;
  group: "Inventory" | "Production" | "Sales" | "Accounting" | "VAT";
  description: string;
  filters: ReportFilter[];
  /** Report cannot run until these params are set (e.g. an item for the ledger). */
  required?: string[];
}

const warehouse: ReportFilter = {
  name: "warehouse",
  label: "Warehouse",
  type: "select",
  endpoint: "masters/warehouses",
};

const dateRange: ReportFilter[] = [
  { name: "date_from", label: "From", type: "date" },
  { name: "date_to", label: "To", type: "date" },
];
const loom: ReportFilter = {
  name: "loom",
  label: "Loom",
  type: "select",
  endpoint: "masters/looms",
};
const quality: ReportFilter = {
  name: "quality",
  label: "Quality",
  type: "select",
  endpoint: "masters/qualities",
};
const PERIOD_NOTE = " Default period: this month to date.";

const PRODUCTION_REPORTS: ReportConf[] = [
  {
    slug: "production-daily",
    title: "Daily production per loom",
    group: "Production",
    description: "Every confirmed shift: loom, operator, fabric, rolls and meters." + PERIOD_NOTE,
    filters: [
      ...dateRange,
      loom,
      {
        name: "shift",
        label: "Shift",
        type: "select",
        options: [
          { value: "day", label: "Day" },
          { value: "night", label: "Night" },
        ],
      },
    ],
  },
  {
    slug: "production-monthly",
    title: "Monthly production per loom",
    group: "Production",
    description: "Meters, shifts and average efficiency per loom per month." + PERIOD_NOTE,
    filters: [...dateRange, loom, quality],
  },
  {
    slug: "loom-efficiency",
    title: "Loom efficiency and downtime",
    group: "Production",
    description:
      "Output, efficiency and downtime (production plus maintenance) for every loom." + PERIOD_NOTE,
    filters: [...dateRange, loom],
  },
  {
    slug: "yarn-consumption",
    title: "Yarn consumption vs output",
    group: "Production",
    description: "Kilograms of yarn per meter of fabric, by quality." + PERIOD_NOTE,
    filters: [...dateRange, loom, quality],
  },
  {
    slug: "quality-grades",
    title: "Quality grade summary",
    group: "Production",
    description: "Meters and share of A, B and Reject fabric by quality." + PERIOD_NOTE,
    filters: [...dateRange, loom, quality],
  },
];

const customer: ReportFilter = {
  name: "customer",
  label: "Customer",
  type: "select",
  endpoint: "masters/customers",
};
const asOf: ReportFilter = { name: "as_of", label: "As of", type: "date" };

const FINANCE_REPORTS: ReportConf[] = [
  {
    slug: "sales-register",
    title: "Sales register",
    group: "Sales",
    description: "Every invoice line: customer, quality, color, meters, rate, VAT." + PERIOD_NOTE,
    filters: [
      ...dateRange,
      customer,
      quality,
      { name: "color", label: "Color", type: "select", endpoint: "masters/colors" },
    ],
  },
  {
    slug: "sales-by-customer",
    title: "Customer-wise sales",
    group: "Sales",
    description: "Sales, returns and net sales per customer." + PERIOD_NOTE,
    filters: dateRange,
  },
  {
    slug: "sales-by-product",
    title: "Product-wise sales",
    group: "Sales",
    description: "Meters, value, average rate and margin per fabric." + PERIOD_NOTE,
    filters: dateRange,
  },
  {
    slug: "receivables-ageing",
    title: "Receivables ageing",
    group: "Sales",
    description: "Outstanding invoices by age: 0-30, 31-60, 61-90, 90+ days.",
    filters: [asOf],
  },
  {
    slug: "customer-statement",
    title: "Customer statement",
    group: "Sales",
    description: "Ledger of one customer: invoices, receipts, credit notes and running balance.",
    required: ["customer"],
    filters: [
      customer,
      { name: "date_from", label: "From", type: "date" },
      { name: "date_to", label: "To", type: "date" },
    ],
  },
  {
    slug: "trial-balance",
    title: "Trial balance",
    group: "Accounting",
    description:
      "Opening, period and closing balances of every account. Default: this fiscal year.",
    filters: dateRange,
  },
  {
    slug: "general-ledger",
    title: "General ledger",
    group: "Accounting",
    description: "All entries of one account (or a group) with a running balance.",
    required: ["account"],
    filters: [
      { name: "account", label: "Account", type: "select", endpoint: "accounting/accounts" },
      ...dateRange,
    ],
  },
  {
    slug: "day-book",
    title: "Day book",
    group: "Accounting",
    description: "Every entry posted in a period (default: today).",
    filters: dateRange,
  },
  {
    slug: "cash-book",
    title: "Cash book",
    group: "Accounting",
    description: "Cash in hand with a running balance.",
    filters: dateRange,
  },
  {
    slug: "bank-book",
    title: "Bank book",
    group: "Accounting",
    description: "A bank account with a running balance.",
    filters: [
      { name: "account", label: "Bank account", type: "select", endpoint: "accounting/accounts" },
      ...dateRange,
    ],
  },
  {
    slug: "profit-loss",
    title: "Profit and loss",
    group: "Accounting",
    description: "Income, cost of goods sold, expenses and net profit.",
    filters: dateRange,
  },
  {
    slug: "balance-sheet",
    title: "Balance sheet",
    group: "Accounting",
    description: "Assets, liabilities and equity as of a date.",
    filters: [asOf],
  },
  {
    slug: "payables-ageing",
    title: "Payables ageing",
    group: "Accounting",
    description: "What we owe suppliers, by age.",
    filters: [asOf],
  },
  {
    slug: "vat-sales-register",
    title: "VAT sales register",
    group: "VAT",
    description: "IRD-style sales register with BS dates; credit notes shown negative.",
    filters: dateRange,
  },
  {
    slug: "vat-purchase-register",
    title: "VAT purchase register",
    group: "VAT",
    description: "IRD-style purchase register: supplier bills and expense vouchers with VAT.",
    filters: dateRange,
  },
  {
    slug: "vat-summary",
    title: "VAT summary",
    group: "VAT",
    description: "Output VAT less input VAT: payable or refundable.",
    filters: dateRange,
  },
];

export const REPORTS: ReportConf[] = [
  {
    slug: "stock-by-loom",
    title: "Fabric stock by loom",
    group: "Inventory",
    description: "Rolls, meters and weight in stock for each loom and fabric type.",
    filters: [loom, quality, warehouse],
  },
  {
    slug: "yarn-stock",
    title: "Yarn stock",
    group: "Inventory",
    description: "Yarn on hand by kind, count and color.",
    filters: [
      warehouse,
      { name: "color", label: "Color", type: "select", endpoint: "masters/colors" },
    ],
  },
  {
    slug: "stock-summary",
    title: "Fabric stock summary",
    group: "Inventory",
    description: "Meters, rolls, weight and value by quality and color.",
    filters: [
      warehouse,
      { name: "quality", label: "Quality", type: "select", endpoint: "masters/qualities" },
      { name: "color", label: "Color", type: "select", endpoint: "masters/colors" },
    ],
  },
  {
    slug: "roll-list",
    title: "Roll-wise stock list",
    group: "Inventory",
    description: "Every roll with loom, grade and age in days.",
    filters: [
      {
        name: "status",
        label: "Status",
        type: "select",
        defaultValue: "in_stock",
        options: [
          { value: "in_stock", label: "In stock" },
          { value: "all", label: "All statuses" },
          { value: "sold", label: "Sold" },
          { value: "damaged", label: "Damaged" },
        ],
      },
      warehouse,
      { name: "quality", label: "Quality", type: "select", endpoint: "masters/qualities" },
      { name: "color", label: "Color", type: "select", endpoint: "masters/colors" },
      { name: "loom", label: "Loom", type: "select", endpoint: "masters/looms" },
      {
        name: "grade",
        label: "Grade",
        type: "select",
        options: [
          { value: "A", label: "A" },
          { value: "B", label: "B" },
          { value: "REJECT", label: "Reject" },
        ],
      },
    ],
  },
  {
    slug: "raw-material-stock",
    title: "Raw material stock",
    group: "Inventory",
    description: "Quantity, average cost and value of yarn, dyes and chemicals.",
    filters: [
      warehouse,
      {
        name: "type",
        label: "Type",
        type: "select",
        options: [
          { value: "yarn", label: "Yarn" },
          { value: "dye", label: "Dye" },
          { value: "chemical", label: "Chemical" },
          { value: "consumable", label: "Consumable" },
        ],
      },
    ],
  },
  {
    slug: "stock-ledger",
    title: "Stock ledger / item movement",
    group: "Inventory",
    description: "Movement history of one item with a running balance.",
    required: ["item_id"],
    filters: [
      { name: "item", label: "Item", type: "item" },
      warehouse,
      { name: "date_from", label: "From", type: "date" },
      { name: "date_to", label: "To", type: "date" },
    ],
  },
  {
    slug: "low-stock",
    title: "Low stock / reorder",
    group: "Inventory",
    description: "Fabric and raw materials at or below their reorder level.",
    filters: [],
  },
  {
    slug: "stock-ageing",
    title: "Slow-moving / ageing stock",
    group: "Inventory",
    description: "Fabric meters by age bucket; the 90+ column is slow-moving stock.",
    filters: [warehouse],
  },
];

REPORTS.push(...PRODUCTION_REPORTS, ...FINANCE_REPORTS);

export const findReport = (slug: string) => REPORTS.find((r) => r.slug === slug);
