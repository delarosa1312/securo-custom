#!/usr/bin/env python3
"""Load the staging acceptance data set (docs/fork/STAGING.md) through the app's own REST API.

Synthetic only. Everything goes into two new workspaces of the account you sign in with, so the rest of the
instance (other workspaces, users, settings) is left as it is:

- "Synthetic Staging": dates on fixed days of the months around today, so its expected figures do not depend
  on the day of the month the checks run (STAGING.md lists them);
- "Synthetic Staging Live": the checks whose dates must follow today (a returned purchase, background jobs,
  a second currency).

Phases, for the upgrade check: `base` uses only what stock Securo has (run it on the stock version), `fork`
adds what only the custom images have (run it after the upgrade); `all` (the default) does both.
`--archive` archives the two workspaces (the app has no workspace delete), for a reseed in a new month.

The password is asked for (or read from SECURO_PASSWORD); it is never an argument. Stdlib only.
Usage: staging_seed.py --base-url https://staging.example --email staging@example.com [--phase base|fork|all]
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, timedelta

STAGING = "Synthetic Staging"
LIVE = "Synthetic Staging Live"
# The attachment the redeploy check downloads again; STAGING.md lists its SHA-256.
RECEIPT_NAME = "staging-receipt.xml"
RECEIPT = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b"<receipt><shop>Synthetic Repair Shop</shop><item>Appliance repair</item>"
    b"<total currency=\"USD\">1800.00</total></receipt>\n"
)


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.token: str | None = None
        self.workspace: str | None = None

    def call(self, method: str, path: str, body: object = None, form: dict | None = None,
             upload: tuple[str, bytes] | None = None) -> object:
        headers = {"Accept": "application/json"}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif upload is not None:
            boundary = uuid.uuid4().hex
            name, content = upload
            data = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                    f"Content-Type: application/octet-stream\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.workspace:
            headers["X-Workspace-Id"] = self.workspace
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as err:
            sys.exit(f"{method} {path} -> {err.code}: {err.read().decode()[:500]}")
        return json.loads(raw) if raw else None


def month_day(today: date, months_ahead: int, day: int) -> date:
    y, m = today.year, today.month + months_ahead
    while m <= 0:
        y, m = y - 1, m + 12
    while m > 12:
        y, m = y + 1, m - 12
    return date(y, m, day)


def add_months(when: date, months: int) -> date:
    """Same day a number of months later, kept inside the month (31 Jan + 1 = 28/29 Feb)."""
    first = month_day(when, months, 1)
    nxt = month_day(when, months + 1, 1)
    return first.replace(day=min(when.day, (nxt - timedelta(days=1)).day))


class Seed:
    def __init__(self, api: Api, today: date):
        self.api = api
        self.today = today
        self.counts: dict[str, int] = {}
        self.categories: dict[str, str] = {}

    def count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    def enter(self, workspace_id: str) -> None:
        self.api.workspace = workspace_id
        self.categories = {c["name"]: c["id"] for c in self.api.call("GET", "/api/categories")}  # type: ignore[union-attr]

    def category(self, name: str, **extra) -> str:
        if name not in self.categories:
            self.categories[name] = self.api.call("POST", "/api/categories", {"name": name, **extra})["id"]  # type: ignore[index]
        return self.categories[name]

    def account(self, name: str, kind: str, balance: str, currency: str = "USD", **extra) -> str:
        body = {"name": name, "type": kind, "balance": balance, "currency": currency, **extra}
        self.count("accounts")
        return self.api.call("POST", "/api/accounts", body)["id"]  # type: ignore[index]

    def tx(self, acct: str, desc: str, amount: str, when: date, kind: str, cat: str | None,
           status: str = "posted", currency: str = "USD") -> str:
        self.count(f"transactions ({status})")
        return self.api.call("POST", "/api/transactions", {  # type: ignore[index]
            "account_id": acct, "description": desc, "amount": amount, "date": when.isoformat(),
            "type": kind, "category_id": cat, "currency": currency, "status": status,
        })["id"]

    def recurring(self, desc: str, amount: str, kind: str, acct: str, start: date, frequency: str = "monthly",
                  currency: str = "USD", **extra) -> None:
        body = {"description": desc, "amount": amount, "currency": currency, "type": kind, "frequency": frequency,
                "day_of_month": start.day, "start_date": start.isoformat(), "account_id": acct,
                "auto_generate": False, **extra}
        self.api.call("POST", "/api/recurring-transactions", body)
        self.count("recurring schedules")

    # Base phase: stock Securo has every route used here.
    def staging_base(self) -> None:
        t = self.today
        checking = self.account("Staging Checking", "checking", "3000.00")
        self.account("Staging Savings", "savings", "10000.00")
        self.account("Staging Reserve", "savings", "2000.00")
        card = self.account("Staging Card", "credit_card", "0.00",
                            credit_limit="4000.00", statement_close_day=5, payment_due_day=15)
        salary, rent, groceries = self.category("Salary", is_income=True), self.category("Rent"), self.category("Groceries")
        dining, insurance, home = self.category("Restaurants"), self.category("Insurance"), self.category("Home")
        utilities = self.category("Utilities")

        # Three complete months of posted history; nothing in the current month.
        for back in (-3, -2, -1):
            self.tx(checking, "Staging Employer payroll", "4000.00", month_day(t, back, 5), "credit", salary)
            self.tx(checking, "Staging Landlord rent", "1200.00", month_day(t, back, 10), "debit", rent)
            self.tx(checking, "Staging Market", "300.00", month_day(t, back, 15), "debit", groceries)
            self.tx(card, "Staging Bistro", "100.00", month_day(t, back, 20), "debit", dining)
        # The outlier month the estimate methods differ on; it carries the attachment.
        repair = self.tx(checking, "Staging Appliance repair", "1800.00", month_day(t, -2, 22), "debit", home)
        self.api.call("POST", f"/api/transactions/{repair}/attachments", upload=(RECEIPT_NAME, RECEIPT))
        self.count("attachments")

        # Scheduled ahead.
        self.tx(checking, "Staging Insurance", "250.00", month_day(t, 1, 8), "debit", insurance, "pending")
        self.tx(checking, "Staging Market order", "60.00", month_day(t, 1, 9), "debit", groceries, "pending")
        self.recurring("Staging Payroll", "4000.00", "credit", checking, month_day(t, 1, 5), category_id=salary)
        self.recurring("Staging Rent", "1200.00", "debit", checking, month_day(t, 1, 10), category_id=rent)
        self.recurring("Staging Veg box", "20.00", "debit", checking, month_day(t, 1, 7), frequency="weekly",
                       end_date=month_day(t, 1, 28).isoformat(), category_id=groceries)
        # Two occurrences behind today, never recorded: the overdue list.
        self.recurring("Staging Utility", "80.00", "debit", checking, month_day(t, -2, 3),
                       end_date=month_day(t, -1, 3).isoformat(), category_id=utilities)
        self.api.call("POST", "/api/transactions/installments", {
            "base": {"account_id": card, "description": "Staging Laptop", "amount": "100.00",
                     "date": month_day(t, 1, 12).isoformat(), "type": "debit", "currency": "USD"},
            "installments": 6, "frequency": "monthly", "first_installment_status": "pending",
        })
        self.count("installment series (6 parcels)")
        for cat, amount, ahead in ((groceries, "400.00", 1), (dining, "150.00", 2)):
            self.api.call("POST", "/api/budgets", {"category_id": cat, "amount": amount,
                                                   "month": month_day(t, ahead, 1).isoformat(), "is_recurring": False})
            self.count("budgets")

    def live_base(self) -> None:
        t = self.today
        checking = self.account("Live Checking", "checking", "1000.00")
        self.account("Live Savings", "savings", "0.00")
        card = self.account("Live Card", "credit_card", "0.00",
                            credit_limit="2000.00", statement_close_day=5, payment_due_day=15)
        euro = self.account("Live Euro", "checking", "100.00", currency="EUR")
        subscriptions = self.category("Subscriptions")

        # A purchase in four parcels from 45 days ago: two paid, two still to come.
        parcels = self.api.call("POST", "/api/transactions/installments", {
            "base": {"account_id": card, "description": "Staging Live Appliance", "amount": "75.00",
                     "date": (t - timedelta(days=45)).isoformat(), "type": "debit", "currency": "USD"},
            "installments": 4, "frequency": "monthly", "first_installment_status": "posted",
        })
        for row, (amount, status) in zip(parcels, (("75.04", "posted"), ("75.03", "posted"),  # type: ignore[arg-type]
                                                   ("74.90", "pending"), ("74.90", "pending"))):
            self.api.call("PATCH", f"/api/transactions/{row['id']}", {"amount": amount, "status": status, "apply_to": "this"})
        self.count("installment series (4 parcels)")

        # A second currency: a hotel in five days, a rent from next month.
        self.tx(euro, "Staging Euro hotel", "10.00", t + timedelta(days=5), "debit", None, "pending", currency="EUR")
        self.recurring("Staging Euro rent", "20.00", "debit", euro, month_day(t, 1, 7), currency="EUR")

        # Due today and generated by the background job (auto_generate), once.
        self.recurring("Staging Job charge", "25.00", "debit", checking, t, auto_generate=True,
                       category_id=subscriptions)

    # Fork phase: routes and fields only the custom images have.
    def staging_fork(self) -> None:
        accounts = {a["name"]: a["id"] for a in self.api.call("GET", "/api/accounts")}  # type: ignore[union-attr]
        self.recurring("Staging Savings plan", "500.00", "debit", accounts["Staging Checking"],
                       month_day(self.today, 1, 15), destination_account_id=accounts["Staging Savings"])

    def live_fork(self) -> None:
        accounts = {a["name"]: a["id"] for a in self.api.call("GET", "/api/accounts")}  # type: ignore[union-attr]
        self.recurring("Staging Job transfer", "40.00", "debit", accounts["Live Checking"], self.today,
                       auto_generate=True, destination_account_id=accounts["Live Savings"])


def workspaces(api: Api) -> dict[str, dict]:
    api.workspace = None
    listed = api.call("GET", "/api/workspaces")
    return {w["name"]: w for w in listed if not w.get("is_archived")}  # type: ignore[union-attr]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True, help="the address staging opens at")
    parser.add_argument("--email", required=True, help="a staging account (an owner, not a real person's)")
    parser.add_argument("--phase", choices=("base", "fork", "all"), default="all")
    parser.add_argument("--archive", action="store_true", help="archive the two synthetic workspaces")
    args = parser.parse_args()

    api = Api(args.base_url)
    password = os.environ.get("SECURO_PASSWORD") or getpass.getpass(f"Password for {args.email}: ")
    login = api.call("POST", "/api/auth/login", form={"username": args.email, "password": password})
    if not isinstance(login, dict) or "access_token" not in login:
        sys.exit("sign-in failed (an account with two-factor sign-in cannot be used by this script)")
    api.token = login["access_token"]
    today = date.today()
    found = workspaces(api)

    if args.archive:
        for name in (STAGING, LIVE):
            if name in found:
                api.call("POST", f"/api/workspaces/{found[name]['id']}/archive")
                print(f"archived {name}")
        return 0

    seed = Seed(api, today)
    if args.phase in ("base", "all"):
        clash = [n for n in (STAGING, LIVE) if n in found]
        if clash:
            sys.exit(f"already seeded ({', '.join(clash)}); for a new month run --archive first")
        for name in (STAGING, LIVE):
            found[name] = api.call("POST", "/api/workspaces", {  # type: ignore[assignment]
                "name": name, "kind": "personal", "default_currency": "USD", "self_membership": True})
        seed.enter(found[STAGING]["id"])
        seed.staging_base()
        seed.enter(found[LIVE]["id"])
        seed.live_base()
    if args.phase in ("fork", "all"):
        missing = [n for n in (STAGING, LIVE) if n not in found]
        if missing:
            sys.exit(f"run --phase base first (missing {', '.join(missing)})")
        seed.enter(found[STAGING]["id"])
        if any(r["description"] == "Staging Savings plan" for r in api.call("GET", "/api/recurring-transactions")):  # type: ignore[union-attr]
            sys.exit("the fork phase already ran")
        seed.staging_fork()
        seed.enter(found[LIVE]["id"])
        seed.live_fork()

    print(f"seeded {STAGING} and {LIVE} on {args.base_url} ({args.phase}, {today.isoformat()})")
    for key, value in seed.counts.items():
        print(f"  {key}: {value}")
    if args.phase in ("base", "all"):
        print(f"  {RECEIPT_NAME} sha256: {hashlib.sha256(RECEIPT).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
