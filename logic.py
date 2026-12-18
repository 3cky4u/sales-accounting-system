from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from datetime import datetime
import re


def to_decimal(value) -> Decimal:
    """Аккуратно переводит число или строку (с точкой или запятой) в Decimal."""
    if isinstance(value, Decimal):
        return value
    text = str(value).strip().replace(" ", "").replace(",", ".")
    if not text:
        raise ValueError("Пустое числовое значение")
    try:
        dec = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"Некорректное число: {value}")
    if not dec.is_finite():
        raise ValueError("Число должно быть конечным")
    return dec


def round_money(amount: Decimal) -> Decimal:
    """Округляет денежную сумму до копеек по банковско-математическому правилу."""
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_line_input(quantity_raw, price_raw, discount_raw) -> tuple[int, Decimal, Decimal]:
    """Проверяет строку продажи: целое кол-во > 0, цена >= 0, скидка от 0 до 100."""
    qty_text = str(quantity_raw).strip()
    if not re.fullmatch(r"\d+", qty_text) or int(qty_text) <= 0:
        raise ValueError("Количество должно быть целым числом больше нуля")
    quantity = int(qty_text)

    price = to_decimal(price_raw)
    if price < Decimal("0"):
        raise ValueError("Цена не может быть отрицательной")
    price = round_money(price)

    discount = to_decimal(discount_raw if str(discount_raw).strip() != "" else "0")
    if discount < Decimal("0") or discount > Decimal("100"):
        raise ValueError("Скидка должна быть в диапазоне от 0 до 100%")
    discount = discount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return quantity, price, discount


def calculate_line_total(quantity: int, price: Decimal, discount_percent: Decimal) -> Decimal:
    """Считает сумму строки: количество * цена * (1 - скидка / 100) с округлением до копеек."""
    factor = Decimal("1") - (discount_percent / Decimal("100"))
    raw_total = Decimal(quantity) * price * factor
    return round_money(raw_total)


def calculate_sale_total(lines: list[dict]) -> Decimal:
    """Суммирует уже округлённые суммы всех строк продажи."""
    total = sum((to_decimal(line["line_total"]) for line in lines), Decimal("0.00"))
    return round_money(total)


def calculate_summary(completed_sales: list[dict]) -> dict:
    """Считает показатели сводки строго по списку завершённых продаж."""
    sales_count = len(completed_sales)
    if sales_count == 0:
        return {
            "revenue": Decimal("0.00"),
            "sales_count": 0,
            "units_sold": 0,
            "avg_check": Decimal("0.00"),
        }

    revenue = round_money(sum((to_decimal(s["total"]) for s in completed_sales), Decimal("0.00")))
    units_sold = sum(int(s["units"]) for s in completed_sales)
    avg_check = round_money(revenue / Decimal(sales_count))

    return {
        "revenue": revenue,
        "sales_count": sales_count,
        "units_sold": units_sold,
        "avg_check": avg_check,
    }


def validate_date_str(date_str: str) -> str:
    """Проверяет, что дата записана строго в формате YYYY-MM-DD."""
    text = str(date_str).strip()
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise ValueError("Дата должна быть в формате ГГГГ-ММ-ДД")
    return text


def format_money(amount) -> str:
    """Форматирует сумму красиво для экрана: 1 800,00 ₽."""
    val = round_money(to_decimal(amount))
    sign = "-" if val < 0 else ""
    abs_val = abs(val)
    whole, frac = f"{abs_val:.2f}".split(".")
    whole_spaced = f"{int(whole):,}".replace(",", " ")
    return f"{sign}{whole_spaced},{frac} ₽"


def format_percent(discount) -> str:
    """Форматирует процент скидки до двух знаков: 10,00%."""
    val = to_decimal(discount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{val:.2f}".replace(".", ",") + "%"


def sanitize_csv_cell(value) -> str:
    """Защищает текстовые поля при выгрузке в CSV от выполнения формул в Excel."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text
import json
import urllib.request

def build_analytics(completed_sales: list[dict]) -> dict:
    """Готовит данные для графиков и Топ-5 товаров строго по завершённым продажам."""
    daily_map: dict[str, Decimal] = {}
    category_map: dict[str, Decimal] = {}
    product_map: dict[str, dict] = {}

    for sale in completed_sales:
        day = sale["sale_date"]
        daily_map[day] = round_money(daily_map.get(day, Decimal("0.00")) + to_decimal(sale["total"]))

        for item in sale["items"]:
            cat = item["category_name"]
            line_sum = to_decimal(item["line_total"])
            category_map[cat] = round_money(category_map.get(cat, Decimal("0.00")) + line_sum)

            sku = item["product_sku"]
            if sku not in product_map:
                product_map[sku] = {
                    "sku": sku,
                    "name": item["product_name"],
                    "category": cat,
                    "units": 0,
                    "revenue": Decimal("0.00"),
                }
            product_map[sku]["units"] += int(item["quantity"])
            product_map[sku]["revenue"] = round_money(product_map[sku]["revenue"] + line_sum)

    daily_series = [
        {"date": d, "total": float(daily_map[d])}
        for d in sorted(daily_map.keys())
    ]

    category_series = [
        {"name": c, "total": float(val)}
        for c, val in sorted(category_map.items(), key=lambda x: x[1], reverse=True)
    ]

    top_products = sorted(
        product_map.values(),
        key=lambda x: (x["revenue"], x["units"]),
        reverse=True,
    )[:5]

    return {
        "daily_series": daily_series,
        "category_series": category_series,
        "top_products": top_products,
    }

def fetch_cbr_rates(revenue_rub: Decimal) -> dict:
    """Загружает актуальный курс USD/EUR/CNY ЦБ РФ с безопасным отказом при отсутствии сети."""
    url = "https://cbr-xml-daily.ru" + "/daily_json.js"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "SalesApp/1.0"})
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        valute = payload.get("Valute", {})
        date_iso = payload.get("Date", "")[:10]
        rev = to_decimal(revenue_rub)
        rates = []

        for code, symbol in (("USD", "$"), ("EUR", "€"), ("CNY", "¥")):
            info = valute.get(code)
            if not info:
                continue
            nominal = Decimal(str(info.get("Nominal", 1)))
            value = Decimal(str(info["Value"])) / nominal
            rate_rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            converted = round_money(rev / value) if value > 0 else Decimal("0.00")
            rates.append({
                "code": code,
                "symbol": symbol,
                "rate": f"{rate_rounded:.2f}".replace(".", ","),
                "converted": f"{converted:,.2f}".replace(",", " ").replace(".", ",") + f" {symbol}",
            })

        return {"ok": True, "date": date_iso, "rates": rates}
    except Exception:
        return {"ok": False, "date": "", "rates": []}
