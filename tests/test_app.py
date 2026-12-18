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
    monkeypatch.setattr("app.fetch_cbr_rates", lambda rev: {"ok": False, "date": "", "rates": []})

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

    # Создаём черновик, добавляем позицию и редактируем её прямо в черновике
    client.post("/sales/draft", data={"csrf_token": "test-token", "sale_date": "2026-10-10"})
    client.post(
        "/sales/1/items",
        data={
            "csrf_token": "test-token",
            "product_id": "1",
            "quantity": "1",
            "unit_price": "1000.00",
            "discount_percent": "0",
        },
    )
    client.post(
        "/sales/1/items/1/edit",
        data={
            "csrf_token": "test-token",
            "quantity": "2",
            "unit_price": "1000.00",
            "discount_percent": "10",
        },
    )
    client.post("/sales/1/complete", data={"csrf_token": "test-token"})

    # Вторая продажа: 1 * 1200 = 1200 ₽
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

    # Проверяем сводку: выручка 3 000,00 ₽ и средний чек 1 500,00 ₽
    summary_html = client.get("/summary").data.decode("utf-8")
    assert "3 000,00 ₽" in summary_html
    assert "1 500,00 ₽" in summary_html

    # Меняем цену в каталоге -> завершённые продажи не меняются
    client.post("/catalog/products/1/price", data={"csrf_token": "test-token", "current_price": "2500.00"})
    journal_html = client.get("/journal").data.decode("utf-8")
    assert "1 800,00 ₽" in journal_html

    # Отменяем вторую продажу -> остаётся 1 800,00 ₽
    client.post("/sales/2/cancel", data={"csrf_token": "test-token"})
    summary_after = client.get("/summary").data.decode("utf-8")
    assert "1 800,00 ₽" in summary_after

    # Экспорт CSV с фильтром и защитой от формул
    csv_text = client.get("/journal/export.csv?status=completed").data.decode("utf-8")
    assert "'=Наушники" in csv_text
    assert "1800.00" in csv_text
    assert "1200.00" not in csv_text

def test_constraints_and_persistence(tmp_path):
    db_file = str(tmp_path / "persist.db")
    app1 = create_app(db_file)
    app1.config["TESTING"] = True

    with app1.test_client() as c1:
        with c1.session_transaction() as sess:
            sess["csrf_token"] = "tok"

        c1.post("/catalog/categories", data={"csrf_token": "tok", "name": "Еда"})
        c1.post("/catalog/products", data={"csrf_token": "tok", "sku": "F-1", "name": "Хлеб", "category_id": "1", "current_price": "50.00"})
        c1.post("/sales/draft", data={"csrf_token": "tok", "sale_date": "2026-10-15"})

        # Нельзя завершить пустой черновик
        c1.post("/sales/1/complete", data={"csrf_token": "tok"})
        assert "Черновик" in c1.get("/journal").data.decode("utf-8")

        # Добавляем валидную позицию и пробуем испортить её неверным вводом
        c1.post("/sales/1/items", data={"csrf_token": "tok", "product_id": "1", "quantity": "2", "unit_price": "50.00", "discount_percent": "0"})
        c1.post("/sales/1/items/1/edit", data={"csrf_token": "tok", "quantity": "0", "unit_price": "50.00", "discount_percent": "150"})
        assert "100,00 ₽" in c1.get("/sales/new?sale_id=1").data.decode("utf-8")

        # Завершаем продажу и проверяем запрет её редактирования
        c1.post("/sales/1/complete", data={"csrf_token": "tok"})
        c1.post("/sales/1/items/1/edit", data={"csrf_token": "tok", "quantity": "10", "unit_price": "50.00", "discount_percent": "0"})
        assert "100,00 ₽" in c1.get("/journal").data.decode("utf-8")

    # Имитация перезапуска приложения на той же БД -> данные сохранились
    app2 = create_app(db_file)
    app2.config["TESTING"] = True
    with app2.test_client() as c2:
        assert "100,00 ₽" in c2.get("/journal").data.decode("utf-8")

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
