from datetime import date

from gckit.workdays import calculate_charge_date, next_friday, next_working_day


def test_next_friday_from_monday():
    assert next_friday(date(2026, 5, 4)) == date(2026, 5, 8)  # Mon -> Fri same week


def test_next_friday_from_friday_stays():
    assert next_friday(date(2026, 5, 8)) == date(2026, 5, 8)


def test_next_friday_from_saturday_rolls_to_next_week():
    assert next_friday(date(2026, 5, 9)) == date(2026, 5, 15)  # Sat -> next Fri


def test_next_working_day_skips_weekend():
    assert next_working_day(date(2026, 5, 9)) == date(2026, 5, 11)  # Sat -> Mon


def test_next_working_day_skips_bank_holiday():
    holidays = {date(2026, 5, 4)}  # a Monday
    assert next_working_day(date(2026, 5, 4), holidays) == date(2026, 5, 5)


def test_next_working_day_no_adjustment_needed():
    assert next_working_day(date(2026, 5, 6)) == date(2026, 5, 6)  # a Wednesday


def test_calculate_charge_date_weekly_rounds_to_friday():
    due = date(2026, 5, 6)  # Wednesday
    min_charge = date(2026, 5, 1)
    assert calculate_charge_date(due, min_charge, frequency="weekly") == date(2026, 5, 8)


def test_calculate_charge_date_never_before_min_charge_date():
    due = date(2026, 5, 1)  # earlier than min charge date
    min_charge = date(2026, 5, 10)
    result = calculate_charge_date(due, min_charge, frequency="weekly")
    assert result >= min_charge


def test_calculate_charge_date_monthly_no_friday_rounding():
    due = date(2026, 5, 6)  # Wednesday
    min_charge = date(2026, 5, 1)
    assert calculate_charge_date(due, min_charge, frequency="monthly") == date(2026, 5, 6)


def test_calculate_charge_date_monthly_skips_weekend():
    due = date(2026, 5, 9)  # Saturday
    min_charge = date(2026, 5, 1)
    assert calculate_charge_date(due, min_charge, frequency="monthly") == date(2026, 5, 11)
