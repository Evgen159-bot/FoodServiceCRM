import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api, type Product, type SearchResult } from "../api";
import { currencySymbol, formatNum, formatRub, leadTime } from "../format";
import { Icon } from "../icons";

function useDebounced<T>(value: T, ms: number) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

function ProductCard({ p }: { p: Product }) {
  return (
    <section className="card product">
      <div className="product-head">
        <div>
          <h3>{p.name}</h3>
          <span className="muted small">
            Модель {p.model}
            {p.category && ` · ${p.category}`}
          </span>
        </div>
        {p.is_analog && <span className="chip chip-info">Аналог</span>}
        {p.best_price_rub && (
          <div className="best">
            <span className="muted small">от</span> <strong>{formatRub(p.best_price_rub)}</strong>
          </div>
        )}
      </div>
      {p.offers.length === 0 ? (
        <p className="muted small pad-x">Нет предложений с выбранным фильтром.</p>
      ) : (
        <div className="table-wrap">
          <table className="t">
            <thead>
              <tr>
                <th scope="col" style={{ width: "34%" }}>Поставщик</th>
                <th scope="col" style={{ width: "22%" }} className="num">Цена, ₽</th>
                <th scope="col" style={{ width: "22%" }}>В валюте поставщика</th>
                <th scope="col" style={{ width: "12%" }}>Наличие</th>
                <th scope="col" style={{ width: "10%" }}>Срок</th>
              </tr>
            </thead>
            <tbody>
              {p.offers.map((o) => (
                <tr key={o.supplier}>
                  <td>{o.supplier}</td>
                  <td className="num strong">{formatRub(o.price_rub)}</td>
                  <td className="muted small">
                    {o.currency === "RUB"
                      ? "рублёвый прайс"
                      : `${formatNum(o.base_price)} ${currencySymbol(o.currency)} · курс ${formatNum(o.rate)}`}
                  </td>
                  <td>
                    <span className={`chip ${o.in_stock ? "chip-ok" : "chip-warn"}`}>
                      {o.in_stock ? "В наличии" : "Под заказ"}
                    </span>
                  </td>
                  <td>{leadTime(o.lead_time_days)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function Catalog() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [inStock, setInStock] = useState(params.get("in_stock") === "1");
  const query = useDebounced(q.trim(), 300);
  const [data, setData] = useState<SearchResult | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const next = new URLSearchParams();
    if (query) next.set("q", query);
    if (inStock) next.set("in_stock", "1");
    setParams(next, { replace: true });

    if (!query) {
      setData(null);
      return;
    }
    const ctrl = new AbortController();
    setLoading(true);
    setError("");
    const qs = new URLSearchParams({ q: query, in_stock: String(inStock) });
    api<SearchResult>(`/api/catalog/search?${qs}`, { signal: ctrl.signal })
      .then(setData)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [query, inStock, setParams]);

  const count = data ? data.items.length : 0;

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Каталог и цены</h1>
          <p className="muted">Единый поиск по прайсам всех поставщиков, цены уже пересчитаны в рубли</p>
        </div>
      </header>

      <div className="toolbar">
        <label className="search-box">
          <Icon name="search" size={20} />
          <span className="sr-only">Модель или название</span>
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="Введите модель: CM107-S, ПКА 10-1/1ПМ, Ф-60" />
        </label>
        <label className="check">
          <input type="checkbox" checked={inStock} onChange={(e) => setInStock(e.target.checked)} />
          Только в наличии
        </label>
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {!query && <p className="muted">Начните вводить модель. Регистр, пробелы, дефисы и русские буквы вместо латинских не мешают.</p>}
      {query && data && !loading && (
        <p className="muted small" aria-live="polite">Найдено моделей: {count}</p>
      )}
      {loading && <p className="muted small">Ищем…</p>}
      {query && data && count === 0 && !loading && (
        <section className="card pad">Ничего не нашли. Попробуйте часть модели, например «107» или «ПКА».</section>
      )}

      {data?.items.map((p) => <ProductCard key={p.id} p={p} />)}
      {data && data.analogs.length > 0 && (
        <>
          <h2 className="section-title">Аналоги</h2>
          {data.analogs.map((p) => <ProductCard key={p.id} p={p} />)}
        </>
      )}
    </>
  );
}
