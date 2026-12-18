from decimal import Decimal
import pytest

from logic import (
    calculate_line_total,
    calculate_sale_total,
    calculate_summary,
    format_money,
    format_percent,
    sanitize_csv_cell,
    validate_line_input,
)

def test_line_total_example_from_spec():
    # Контрольный пример из ТЗ: 2 * 1000 со скидкой 10% = 1800.00
    total = calculate_line_total(2, Decimal("1000.00"), Decimal("10.00"))
    assert total == Decimal("1800.00")

def test_line_rounding_and_sale_sum():
    l1 = calculate_line_total(3, Decimal("10.01"), Decimal("5.00"))  # 28.5285 -> 28.53
    l2 = calculate_line_total(1, Decimal("100.00"), Decimal("0.00")) # 100.00
    assert l1 == Decimal("28.53")
    assert calculate_sale_total([{"line_total": l1}, {"line_total": l2}]) == Decimal("128.53")

def test_summary_and_zero_division_protection():
    # Пустой период -> все показатели 0 без ошибки деления на ноль
    empty = calculate_summary([])
    assert empty["revenue"] == Decimal("0.00")
    assert empty["sales_count"] == 0
    assert empty["units_sold"] == 0
    assert empty["avg_check"] == Decimal("0.00")

    # Контрольный пример из ТЗ: две продажи 1800 и 1200 -> выручка 3000, средний чек 1500
    res = calculate_summary([
        {"total": Decimal("1800.00"), "units": 2},
        {"total": Decimal("1200.00"), "units": 3},
    ])
    assert res["revenue"] == Decimal("3000.00")
    assert res["sales_count"] == 2
    assert res["units_sold"] == 5
    assert res["avg_check"] == Decimal("1500.00")

def test_validation_rejects_bad_values():
    with pytest.raises(ValueError):
        validate_line_input(0, "100", "0")
    with pytest.raises(ValueError):
        validate_line_input(1, "-5", "0")
    with pytest.raises(ValueError):
        validate_line_input(1, "100", "105")
    with pytest.raises(ValueError):
        validate_line_input("1.5", "100", "0")

def test_formatting_and_csv_formula_protection():
    assert format_money(Decimal("1800")) == "1 800,00 ₽"
    assert format_percent(Decimal("10")) == "10,00%"
    assert sanitize_csv_cell("=SUM(A1:A5)") == "'=SUM(A1:A5)"
    assert sanitize_csv_cell("+100") == "'+100"
    assert sanitize_csv_cell("-50") == "'-50"
    assert sanitize_csv_cell("@cmd") == "'@cmd"
    assert sanitize_csv_cell("Обычный товар") == "Обычный товар"
