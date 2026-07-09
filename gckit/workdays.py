"""
gckit.workdays
================
UK working-day calculations: weekends, bank holidays (fetched live from
gov.uk), and rolling a due date forward to the next valid collection
date. No dependency on Sage or GoCardless -- pure date arithmetic plus
one HTTP call.
"""

from datetime import date, timedelta
from typing import Optional, Set


def fetch_bank_holidays(country: str = "england-and-wales", timeout: int = 10) -> Set[date]:
    """
    Fetch the current list of UK bank holidays from the government's
    public API (https://www.gov.uk/bank-holidays.json). Returns an empty
    set (with a printed warning) if the request fails -- callers should
    treat that as "no bank holiday adjustment", not a hard error, since
    a scheduled collection run shouldn't stop entirely just because a
    government website is briefly unreachable.

    country: one of "england-and-wales", "scotland", "northern-ireland"
    (matching gov.uk's dataset keys).
    """
    import json
    import urllib.request

    holidays: Set[date] = set()
    url = "https://www.gov.uk/bank-holidays.json"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "gckit/0.1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        events = data.get(country, {}).get("events", [])
        for event in events:
            try:
                holidays.add(date.fromisoformat(event["date"]))
            except (ValueError, KeyError):
                pass
    except Exception as e:
        print(f"  WARNING: Could not fetch bank holidays from gov.uk: {e}")
        print("           Continuing with weekend-only adjustment.")

    return holidays


def next_working_day(d: date, bank_holidays: Optional[Set[date]] = None) -> date:
    """Roll d forward to the next date that isn't a weekend or a bank holiday."""
    bank_holidays = bank_holidays or set()
    while d.weekday() >= 5 or d in bank_holidays:
        d += timedelta(days=1)
    return d


def next_friday(d: date) -> date:
    """Return d itself if it's already a Friday, otherwise the next one."""
    days_ahead = (4 - d.weekday()) % 7
    return d + timedelta(days=days_ahead)


def calculate_charge_date(
    due_date: date,
    min_charge_date: date,
    bank_holidays: Optional[Set[date]] = None,
    frequency: str = "weekly",
) -> date:
    """
    Work out the actual date to charge a customer.

    frequency="weekly": rounds forward to the next Friday (so a customer
    never gets more than one collection a week regardless of how many
    due dates fall inside it), then forward again past any bank holiday.
    frequency="monthly": just rolls forward past weekends/bank holidays,
    no Friday rounding.

    Never charges earlier than min_charge_date (your minimum lead time
    -- GoCardless typically needs at least a couple of working days'
    notice before a charge date).
    """
    charge = max(due_date, min_charge_date)
    if frequency == "monthly":
        return next_working_day(charge, bank_holidays)
    return next_working_day(next_friday(charge), bank_holidays)
