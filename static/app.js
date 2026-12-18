document.addEventListener("DOMContentLoaded", () => {
    const productSelect = document.getElementById("product_id");
    const priceInput = document.getElementById("unit_price");
    const qtyInput = document.getElementById("quantity");
    const discountInput = document.getElementById("discount_percent");
    const previewEl = document.getElementById("line-preview");

    function updatePreview() {
        if (!priceInput || !qtyInput || !discountInput || !previewEl) return;
        const qty = parseFloat(qtyInput.value) || 0;
        const price = parseFloat((priceInput.value || "0").replace(",", ".")) || 0;
        const disc = parseFloat((discountInput.value || "0").replace(",", ".")) || 0;
        const clampedDisc = Math.min(100, Math.max(0, disc));
        const total = Math.max(0, qty * price * (1 - clampedDisc / 100));
        previewEl.textContent = total.toLocaleString("ru-RU", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        }) + " ₽";
    }

    if (productSelect && priceInput) {
        productSelect.addEventListener("change", () => {
            const opt = productSelect.options[productSelect.selectedIndex];
            const defaultPrice = opt ? opt.getAttribute("data-price") : "";
            if (defaultPrice) {
                priceInput.value = defaultPrice;
            }
            updatePreview();
        });
    }

    [priceInput, qtyInput, discountInput].forEach((el) => {
        if (el) el.addEventListener("input", updatePreview);
    });

    updatePreview();
});

document.addEventListener("DOMContentLoaded", () => {
    // Живой поиск и фильтр по категории в каталоге
    const searchInput = document.getElementById("catalog-search");
    const catFilter = document.getElementById("catalog-cat-filter");
    const prodTable = document.getElementById("products-table");

    function filterCatalog() {
        if (!prodTable) return;
        const q = (searchInput ? searchInput.value : "").trim().toLowerCase();
        const cat = catFilter ? catFilter.value : "";
        const rows = prodTable.querySelectorAll("tbody tr");
        rows.forEach((row) => {
            const sku = row.cells[1].textContent.toLowerCase();
            const name = row.cells[2].textContent.toLowerCase();
            const rowCat = row.cells[3].textContent.trim();
            const matchText = !q || sku.includes(q) || name.includes(q);
            const matchCat = !cat || rowCat === cat;
            row.style.display = (matchText && matchCat) ? "" : "none";
        });
    }

    if (searchInput) searchInput.addEventListener("input", filterCatalog);
    if (catFilter) catFilter.addEventListener("change", filterCatalog);

    // Отрисовка графиков на странице Сводка
    const dataScript = document.getElementById("analytics-data");
    if (dataScript) {
        const analytics = JSON.parse(dataScript.textContent || "{}");
        const dailyBox = document.getElementById("daily-chart");
        const catBox = document.getElementById("category-bars");

        if (dailyBox && Array.isArray(analytics.daily_series) && analytics.daily_series.length) {
            const maxVal = Math.max(...analytics.daily_series.map((d) => d.total), 1);
            analytics.daily_series.forEach((d) => {
                const h = Math.max(8, Math.round((d.total / maxVal) * 140));
                const bar = document.createElement("div");
                bar.style.flex = "1";
                bar.style.height = h + "px";
                bar.style.background = "var(--accent)";
                bar.style.borderRadius = "4px 4px 0 0";
                bar.style.minWidth = "8px";
                bar.style.cursor = "pointer";
                bar.title = `${d.date}: ${d.total.toLocaleString("ru-RU", { minimumFractionDigits: 2 })} ₽`;
                bar.addEventListener("mouseenter", () => (bar.style.background = "var(--accent-hover)"));
                bar.addEventListener("mouseleave", () => (bar.style.background = "var(--accent)"));
                dailyBox.appendChild(bar);
            });
        }

        if (catBox && Array.isArray(analytics.category_series) && analytics.category_series.length) {
            const sumAll = analytics.category_series.reduce((acc, c) => acc + c.total, 0) || 1;
            analytics.category_series.forEach((c) => {
                const pct = Math.round((c.total / sumAll) * 100);
                const row = document.createElement("div");
                row.innerHTML = `
                    <div style="display:flex; justify-content:space-between; font-size:13px; margin-bottom:4px;">
                        <span>${c.name}</span>
                        <strong>${c.total.toLocaleString("ru-RU", { minimumFractionDigits: 2 })} ₽ (${pct}%)</strong>
                    </div>
                    <div style="height:8px; background:var(--bg); border-radius:999px; overflow:hidden;">
                        <div style="height:100%; width:${pct}%; background:var(--accent);"></div>
                    </div>
                `;
                catBox.appendChild(row);
            });
        }
    }
});

document.addEventListener("DOMContentLoaded", () => {
    const sel = document.getElementById("product_id");
    const thumb = document.getElementById("selected-product-thumb");
    const title = document.getElementById("selected-product-title");
    const meta = document.getElementById("selected-product-meta");

    function updateSelectedProductCard() {
        if (!sel || !thumb || !title || !meta) return;
        const opt = sel.options[sel.selectedIndex];
        if (!opt) return;
        const sku = opt.getAttribute("data-sku") || "";
        const name = opt.getAttribute("data-name") || "";
        const cat = opt.getAttribute("data-category") || "";
        const price = opt.getAttribute("data-price") || "0.00";
        thumb.innerHTML = (typeof PRODUCT_ICONS !== "undefined" && PRODUCT_ICONS[sku]) ? PRODUCT_ICONS[sku] : (typeof FALLBACK_ICON !== "undefined" ? FALLBACK_ICON : "");
        title.textContent = name;
        meta.textContent = `Артикул: ${sku} · Категория: ${cat} · Базовая цена: ${price} ₽`;
    }

    if (sel) {
        sel.addEventListener("change", updateSelectedProductCard);
        updateSelectedProductCard();
    }
});

document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-quick-days]").forEach((btn) => {
        btn.addEventListener("click", () => {
            const days = parseInt(btn.getAttribute("data-quick-days") || "0", 10);
            const end = new Date();
            const start = new Date();
            start.setDate(end.getDate() - days);
            const fmt = (d) => d.toISOString().slice(0, 10);
            const form = btn.closest(".card").querySelector("form");
            const fromInput = form.querySelector("input[name='date_from']");
            const toInput = form.querySelector("input[name='date_to']");
            if (fromInput && toInput) {
                fromInput.value = fmt(start);
                toInput.value = fmt(end);
                form.submit();
            }
        });
    });
});
