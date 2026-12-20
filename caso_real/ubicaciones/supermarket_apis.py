"""Data types for the supermarket APIs and their direct responses.

Only dataclasses and enumerations (no requests, no parsing yet).
The Vtex* classes mirror the JSON that Chedraui returns (VTEX platform):
    [Product] -> items: [Item] -> sellers: [Seller] -> commertialOffer: Offer
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class TypeResponse(str, Enum):
    """What kind of answer the API gives."""
    JSON_VTEX = "json_vtex"     # Chedraui
    HTML = "html"               # Soriana, Walmart, Bodega Aurrera
    UNKNOWN = "unknown"


class ResponseStatus(str, Enum):
    """How a request to one API ended."""
    OK = "ok"
    NOT_JSON = "not_json"               # answered with a web page
    UNKNOWN_FORMAT = "unknown_format"   # JSON, but not a shape we know
    HTTP_ERROR = "http_error"           # 403, 404, 500...
    NETWORK_ERROR = "network_error"     # timeout, no connection


class MeasurementUnit(str, Enum):
    """VTEX 'measurementUnit' values."""
    UNIT = "un"
    KG = "kg"
    G = "g"
    L = "l"
    ML = "ml"


@dataclass
class SupermarketApi:
    """One entry of supermarket_apis.json."""
    name: str                   # "supermercado"
    api: str                    # URL with {ingrediente}
    typeResponse: TypeResponse = TypeResponse.UNKNOWN


@dataclass
class VtexOffer:
    """items[].sellers[].commertialOffer"""
    price: float                        # Price (MXN)
    list_price: float                   # ListPrice, before discount
    price_without_discount: float       # PriceWithoutDiscount
    available_quantity: int             # AvailableQuantity
    is_available: bool                  # IsAvailable
    price_valid_until: str | None = None  # PriceValidUntil (ISO date)


@dataclass
class VtexSeller:
    """items[].sellers[]"""
    seller_id: str
    seller_name: str
    seller_default: bool
    offer: VtexOffer


@dataclass
class VtexItem:
    """items[]: one presentation (SKU) of the product."""
    item_id: str
    name: str
    ean: str                            # barcode
    measurement_unit: MeasurementUnit   # "un" = piece, "kg" = sold by weight
    unit_multiplier: float              # step: 0.25 with kg = sold in 250 g steps
    sellers: list[VtexSeller] = field(default_factory=list)


@dataclass
class VtexProduct:
    """One element of the response list."""
    product_id: str
    product_name: str
    brand: str
    link: str
    categories: list[str] = field(default_factory=list)
    items: list[VtexItem] = field(default_factory=list)


@dataclass
class ApiResponse:
    """Result of asking one supermarket for one ingredient."""
    supermarket: SupermarketApi
    ingredient: str
    status: ResponseStatus
    http_status: int | None = None
    content_type: str = ""
    message: str = ""
    products: list[VtexProduct] = field(default_factory=list)
