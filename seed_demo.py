from datetime import datetime, timedelta
from decimal import Decimal
import sqlite3

from app import MOSCOW_TZ, create_app
from logic import calculate_line_total, round_money

DEMO_CATEGORIES = [
    "Напитки",
    "Хлеб и сладости",
    "Продукты",
    "Хозтовары",
]

DEMO_PRODUCTS = [
    ("DRK-001", "Вода без газа 1.5 л", "Напитки", "65.00"),
    ("DRK-002", "Чай чёрный 25 пакетиков", "Напитки", "140.00"),
    ("DRK-003", "Сок яблочный 1 л", "Напитки", "130.00"),
    ("BAK-001", "Батон нарезной 400 г", "Хлеб и сладости", "55.00"),
    ("BAK-002", "Шоколад молочный 90 г", "Хлеб и сладости", "120.00"),
    ("BAK-003", "Печенье сахарное 300 г", "Хлеб и сладости", "95.00"),
    ("GRO-001", "Спагетти 450 г", "Продукты", "85.00"),
    ("GRO-002", "Гречка 800 г", "Продукты", "110.00"),
    ("GRO-003", "Масло подсолнечное 1 л", "Продукты", "160.00"),
    ("HSH-001", "Салфетки бумажные 100 шт.", "Хозтовары", "60.00"),
    ("HSH-002", "Пакеты для мусора 30 л (20 шт.)", "Хозтовары", "90.00"),
    ("HSH-003", "Средство для посуды 500 мл", "Хозтовары", "150.00"),
]

# 20 продаж за последние 2 месяца (дней назад от сегодня, статус, список позиций)
DEMO_SALES_SPEC = [
    (58, "completed", [("DRK-001", 4, "0"), ("BAK-001", 2, "0")]),
    (55, "completed", [("GRO-001", 3, "5"), ("GRO-003", 1, "0")]),
    (51, "completed", [("DRK-002", 2, "0"), ("BAK-002", 3, "10")]),
    (48, "completed", [("HSH-001", 2, "0"), ("HSH-003", 1, "0")]),
    (44, "completed", [("GRO-002", 2, "0"), ("BAK-003", 2, "5")]),
    (41, "completed", [("DRK-003", 3, "0"), ("BAK-001", 2, "0")]),
    (38, "cancelled", [("GRO-003", 4, "10"), ("DRK-002", 2, "0")]),
    (35, "completed", [("DRK-001", 6, "5"), ("HSH-002", 2, "0")]),
    (32, "completed", [("BAK-002", 4, "0"), ("BAK-003", 3, "0")]),
    (29, "completed", [("GRO-001", 5, "10"), ("GRO-002", 2, "0")]),
    (25, "completed", [("DRK-002", 3, "0"), ("HSH-001", 4, "0")]),
    (22, "completed", [("GRO-003", 2, "5"), ("BAK-001", 3, "0")]),
    (19, "completed", [("HSH-002", 3, "0"), ("HSH-003", 2, "10")]),
    (16, "completed", [("DRK-003", 4, "0"), ("BAK-002", 2, "0")]),
    (13, "completed", [("GRO-002", 3, "5"), ("DRK-001", 5, "0")]),
    (10, "completed", [("BAK-003", 4, "10"), ("DRK-002", 1, "0")]),
    (7, "completed", [("GRO-001", 2, "0"), ("HSH-001", 3, "0")]),
    (4, "completed", [("GRO-003", 2, "0"), ("BAK-002", 3, "5")]),
    (2, "completed", [("DRK-001", 4, "0"), ("DRK-003", 2, "10"), ("BAK-001", 2, "0")]),
    (0, "draft", [("DRK-002", 2, "0"), ("BAK-002", 1, "5")]),
]


def seed_database(db_path: str | None = None) -> None:
    app = create_app(db_path)
    target_db = app.config["DATABASE"]

    conn = sqlite3.connect(target_db)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    for cat_name in DEMO_CATEGORIES:
        conn.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (cat_name,))

    cat_map = {
        row["name"]: row["id"]
        for row in conn.execute("SELECT id, name FROM categories").fetchall()
    }

    for sku, name, cat_name, price_str in DEMO_PRODUCTS:
        conn.execute(
            """
            INSERT OR IGNORE INTO products (sku, name, category_id, current_price)
            VALUES (?, ?, ?, ?)
            """,
            (sku, name, cat_map[cat_name], price_str),
        )

    prod_map = {
        row["sku"]: {
            "id": row["id"],
            "price": Decimal(row["current_price"]),
            "category_name": row["category_name"],
        }
        for row in conn.execute(
            """
            SELECT p.id, p.sku, p.current_price, c.name AS category_name
            FROM products p
            JOIN categories c ON c.id = p.category_id
            """
        ).fetchall()
    }

    existing_sales = conn.execute("SELECT COUNT(*) AS cnt FROM sales").fetchone()["cnt"]
    if existing_sales == 0:
        now_dt = datetime.now(MOSCOW_TZ)
        for days_ago, status, lines in DEMO_SALES_SPEC:
            sale_dt = now_dt - timedelta(days=days_ago)
            sale_date_str = sale_dt.strftime("%Y-%m-%d")
            ts_str = sale_dt.strftime("%Y-%m-%d %H:%M:%S+03:00")

            cur = conn.execute(
                """
                INSERT INTO sales (sale_date, status, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (sale_date_str, status, ts_str, ts_str),
            )
            sale_id = cur.lastrowid

            for sku, qty, disc_str in lines:
                prod = prod_map[sku]
                unit_price = round_money(prod["price"])
                discount = round_money(Decimal(disc_str))
                line_total = calculate_line_total(qty, unit_price, discount)

                conn.execute(
                    """
                    INSERT INTO sale_items
                        (sale_id, product_id, quantity, unit_price, discount_percent, line_total, fixed_category_name)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sale_id,
                        prod["id"],
                        qty,
                        f"{unit_price:.2f}",
                        f"{discount:.2f}",
                        f"{line_total:.2f}",
                        prod["category_name"],
                    ),
                )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    seed_database()
    print("Демо-данные загружены: 4 категории, 12 товаров, 20 продаж.")
