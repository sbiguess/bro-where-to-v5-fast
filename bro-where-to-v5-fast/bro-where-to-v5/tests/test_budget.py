from modules.budget import (
    activity_cost_pp, build_summary, daily_budget_pp, transport_cost, travel_minutes,
)


def test_costs_scale_with_style():
    assert activity_cost_pp("restaurant", "Budget") < activity_cost_pp("restaurant") < activity_cost_pp("restaurant", "Luxury")
    assert activity_cost_pp("park") == 0


def test_daily_budget_per_person():
    assert daily_budget_pp(12000, 2, 3) == 2000
    assert daily_budget_pp(None, 2, 3) is None


def test_transport_depends_on_group_size_and_mode():
    assert transport_cost(10, "Car", 4) == transport_cost(10, "Car", 1)      # one cab fits 4
    assert transport_cost(10, "Car", 5) == 2 * transport_cost(10, "Car", 1)  # needs two cabs
    assert transport_cost(10, "Walking", 3) == 0
    assert travel_minutes(28, "Car") == 60


def test_summary_flags_over_budget():
    s = build_summary(9000, 3000, 10000, 2, 3)
    assert s["total"] == 12000 and s["within_budget"] is False and s["remaining"] == -2000
    assert s["per_person"] == 6000
