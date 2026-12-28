# Assumptions

Defaults chosen where the brief left a business rule open. Tell me to change any of them.

## Business rules
1. **Whole rolls only.** A sale/delivery always consumes complete rolls; invoice meters = sum of selected roll lengths. Cutting a roll is not supported.
2. **Production -> rolls.** One production entry creates many rolls (lines of length, weight, grade); the entry's meters = sum of its roll lengths.
3. **Fabric cost** = weighted-average cost of the yarn consumed. Optional overhead per meter can be added in Phase 5.
4. **Shifts:** Day / Night (configurable later).
5. **Fabric width** stored in inches, with cm shown as a conversion.
6. **Negative stock is blocked** by default; **credit-limit breach warns but allows**. Both are in `AppSetting` (`allow_negative_stock`, `credit_limit_rule`).
7. **Yarn is tracked in kg only** (no cones/bags).
8. **IRD invoice printing:** sequential numbering, a print counter and a "COPY" watermark on reprints (Phase 4).
9. **Fiscal year** runs Shrawan 1 to end of Ashadh; label like `2083/84`. Created automatically on first use for a date. Numbers restart each fiscal year (`INV-2083/84-00001`). Numbering into a closed fiscal year is refused.
10. **Language:** English UI, with BS dates and Nepali digit grouping (1,00,000.00). No Nepali-language UI.

## Technical
11. **Auth:** Django JWT API; the Next.js server holds tokens in httpOnly cookies (BFF at `/proxy/*`, `/auth/*`). Access token 30 min, refresh 7 days.
12. **Refresh tokens do not rotate.** With cookie-based BFF auth, parallel requests can refresh at the same time, and rotation + blacklisting would randomly log users out. Logout still blacklists the refresh token. Revisit if you need stricter session security.
13. **Permissions are module-level** in Phase 0 (a role can or cannot access a module). Finer rules (e.g. Sales cannot cancel invoices, adjustments need Admin approval) are enforced inside each module as it is built.
14. **Staff cannot delete users**, only deactivate them (no DELETE endpoint). User create/edit UI arrives in Phase 6; the API exists now.
15. **Stock balance cache** (`StockBalance`, Phase 1) will be derived from movements by the same service that writes them; movements remain the source of truth.
16. **Deployment:** single Linux VPS, nginx on port 80; HTTPS is left to a front proxy and documented in the README.
17. **Time zone** is `Asia/Kathmandu`; dates are stored as AD and converted to BS for display.

## Verification limits (Phase 0)
- Docker was not available in the build environment, so `docker compose up` itself was **not** run. Dockerfiles, compose and nginx config were written but untested; the same stack (Django + PostgreSQL + Next.js standalone build) was verified running natively.

## Phase 1 (masters and inventory)
18. **Weighted-average cost is per item per warehouse.** Issues are valued at that warehouse's average cost; transfers carry the source cost to the destination. Issuing the whole balance clears value exactly (no rounding residue).
19. **Fabric stock is in meters, whole rolls only.** A roll is one `FabricRoll` row plus movements; "fabric rolls in stock" is rolls with status `in_stock`.
20. **Opening stock** is posted in batches (`OPN-...` reference) with no header record. Mistakes are corrected with an adjustment, not by editing.
21. **Adjustments need Admin approval** (they stay `pending` and change nothing until approved). A pending adjustment can be edited or cancelled by Store/Admin. An *approved* one can be cancelled only by Admin, through reversal entries.
22. **Fabric adjustments are write-offs of whole rolls** (status becomes `damaged`); increasing fabric stock goes through opening stock or production. Raw-material adjustments use a signed quantity; increases default to the current average cost when no rate is given.
23. **Cancelling by reversal** appends opposite movements flagged `is_reversal` and never edits history. It fails if the stock has since been used (negative-stock rule) or a roll has since moved.
24. **Write permissions on masters** (Admin always): customers Sales/Accountant; suppliers Accountant/Store; looms and employees Production; raw materials, warehouses, units Store; qualities and colors Store/Production; fabric variants Store/Sales. All roles with the masters module can read. Masters are deactivated, never deleted.
25. **Reports:** stock reports reflect *current* stock (as of today); only the stock ledger takes a date range. Cost/valuation columns are hidden from Sales and Production roles.
26. **Dates in the UI are AD (browser date pickers) for now**; BS display and BS input arrive in Phase 6. The top bar already shows today's BS date.
27. **Roll numbers** are generated as `ROLL-<fiscal year>-<sequence>` and are unique.

## Verification limits (Phase 1)
- **PDF export is untested end to end.** WeasyPrint needs native libraries (pango) that this machine lacks, so the PDF endpoint returns HTTP 501 here. The HTML it renders is unit-tested, and the Docker image installs the libraries, but a real PDF has not been produced yet. Excel export is fully tested.

