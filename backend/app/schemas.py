from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str


class OfferOut(BaseModel):
    supplier: str
    base_price: Decimal
    currency: str
    rate: Decimal
    rate_date: date | None
    price_rub: Decimal
    in_stock: bool
    lead_time_days: int | None


class ProductOut(BaseModel):
    id: int
    model: str
    brand: str
    name: str
    category: str
    best_price_rub: Decimal | None
    offers: list[OfferOut]
    is_analog: bool = False


class SearchOut(BaseModel):
    query: str
    items: list[ProductOut]
    analogs: list[ProductOut]
