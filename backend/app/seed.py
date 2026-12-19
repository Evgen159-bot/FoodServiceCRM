"""Начальные данные.

    python -m app.seed --admin   создать администратора из ADMIN_EMAIL / ADMIN_PASSWORD
    python -m app.seed --demo    добавить демо-каталог (3 поставщика, несколько моделей)

Повторный запуск ничего не дублирует.
"""

import argparse
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Analog, Offer, Product, Supplier, User
from app.search_key import model_key
from app.security import hash_password

DEMO_SUPPLIERS = [
    ("Росхолод", "USD", "90.32"),
    ("ГРК «Смирновъ»", "RUB", "1"),
    ("Современное проф. оборудование", "EUR", "97.94"),
]
# модель, бренд, название, категория, {поставщик: (цена в валюте поставщика, в наличии, срок дней)}
DEMO_PRODUCTS = [
    ("CM107-S", "POLAIR", "Шкаф холодильный POLAIR CM107-S", "Холодильные шкафы",
     {"Росхолод": ("1090", True, 2), "ГРК «Смирновъ»": ("101200", True, 3),
      "Современное проф. оборудование": ("1020", False, 10)}),
    ("CV107-S", "POLAIR", "Шкаф холодильный POLAIR CV107-S", "Холодильные шкафы",
     {"Росхолод": ("1155", True, 2)}),
    ("ШХ-0,7", "Марихолодмаш", "Шкаф холодильный Марихолодмаш ШХ-0,7", "Холодильные шкафы",
     {"ГРК «Смирновъ»": ("76900", True, 3)}),
    ("ПКА 10-1/1ПМ", "Abat", "Пароконвектомат Abat ПКА 10-1/1ПМ", "Пароконвектоматы",
     {"Росхолод": ("4570", True, 3), "ГРК «Смирновъ»": ("418000", True, 4)}),
    ("ПКА 6-1/1ПМ", "Abat", "Пароконвектомат Abat ПКА 6-1/1ПМ", "Пароконвектоматы",
     {"ГРК «Смирновъ»": ("318500", True, 4)}),
    ("Ф-60", "", "Тестомес Ф-60", "Тестомесы",
     {"Современное проф. оборудование": ("2200", False, 14)}),
]
DEMO_ANALOGS = [("CM107-S", "CV107-S"), ("CM107-S", "ШХ-0,7")]


def seed_admin(db: Session) -> None:
    s = get_settings()
    if db.scalar(select(User).where(User.email == s.admin_email)):
        print(f"Администратор {s.admin_email} уже есть")
        return
    if s.admin_password in ("", "change-me"):
        raise SystemExit("Задайте ADMIN_PASSWORD в backend/.env")
    db.add(User(email=s.admin_email, full_name="Администратор", role="admin",
                password_hash=hash_password(s.admin_password)))
    db.commit()
    print(f"Создан администратор {s.admin_email}")


def seed_demo(db: Session) -> None:
    suppliers = {}
    for name, cur, rate in DEMO_SUPPLIERS:
        sup = db.scalar(select(Supplier).where(Supplier.name == name))
        if sup is None:
            sup = Supplier(name=name, currency=cur, rate=Decimal(rate), rate_date=date.today())
            db.add(sup)
        suppliers[name] = sup
    db.flush()

    products = {}
    for model, brand, name, cat, offers in DEMO_PRODUCTS:
        key = model_key(model)
        p = db.scalar(select(Product).where(Product.model_key == key))
        if p is None:
            p = Product(model=model, model_key=key, brand=brand, name=name, category=cat)
            db.add(p)
            db.flush()
            for sup_name, (price, stock, days) in offers.items():
                db.add(Offer(product_id=p.id, supplier_id=suppliers[sup_name].id,
                             base_price=Decimal(price), in_stock=stock, lead_time_days=days))
        products[model] = p
    db.flush()

    for a, b in DEMO_ANALOGS:
        pa, pb = products[a], products[b]
        exists = db.scalar(select(Analog).where(Analog.product_id == pa.id, Analog.analog_id == pb.id))
        if not exists:
            db.add(Analog(product_id=pa.id, analog_id=pb.id))
    db.commit()
    print(f"Демо-каталог: {len(DEMO_SUPPLIERS)} поставщика, {len(DEMO_PRODUCTS)} моделей")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--admin", action="store_true")
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()
    if not (args.admin or args.demo):
        ap.print_help()
        return
    with SessionLocal() as db:
        if args.admin:
            seed_admin(db)
        if args.demo:
            seed_demo(db)


if __name__ == "__main__":
    main()