## Phase 2 (production)
28. **One production entry = one loom, one shift** (Day/Night). Only one non-cancelled entry per loom, date and shift; cancelling frees the slot. Future dates are rejected.
29. **Entry meters are the sum of its roll lines** (never typed separately). Every entry needs at least one roll and at least one yarn line, so fabric is never costed at zero by omission.
30. **Fabric cost = value of the yarn issued** at weighted-average cost on the day of confirmation, spread over the rolls by length (the last roll takes the rounding remainder, so value is conserved to the paisa). Labour and overhead per meter can be added in Phase 5.
31. **Confirm is atomic:** yarn issue (MATERIAL_ISSUE) and roll receipts (PRODUCTION_IN) succeed or fail together. If yarn is short, nothing is posted and the entry stays a draft (negative stock stays blocked).
32. **Cancelling a confirmed entry** reverses the yarn issue and the roll receipts and marks the rolls `void`. It is refused if any roll has been sold, moved to another warehouse or written off; reverse that first.
33. **Cost visibility:** yarn cost and cost per meter are hidden from Production and Sales staff in the entry API, Excel export and reports (same rule as inventory valuation).
34. **Loom status is manual** (board dropdown or loom master); confirming production does not change it. The loom board shows today's *confirmed* meters only.
35. **Production reports count confirmed entries only** and default to the month to date; the quality-grade report excludes voided rolls.
36. **Seed data** tops up yarn stock with a `SEED-YARN` receipt before generating production, because purchases only arrive in Phase 3.

## Phases 3-6 (purchases, sales, accounting, dashboard and polish)
37. **Build order.** The accounting core (chart of accounts, immutable journal, posting service, period lock) was built before Purchases and Sales because both post into it. Phase 5 then added vouchers, statements and VAT reports.
38. **Goods received not invoiced (GRNI).** A goods receipt debits Inventory - Raw Material and credits GRNI; the purchase invoice then debits GRNI (plus expense lines and input VAT) and credits Accounts Payable. This keeps the inventory account equal to the stock ledger at all times (checked by tests and by the seed). It differs slightly from "invoice debits inventory" in the brief.
39. **Purchase invoices** are either taken from one posted goods receipt (stock lines, rates copied) or are standalone *expense* invoices (an expense account per line). Stock cannot be invoiced without a receipt. VAT defaults to the company rate (13%) and can be overridden per line.
40. **Receiving more than ordered is blocked** per PO line. An order is `partially_received` / `received` automatically.
41. **Who does what (purchases):** Store keeper and Accountant raise orders and receive goods; only the Accountant (and Admin) invoices and pays suppliers.
42. **Delivery vs invoice.** A delivery note (challan) *reserves* the chosen rolls; stock is issued and revenue booked when the invoice is posted. One active invoice per delivery. A direct invoice (no delivery) issues the rolls itself. Cancelling an invoice returns the rolls and re-opens its delivery.
43. **Pricing.** Rate per meter and discount % are set per fabric on the invoice (default rate = the variant's selling price); VAT is charged on the discounted amount, rounded to paisa per line.
44. **Credit limit.** A limit of 0 means "no limit set". Only credit sales are checked: warn (default, shown as a warning) or block (setting). Outstanding = opening balance + unpaid invoices - unallocated receipts.
45. **Cash sale = one step.** A cash invoice posts the sale and an automatic receipt (cash or bank). Cancelling the invoice cancels that receipt; manual receipts must be cancelled first.
46. **Returns (credit notes)** put whole rolls back into stock at their original cost, credit the customer pro-rata (the last roll of a fabric line takes the exact remainder, so credits never exceed the invoice) and reduce the customer's balance. Returned rolls become `in_stock` again (the `returned` status is not used).
47. **Sales staff cannot cancel** invoices, receipts or credit notes; Admin and Accountant can.
48. **Invoice printing:** the first print is marked ORIGINAL, later prints "COPY OF ORIGINAL (print n)" with a watermark. The counter increments each time the print/PDF is opened. Buyer name, address and PAN are copied onto the invoice when it is created.
49. **Ageing** is counted from the *invoice date* in buckets 0-30 / 31-60 / 61-90 / 90+, on current outstanding amounts; opening balances and unallocated advances are shown in their own columns.
50. **Opening balances of customers and suppliers** (master fields) reach the books through an explicit Admin/Accountant action ("Post opening balances"), once per party.
51. **No year-end closing entries.** The balance sheet shows profit for the period as part of equity; a fiscal year can be closed (blocks further postings) only after it has ended. A separate period lock blocks postings up to a date (Admin only).
52. **Vouchers.** Expense vouchers (cash/bank or on credit to a supplier, optional VAT), contra (cash <-> bank) and manual journals are all journal entries; mistakes are fixed by reversing. Documents created by the system (invoices, receipts...) must be cancelled from their own page.
53. **VAT reports** take output VAT from sales invoices and credit notes and input VAT from purchase invoices and expense vouchers, ignoring reversed documents; they show BS dates.
54. **Dashboard** sections are chosen by role on the server (Sales never receive profit, bank balances, payables or stock value). "This month" and the month chart follow the BS calendar (Shrawan first).
55. **BS dates** are shown in lists, details and reports with the AD date in a tooltip (and vice versa); each user switches BS/AD in the top bar (remembered in the browser), default from Settings. Date *inputs* remain AD pickers with the BS equivalent shown beneath. The BS tables cover 2000-2098.
56. **Company logo** is stored as a data URL (PNG/JPEG/WebP, up to 300 KB) so no file storage is needed; PAN numbers must be 9 digits.
57. **Performance review.** Indexes exist on dates, parties, statuses, accounts and references; list endpoints are covered by query-count tests (no per-row queries). Balances come from the derived stock cache, ledgers from an indexed (account, date) pair.

## Verification limits (Phases 3-6)
- **PDF generation** still has not been exercised with a real WeasyPrint (native libraries missing on the build machine). The invoice, challan and credit-note HTML is tested and can be printed from the browser (Print button); the PDF endpoints return 501 where the libraries are absent and a real PDF where they are present (Docker image).
- **`docker compose up`** has not been run (no Docker on the build machine).
