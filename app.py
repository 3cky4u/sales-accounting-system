from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
import csv
import io
import os
import secrets
import sqlite3

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from logic import (
    calculate_line_total,
    calculate_sale_total,
    build_analytics,
    calculate_summary,
    fetch_cbr_rates,
    format_money,
    format_percent,
    round_money,
    sanitize_csv_cell,
    to_decimal,
    validate_date_str,
    validate_line_input,
)

MOSCOW_TZ = ZoneInfo("Europe/Moscow")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

STATUS_LABELS = {
    "draft": "Черновик",
    "completed": "Завершена",
    "cancelled": "Отменена",
}


def now_moscow_str() -> str:
    """Текущее время по Москве в понятном формате."""
    return datetime.now(MOSCOW_TZ).strftime("%Y-%m-%d %H:%M:%S+03:00")


def today_moscow_str() -> str:
    """Текущая дата по Москве в формате YYYY-MM-DD."""
    return datetime.now(MOSCOW_TZ).strftime("%Y-%m-%d")


def create_app(db_path: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
    app.config["DATABASE"] = db_path or os.path.join(BASE_DIR, "sales.db")

    def get_db() -> sqlite3.Connection:
        if "db" not in g:
            conn = sqlite3.connect(app.config["DATABASE"])
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            g.db = conn
        return g.db

    @app.teardown_appcontext
    def close_db(exception=None) -> None:
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    def init_db() -> None:
        conn = sqlite3.connect(app.config["DATABASE"])
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            );

            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sku TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                category_id INTEGER NOT NULL,
                current_price TEXT NOT NULL,
                FOREIGN KEY (category_id) REFERENCES categories(id)
            );

            CREATE TABLE IF NOT EXISTS sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_date TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('draft', 'completed', 'cancelled')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sale_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK (quantity > 0),
                unit_price TEXT NOT NULL,
                discount_percent TEXT NOT NULL,
                line_total TEXT NOT NULL,
                fixed_category_name TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (sale_id) REFERENCES sales(id) ON DELETE CASCADE,
                FOREIGN KEY (product_id) REFERENCES products(id)
            );
            """
        )
        conn.commit()
        conn.close()

    init_db()

    @app.before_request
    def ensure_csrf_token() -> None:
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)

    def check_csrf() -> None:
        token = request.form.get("csrf_token", "")
        if not token or token != session.get("csrf_token"):
            abort(400, description="Ошибка проверки безопасности формы (CSRF).")

    @app.context_processor
    def inject_helpers():
        return {
            "csrf_token": session.get("csrf_token", ""),
            "format_money": format_money,
            "format_percent": format_percent,
            "status_labels": STATUS_LABELS,
        }

    def fetch_sale_with_items(db: sqlite3.Connection, sale_id: int) -> dict | None:
        sale_row = db.execute("SELECT * FROM sales WHERE id = ?", (sale_id,)).fetchone()
        if sale_row is None:
            return None

        items_rows = db.execute(
            """
            SELECT
                si.id,
                si.sale_id,
                si.product_id,
                si.quantity,
                si.unit_price,
                si.discount_percent,
                si.line_total,
                si.fixed_category_name,
                p.sku AS product_sku,
                p.name AS product_name,
                c.name AS current_category_name
            FROM sale_items si
            JOIN products p ON p.id = si.product_id
            JOIN categories c ON c.id = p.category_id
            WHERE si.sale_id = ?
            ORDER BY si.id ASC
            """,
            (sale_id,),
        ).fetchall()

        items = []
        for r in items_rows:
            cat_name = (
                r["fixed_category_name"]
                if sale_row["status"] in ("completed", "cancelled") and r["fixed_category_name"]
                else r["current_category_name"]
            )
            items.append(
                {
                    "id": r["id"],
                    "product_id": r["product_id"],
                    "product_sku": r["product_sku"],
                    "product_name": r["product_name"],
                    "category_name": cat_name,
                    "quantity": int(r["quantity"]),
                    "unit_price": to_decimal(r["unit_price"]),
                    "discount_percent": to_decimal(r["discount_percent"]),
                    "line_total": to_decimal(r["line_total"]),
                }
            )

        total = calculate_sale_total(items)
        units = sum(item["quantity"] for item in items)
        return {
            "id": sale_row["id"],
            "sale_date": sale_row["sale_date"],
            "status": sale_row["status"],
            "created_at": sale_row["created_at"],
            "updated_at": sale_row["updated_at"],
            "items": items,
            "total": total,
            "units": units,
        }

    def build_journal_query(date_from: str, date_to: str, status_filter: str) -> tuple[str, list]:
        conditions = []
        params: list = []

        if date_from:
            conditions.append("s.sale_date >= ?")
            params.append(date_from)
        if date_to:
            conditions.append("s.sale_date <= ?")
            params.append(date_to)
        if status_filter in ("draft", "completed", "cancelled"):
            conditions.append("s.status = ?")
            params.append(status_filter)

        where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        sql = f"""
            SELECT s.id, s.sale_date, s.status, s.created_at, s.updated_at
            FROM sales s
            {where_clause}
            ORDER BY s.sale_date DESC, s.id DESC
        """
        return sql, params

    @app.route("/")
    def index():
        return redirect(url_for("catalog"))
    @app.route("/catalog")
    def catalog():
        db = get_db()
        categories = db.execute("SELECT id, name FROM categories ORDER BY name ASC").fetchall()
        products = db.execute(
            """
            SELECT p.id, p.sku, p.name, p.category_id, p.current_price, c.name AS category_name
            FROM products p
            JOIN categories c ON c.id = p.category_id
            ORDER BY c.name ASC, p.name ASC
            """
        ).fetchall()
        return render_template("catalog.html", categories=categories, products=products)

    @app.route("/catalog/categories", methods=["POST"])
    def add_category():
        check_csrf()
        name = request.form.get("name", "").strip()
        if not name:
            flash("Название категории не может быть пустым.", "error")
            return redirect(url_for("catalog"))

        db = get_db()
        try:
            db.execute("INSERT INTO categories (name) VALUES (?)", (name,))
            db.commit()
            flash(f"Категория «{name}» добавлена.", "success")
        except sqlite3.IntegrityError:
            flash("Категория с таким названием уже существует.", "error")
        return redirect(url_for("catalog"))

    @app.route("/catalog/products", methods=["POST"])
    def add_product():
        check_csrf()
        sku = request.form.get("sku", "").strip()
        name = request.form.get("name", "").strip()
        category_id_raw = request.form.get("category_id", "").strip()
        price_raw = request.form.get("current_price", "").strip()

        if not sku or not name:
            flash("Укажите артикул и название товара.", "error")
            return redirect(url_for("catalog"))

        try:
            category_id = int(category_id_raw)
            price = round_money(to_decimal(price_raw))
            if price < Decimal("0"):
                raise ValueError("Цена не может быть отрицательной")
        except (ValueError, TypeError):
            flash("Проверьте корректность категории и цены (цена должна быть >= 0).", "error")
            return redirect(url_for("catalog"))

        db = get_db()
        cat = db.execute("SELECT id FROM categories WHERE id = ?", (category_id,)).fetchone()
        if cat is None:
            flash("Выбранная категория не найдена.", "error")
            return redirect(url_for("catalog"))

        try:
            db.execute(
                "INSERT INTO products (sku, name, category_id, current_price) VALUES (?, ?, ?, ?)",
                (sku, name, category_id, f"{price:.2f}"),
            )
            db.commit()
            flash(f"Товар «{name}» добавлен в каталог.", "success")
        except sqlite3.IntegrityError:
            flash("Товар с таким артикулом уже есть в каталоге.", "error")
        return redirect(url_for("catalog"))

    @app.route("/catalog/products/<int:product_id>/price", methods=["POST"])
    def update_product_price(product_id: int):
        check_csrf()
        price_raw = request.form.get("current_price", "").strip()
        try:
            new_price = round_money(to_decimal(price_raw))
            if new_price < Decimal("0"):
                raise ValueError("Цена не может быть отрицательной")
        except ValueError:
            flash("Некорректная цена. Укажите число >= 0.", "error")
            return redirect(url_for("catalog"))

        db = get_db()
        cur = db.execute(
            "UPDATE products SET current_price = ? WHERE id = ?",
            (f"{new_price:.2f}", product_id),
        )
        db.commit()
        if cur.rowcount == 0:
            flash("Товар не найден.", "error")
        else:
            flash("Текущая цена товара обновлена (завершённые продажи не изменились).", "success")
        return redirect(url_for("catalog"))

    @app.route("/sales/new")
    def new_sale():
        db = get_db()
        products = db.execute(
            """
            SELECT p.id, p.sku, p.name, p.current_price, c.name AS category_name
            FROM products p
            JOIN categories c ON c.id = p.category_id
            ORDER BY p.name ASC
            """
        ).fetchall()

        sale_id_raw = request.args.get("sale_id", "").strip()
        sale = None
        if sale_id_raw.isdigit():
            sale = fetch_sale_with_items(db, int(sale_id_raw))

        return render_template(
            "new_sale.html",
            products=products,
            sale=sale,
            today=today_moscow_str(),
        )

    @app.route("/sales/draft", methods=["POST"])
    def create_draft():
        check_csrf()
        sale_date_raw = request.form.get("sale_date", today_moscow_str())
        try:
            sale_date = validate_date_str(sale_date_raw)
        except ValueError as err:
            flash(str(err), "error")
            return redirect(url_for("new_sale"))

        db = get_db()
        now_ts = now_moscow_str()
        cur = db.execute(
            "INSERT INTO sales (sale_date, status, created_at, updated_at) VALUES (?, 'draft', ?, ?)",
            (sale_date, now_ts, now_ts),
        )
        db.commit()
        flash(f"Создан черновик продажи №{cur.lastrowid}. Добавьте позиции.", "success")
        return redirect(url_for("new_sale", sale_id=cur.lastrowid))

    @app.route("/sales/<int:sale_id>/date", methods=["POST"])
    def update_draft_date(sale_id: int):
        check_csrf()
        db = get_db()
        sale = db.execute("SELECT status FROM sales WHERE id = ?", (sale_id,)).fetchone()
        if sale is None:
            abort(404)
        if sale["status"] != "draft":
            flash("Редактировать можно только черновик продажи.", "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        try:
            sale_date = validate_date_str(request.form.get("sale_date", ""))
        except ValueError as err:
            flash(str(err), "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        db.execute(
            "UPDATE sales SET sale_date = ?, updated_at = ? WHERE id = ?",
            (sale_date, now_moscow_str(), sale_id),
        )
        db.commit()
        flash("Дата черновика обновлена.", "success")
        return redirect(url_for("new_sale", sale_id=sale_id))

    @app.route("/sales/<int:sale_id>/items", methods=["POST"])
    def add_sale_item(sale_id: int):
        check_csrf()
        db = get_db()
        sale = db.execute("SELECT status FROM sales WHERE id = ?", (sale_id,)).fetchone()
        if sale is None:
            abort(404)
        if sale["status"] != "draft":
            flash("Добавлять строки можно только в черновик продажи.", "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        product_id_raw = request.form.get("product_id", "").strip()
        if not product_id_raw.isdigit():
            flash("Выберите товар из списка.", "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        product = db.execute(
            """
            SELECT p.id, p.current_price, c.name AS category_name
            FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE p.id = ?
            """,
            (int(product_id_raw),),
        ).fetchone()
        if product is None:
            flash("Выбранный товар не найден.", "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        price_input = request.form.get("unit_price", "").strip() or product["current_price"]
        qty_input = request.form.get("quantity", "1")
        discount_input = request.form.get("discount_percent", "0")

        try:
            quantity, unit_price, discount = validate_line_input(qty_input, price_input, discount_input)
        except ValueError as err:
            flash(str(err), "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        line_total = calculate_line_total(quantity, unit_price, discount)
        db.execute(
            """
            INSERT INTO sale_items
            (sale_id, product_id, quantity, unit_price, discount_percent, line_total, fixed_category_name)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sale_id,
                product["id"],
                quantity,
                f"{unit_price:.2f}",
                f"{discount:.2f}",
                f"{line_total:.2f}",
                product["category_name"],
            ),
        )
        db.execute("UPDATE sales SET updated_at = ? WHERE id = ?", (now_moscow_str(), sale_id))
        db.commit()
        flash("Позиция добавлена в черновик.", "success")
        return redirect(url_for("new_sale", sale_id=sale_id))
    @app.route("/sales/<int:sale_id>/items/<int:item_id>/edit", methods=["POST"])
    def edit_sale_item(sale_id: int, item_id: int):
        check_csrf()
        db = get_db()
        sale = db.execute("SELECT status FROM sales WHERE id = ?", (sale_id,)).fetchone()
        if sale is None:
            abort(404)
        if sale["status"] != "draft":
            flash("Редактировать позиции можно только в черновике продажи.", "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        item = db.execute(
            "SELECT id FROM sale_items WHERE id = ? AND sale_id = ?",
            (item_id, sale_id),
        ).fetchone()
        if item is None:
            abort(404)

        qty_input = request.form.get("quantity", "1")
        price_input = request.form.get("unit_price", "0")
        discount_input = request.form.get("discount_percent", "0")

        try:
            quantity, unit_price, discount = validate_line_input(qty_input, price_input, discount_input)
        except ValueError as err:
            flash(str(err), "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        line_total = calculate_line_total(quantity, unit_price, discount)
        db.execute(
            """
            UPDATE sale_items
            SET quantity = ?, unit_price = ?, discount_percent = ?, line_total = ?
            WHERE id = ? AND sale_id = ?
            """,
            (
                quantity,
                f"{unit_price:.2f}",
                f"{discount:.2f}",
                f"{line_total:.2f}",
                item_id,
                sale_id,
            ),
        )
        db.execute("UPDATE sales SET updated_at = ? WHERE id = ?", (now_moscow_str(), sale_id))
        db.commit()
        flash("Позиция в черновике обновлена.", "success")
        return redirect(url_for("new_sale", sale_id=sale_id))

    @app.route("/sales/<int:sale_id>/items/<int:item_id>/delete", methods=["POST"])
    def delete_sale_item(sale_id: int, item_id: int):
        check_csrf()
        db = get_db()
        sale = db.execute("SELECT status FROM sales WHERE id = ?", (sale_id,)).fetchone()
        if sale is None:
            abort(404)
        if sale["status"] != "draft":
            flash("Удалять строки можно только из черновика продажи.", "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        db.execute("DELETE FROM sale_items WHERE id = ? AND sale_id = ?", (item_id, sale_id))
        db.execute("UPDATE sales SET updated_at = ? WHERE id = ?", (now_moscow_str(), sale_id))
        db.commit()
        flash("Позиция удалена из черновика.", "success")
        return redirect(url_for("new_sale", sale_id=sale_id))

    @app.route("/sales/<int:sale_id>/complete", methods=["POST"])
    def complete_sale(sale_id: int):
        check_csrf()
        db = get_db()
        sale = db.execute("SELECT status FROM sales WHERE id = ?", (sale_id,)).fetchone()
        if sale is None:
            abort(404)
        if sale["status"] != "draft":
            flash("Завершить можно только черновик продажи.", "error")
            return redirect(url_for("journal"))

        items_count = db.execute(
            "SELECT COUNT(*) AS cnt FROM sale_items WHERE sale_id = ?",
            (sale_id,),
        ).fetchone()["cnt"]
        if items_count == 0:
            flash("Нельзя завершить пустую продажу без позиций.", "error")
            return redirect(url_for("new_sale", sale_id=sale_id))

        db.execute(
            """
            UPDATE sale_items
            SET fixed_category_name = (
                SELECT c.name
                FROM products p
                JOIN categories c ON c.id = p.category_id
                WHERE p.id = sale_items.product_id
            )
            WHERE sale_id = ?
            """,
            (sale_id,),
        )
        db.execute(
            "UPDATE sales SET status = 'completed', updated_at = ? WHERE id = ?",
            (now_moscow_str(), sale_id),
        )
        db.commit()
        flash(f"Продажа №{sale_id} завершена и зафиксирована в журнале.", "success")
        return redirect(url_for("journal"))

    @app.route("/sales/<int:sale_id>/cancel", methods=["POST"])
    def cancel_sale(sale_id: int):
        check_csrf()
        db = get_db()
        sale = db.execute("SELECT status FROM sales WHERE id = ?", (sale_id,)).fetchone()
        if sale is None:
            abort(404)
        if sale["status"] != "completed":
            flash("Отменить можно только завершённую продажу.", "error")
            return redirect(url_for("journal"))

        db.execute(
            "UPDATE sales SET status = 'cancelled', updated_at = ? WHERE id = ?",
            (now_moscow_str(), sale_id),
        )
        db.commit()
        flash(f"Продажа №{sale_id} отменена.", "success")
        return redirect(url_for("journal"))

    @app.route("/sales/<int:sale_id>/receipt")
    def sale_receipt(sale_id: int):
        db = get_db()
        sale = fetch_sale_with_items(db, sale_id)
        if sale is None:
            abort(404)
        return render_template("receipt.html", sale=sale)

    @app.route("/journal")
    def journal():
        date_from = request.args.get("date_from", "").strip()
        date_to = request.args.get("date_to", "").strip()
        status_filter = request.args.get("status", "all").strip()

        for label, d_val in (("Дата с", date_from), ("Дата по", date_to)):
            if d_val:
                try:
                    validate_date_str(d_val)
                except ValueError:
                    flash(f"{label}: некорректный формат даты (нужен ГГГГ-ММ-ДД).", "error")
                    return redirect(url_for("journal"))

        db = get_db()
        sql, params = build_journal_query(date_from, date_to, status_filter)
        rows = db.execute(sql, params).fetchall()
        sales = [fetch_sale_with_items(db, r["id"]) for r in rows]

        return render_template(
            "journal.html",
            sales=sales,
            date_from=date_from,
            date_to=date_to,
            status_filter=status_filter,
        )

    @app.route("/journal/export.csv")
    def export_journal_csv():
        date_from = request.args.get("date_from", "").strip()
        date_to = request.args.get("date_to", "").strip()
        status_filter = request.args.get("status", "all").strip()

        for d_val in (date_from, date_to):
            if d_val:
                try:
                    validate_date_str(d_val)
                except ValueError:
                    abort(400, description="Некорректная дата в фильтре экспорта.")

        db = get_db()
        sql, params = build_journal_query(date_from, date_to, status_filter)
        rows = db.execute(sql, params).fetchall()
        sales = [fetch_sale_with_items(db, r["id"]) for r in rows]

        output = io.StringIO()
        output.write("\ufeff")
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(
            [
                "ID продажи",
                "Дата",
                "Статус",
                "Артикул",
                "Товар",
                "Категория",
                "Количество",
                "Цена продажи",
                "Скидка (%)",
                "Сумма строки",
                "Итого по продаже",
            ]
        )

        for sale in sales:
            status_ru = STATUS_LABELS.get(sale["status"], sale["status"])
            if not sale["items"]:
                writer.writerow(
                    [
                        sale["id"],
                        sanitize_csv_cell(sale["sale_date"]),
                        sanitize_csv_cell(status_ru),
                        "",
                        "",
                        "",
                        0,
                        "0.00",
                        "0.00",
                        "0.00",
                        f"{sale['total']:.2f}",
                    ]
                )
            else:
                for item in sale["items"]:
                    writer.writerow(
                        [
                            sale["id"],
                            sanitize_csv_cell(sale["sale_date"]),
                            sanitize_csv_cell(status_ru),
                            sanitize_csv_cell(item["product_sku"]),
                            sanitize_csv_cell(item["product_name"]),
                            sanitize_csv_cell(item["category_name"]),
                            item["quantity"],
                            f"{item['unit_price']:.2f}",
                            f"{item['discount_percent']:.2f}",
                            f"{item['line_total']:.2f}",
                            f"{sale['total']:.2f}",
                        ]
                    )

        csv_bytes = output.getvalue().encode("utf-8")
        return Response(
            csv_bytes,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="sales_journal.csv"'},
        )

    @app.route("/summary")
    def summary():
        date_from = request.args.get("date_from", "").strip()
        date_to = request.args.get("date_to", "").strip()

        for label, d_val in (("Дата с", date_from), ("Дата по", date_to)):
            if d_val:
                try:
                    validate_date_str(d_val)
                except ValueError:
                    flash(f"{label}: некорректный формат даты (нужен ГГГГ-ММ-ДД).", "error")
                    return redirect(url_for("summary"))

        db = get_db()
        sql, params = build_journal_query(date_from, date_to, "completed")
        rows = db.execute(sql, params).fetchall()
        completed_sales = [fetch_sale_with_items(db, r["id"]) for r in rows]
        metrics = calculate_summary(completed_sales)
        analytics = build_analytics(completed_sales)
        cbr = fetch_cbr_rates(metrics["revenue"])

        return render_template(
            "summary.html",
            metrics=metrics,
            analytics=analytics,
            cbr=cbr,
            completed_sales=completed_sales,
            date_from=date_from,
            date_to=date_to,
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)



