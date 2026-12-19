"""Каталог: поиск по модели среди предложений всех поставщиков."""

from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Analog, Offer, Product, User
from app.schemas import OfferOut, ProductOut, SearchOut
from app.search_key import model_key
from app.security import current_user

router = APIRouter(prefix="/api/catalog", tags=["catalog"])
MAX_RESULTS = 50


def price_rub(offer: Offer) -> Decimal:
    rate = Decimal("1") if offer.supplier.currency == "RUB" else offer.supplier.rate
    return (offer.base_price * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def to_out(product: Product, in_stock_only: bool, is_analog: bool = False) -> ProductOut:
    offers = [o for o in product.offers if o.in_stock or not in_stock_only]
    rows = sorted(
        (OfferOut(supplier=o.supplier.name, base_price=o.base_price, currency=o.supplier.currency,
                  rate=o.supplier.rate, rate_date=o.supplier.rate_date, price_rub=price_rub(o),
                  in_stock=o.in_stock, lead_time_days=o.lead_time_days) for o in offers),
        key=lambda r: r.price_rub,
    )
    return ProductOut(id=product.id, model=product.model, brand=product.brand, name=product.name,
                      category=product.category, best_price_rub=rows[0].price_rub if rows else None,
                      offers=rows, is_analog=is_analog)


def _load():
    return selectinload(Product.offers).selectinload(Offer.supplier)


@router.get("/search", response_model=SearchOut)
def search(
    q: str = Query("", max_length=120, description="Модель или часть названия"),
    in_stock: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
) -> SearchOut:
    text = q.strip()
    key = model_key(text)
    if not key:
        return SearchOut(query=q, items=[], analogs=[])

    conds = [Product.model_key.contains(key, autoescape=True)]
    if len(text) >= 3:
        conds.append(Product.name.icontains(text, autoescape=True))
    products = db.scalars(select(Product).where(or_(*conds)).options(_load()).limit(MAX_RESULTS)).all()
    # Точное совпадение модели — первым, дальше те, что начинаются с запроса, потом по модели.
    products = sorted(products, key=lambda p: (p.model_key != key, not p.model_key.startswith(key), p.model))

    found_ids = {p.id for p in products}
    analog_ids: set[int] = set()
    if found_ids:
        for a, b in db.execute(select(Analog.product_id, Analog.analog_id).where(
                or_(Analog.product_id.in_(found_ids), Analog.analog_id.in_(found_ids)))):
            analog_ids.update({a, b})
    analog_ids -= found_ids
    analogs = db.scalars(select(Product).where(Product.id.in_(analog_ids)).options(_load())).all() if analog_ids else []

    return SearchOut(
        query=q,
        items=[to_out(p, in_stock) for p in products],
        analogs=[to_out(p, in_stock, is_analog=True) for p in sorted(analogs, key=lambda p: p.model)],
    )
