# Demo logins

These are the users that `seed_erp_demo` creates for development and demos. They were
checked against the dev database on 12 Dec 2026: all 26 users exist and are active, and the
password below works for each.

**For development and staging only.** The password is published in the code
(`PASSWORD` in `organizations/management/commands/seed_erp_demo.py`), so the seed command
refuses to run with `DEBUG` off unless you pass `--force`. Never seed a production database.

| | |
|---|---|
| Login page | `/login/` (for example `http://localhost:8000/login/`), then the app at `/app` |
| Username | the email address |
| Password, every user | `Setu#Demo-2026` |
| Reset the data | `venv/bin/python manage.py seed_erp_demo --flush` (in WSL) |

## Where to start

Log in as **`arjun@demo.makesetu.test`** (Org Admin, Sri Lakshmi Precision). Sri Lakshmi
holds the order-to-payment example from `docs/TEAM_GUIDE.md`:

- the Tejas sales orders TEJ/PO/2627/0411 and 0418
- the free-text PO to Kaveri
- Kaveri's bill KC/2627/1442, with its allocations
- a part payment on the bill and a part receipt on SO-1's invoice

To see the same deals from the other side, log in as `nikhil@` (Kaveri, the supplier) or
`sanjay@` (Tejas, the customer).

## Organizations

| Organization | Plan | Subscription | Buys / sells | What to expect |
|---|---|---|---|---|
| Sri Lakshmi Precision | Pro | active | buys and sells | Everything works. The main demo company. |
| Kaveri Castings | Growth | trialing | sells | Works; shows the trial notice. |
| Tejas Electronics | Growth | past due | buys | Works within the grace period; shows the payment notice. |
| Malabar Automation | Starter | lapsed | buys and sells | Read-only: saves are refused until the plan is renewed. |
| Vega Sheet Metal | Free | | sells (marketplace) | Quotes on Sri Lakshmi's marketplace RFQ. |

## Users

All emails end in `@demo.makesetu.test`.

### Sri Lakshmi Precision

| Email | Name | Role |
|---|---|---|
| `arjun@` | Arjun Raman | Org Admin |
| `priya@` | Priya Subramanian | Purchase Manager |
| `karthik@` | Karthik Venkatesan | Purchase Executive |
| `divya@` | Divya Natarajan | Sales Manager |
| `lakshmi.accounts@` | Lakshmi Iyer | Accounts (also at Malabar) |
| `suresh@` | Suresh Babu | Store / Warehouse |
| `meena@` | Meena Krishnan | Production Planner |
| `vignesh@` | Vignesh Murali | QC |
| `ravi@` | Ravi Kumar | Store Keeper |
| `murugan@` | Murugan S | Machine Operator |
| `selvi@` | Selvi R | Machine Operator |
| `kumar@` | Kumar P | Security / Gate |
| `anand@` | Anand Raj | Field Sales |

### Kaveri Castings

| Email | Name | Role |
|---|---|---|
| `nikhil@` | Nikhil Deshpande | Org Admin |
| `sneha@` | Sneha Kulkarni | Sales Manager |
| `rahul@` | Rahul Patil | Production Planner |
| `pooja@` | Pooja Joshi | Accounts |
| `ganesh@` | Ganesh More | Machine Operator |

### Tejas Electronics

| Email | Name | Role |
|---|---|---|
| `sanjay@` | Sanjay Reddy | Org Admin |
| `kavya@` | Kavya Rao | Purchase Manager |
| `imran@` | Imran Khan | Purchase Executive |
| `anita@` | Anita Goud | Accounts |
| `ramesh@` | Ramesh Naidu | Store Keeper |

### Malabar Automation

| Email | Name | Role |
|---|---|---|
| `joseph@` | Joseph Mathew | Org Admin |
| `fathima@` | Fathima Basheer | Purchase Executive |
| `lakshmi.accounts@` | Lakshmi Iyer | Accounts (also at Sri Lakshmi) |

### Vega Sheet Metal

| Email | Name | Role |
|---|---|---|
| `vega.sales@` | Harish Gowda | Org Admin |

Vega's part of the demo is the marketplace (Find work), which the focused menu hides.

## Worth knowing

- **One person in two organizations:** `lakshmi.accounts@` belongs to Sri Lakshmi and
  Malabar, so she can switch between them after logging in.
- **Roles limit the menu.** Store, QC, production and gate roles mostly work in features
  the focused menu hides (see `docs/hidden-features.md`), so they see little in this
  release. To try the order-to-payment screens, use the Org Admin, Purchase, Sales or
  Accounts users.
- **Open invitation:** Deepa Sundar has been invited to Sri Lakshmi and has not accepted
  yet. She has no login.
- **Rudra** is a supplier that isn't on MakeSetu yet. Register a new company with GSTIN
  `24AAGCR1357Q1Z2` to claim it.
- `--flush` deletes and re-creates every demo user, so passwords and anything you change
  while testing are reset.
