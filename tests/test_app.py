import sqlite3
import pytest

from app import create_app
from seed_demo import seed_database

@pytest.fixture
def client(tmp_path):
    db_file = tmp_path / "test_sales.db"
    app = create_app(str(db_file))
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess["csrf_token"] = "test-token"
        yield c

def test_full_acceptance_scenario(client, monkeypatch):
    monkeypatch.setattr('app.fetch_cbr_rates', lambda rev: {'ok': False, 'date': '', 'rates': []})
    # 1. Создаём категорию и товар за 1000 ₽
    client.post("/catalog/categories", data={"csrf_token": "test-token", "name": "Техника"})
    client.post(
        "/catalog/products",
        data={
            "csrf_token": "test-token",
            "sku": "T-100",
            "name": "=Наушники",
            "category_id": "1",
            "current_price": "1000.00",
        },
    )

    # 2. Первая продажа: 2 * 1000 со скидкой 10% = 1800 ₽
    client.post("/sales/draft", data={"csrf_token": "test-token", "sale_date": "2026-10-10"})
    client.post(
        "/sales/1/items",
        data={
            "csrf_token": "test-token",
            "product_id": "1",
            "quantity": "2",
            "unit_price": "1000.00",
            "discount_percent": "10",
        },
    )
    client.post("/sales/1/complete", data={"csrf_token": "test-token"})

    # 3. Вторая продажа: 1 * 1200 без скидки = 1200 ₽
    client.post("/sales/draft", data={"csrf_token": "test-token", "sale_date": "2026-10-12"})
    client.post(
        "/sales/2/items",
        data={
            "csrf_token": "test-token",
            "product_id": "1",
            "quantity": "1",
            "unit_price": "1200.00",
            "discount_percent": "0",
        },
    )
    client.post("/sales/2/complete", data={"csrf_token": "test-token"})

    # 4. Проверяем сводку: выручка 3 000,00 ₽ и средний чек 1 500,00 ₽
    summary_html = client.get("/summary").data.decode("utf-8")
    assert "3 000,00 ₽" in summary_html
    assert "1 500,00 ₽" in summary_html

    # 5. Меняем цену в каталоге -> завершённые продажи не меняются
    client.post("/catalog/products/1/price", data={"csrf_token": "test-token", "current_price": "2500.00"})
    journal_html = client.get("/journal").data.decode("utf-8")
    assert "1 800,00 ₽" in journal_html

    # 6. Отменяем вторую продажу -> остаётся выручка 1 800,00 ₽
    client.post("/sales/2/cancel", data={"csrf_token": "test-token"})
    summary_after = client.get("/summary").data.decode("utf-8")
    assert "1 800,00 ₽" in summary_after

    # 7. Экспорт CSV с фильтром и защитой от формул (=Наушники -> '=Наушники)
    csv_resp = client.get("/journal/export.csv?status=completed")
    csv_text = csv_resp.data.decode("utf-8")
    assert "'=Наушники" in csv_text
    assert "1800.00" in csv_text
    assert "1200.00" not in csv_text

def test_seed_demo_is_idempotent(tmp_path):
    db_file = str(tmp_path / "seed_test.db")
    seed_database(db_file)
    seed_database(db_file)

    conn = sqlite3.connect(db_file)
    cats = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    prods = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    sales = conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
    conn.close()

    assert cats == 4
    assert prods == 12
    assert sales == 20

