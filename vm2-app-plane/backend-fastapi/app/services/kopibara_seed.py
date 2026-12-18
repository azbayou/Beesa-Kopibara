"""Idempotent PostgreSQL JSONB seeder for Kopibara (5 branches x 12 SKUs)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any
from urllib.parse import quote

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# 8 core SKUs whose names & unit prices match .draft/contoh/penjualan_raw.csv verbatim.
CSV_CORE_PRODUCTS: dict[str, int] = {
    "Kopi Arabika 250g": 85000,
    "Kopi Robusta 250g": 65000,
    "Teh Melati 100g": 32000,
    "Cokelat Bubuk 200g": 48000,
    "Gula Aren Cair 500ml": 38000,
    "Susu Oat 1L": 55000,
    "Sirup Vanila 600ml": 62000,
    "Cold Brew Botol 250ml": 28000,
}

CATEGORY_PALETTES: dict[str, tuple[str, str, str]] = {
    "Kopi & Teh": ("#F6F3EC", "#C9CFCB", "#1E3A40"),
    "Bahan Minuman": ("#EFEBE0", "#D9D4C8", "#9E5B24"),
    "Siap Minum": ("#F6F3EC", "#8ABBBF", "#1E3A40"),
    "Alat Seduh": ("#FDFBF7", "#C9CFCB", "#7A7256"),
}

BRANCH_SELLERS: list[dict[str, Any]] = [
    {
        "id": "kopibara-jakarta",
        "prefix": "JKT",
        "name": "Kopibara Jakarta",
        "tagline": "Roastery utama Jakarta — biji spesialti, bahan kedai & alat seduh harian",
        "category": "Kopi & Alat Seduh",
        "kota": "Jakarta",
        "whatsapp_phone": "628111000001",
        "avatar_url": "/kopibara/logo.webp",
        "rating": 4.9,
    },
    {
        "id": "kopibara-bandung",
        "prefix": "BDG",
        "name": "Kopibara Bandung",
        "tagline": "Roastery santai Bandung — stok fresh roast untuk seduhan rumahan & kedai kopi",
        "category": "Kopi & Alat Seduh",
        "kota": "Bandung",
        "whatsapp_phone": "628111000002",
        "avatar_url": "/kopibara/logo.webp",
        "rating": 4.9,
    },
    {
        "id": "kopibara-surabaya",
        "prefix": "SBY",
        "name": "Kopibara Surabaya",
        "tagline": "Hub kopi Jawa Timur — pengiriman cepat kopi siap minum, susu oat & V60",
        "category": "Kopi & Alat Seduh",
        "kota": "Surabaya",
        "whatsapp_phone": "628111000003",
        "avatar_url": "/kopibara/logo.webp",
        "rating": 4.8,
    },
    {
        "id": "kopibara-medan",
        "prefix": "MDN",
        "name": "Kopibara Medan",
        "tagline": "Cabang Sumatera Utara — pilihan biji Gayo, cokelat & sirup barista",
        "category": "Kopi & Alat Seduh",
        "kota": "Medan",
        "whatsapp_phone": "628111000004",
        "avatar_url": "/kopibara/logo.webp",
        "rating": 4.8,
    },
    {
        "id": "kopibara-makassar",
        "prefix": "MKS",
        "name": "Kopibara Makassar",
        "tagline": "Cabang Indonesia Timur — gula aren cair organik, teh melati & alat seduh",
        "category": "Kopi & Alat Seduh",
        "kota": "Makassar",
        "whatsapp_phone": "628111000005",
        "avatar_url": "/kopibara/logo.webp",
        "rating": 4.9,
    },
]

# 12 SKUs per branch: 8 CSV core products + 4 brewing accessories (polymorphic specs JSONB).
PRODUCT_TEMPLATES: list[dict[str, Any]] = [
    {
        "code": "ARB",
        "name": "Kopi Arabika 250g",
        "image_url": "/kopibara/products/kopi-arabika.webp",
        "price": 85000,
        "original_price": 98000,
        "category": "Kopi & Teh",
        "is_core": True,
        "base_stock": 42,
        "base_sold": 165,
        "rating": 4.9,
        "description": "Biji kopi Arabika pilihan dataran tinggi dengan keasaman cerah dan aroma buah beri.",
        "tags": ["kopi", "arabika", "biji kopi", "pantry", "utama"],
        "specs": {
            "origin": "Gayo Aceh",
            "roast": "Medium Light",
            "notes": "Caramel, Citrus, Berry",
            "berat": "250g",
        },
    },
    {
        "code": "ROB",
        "name": "Kopi Robusta 250g",
        "image_url": "/kopibara/products/kopi-robusta.webp",
        "price": 65000,
        "original_price": 75000,
        "category": "Kopi & Teh",
        "is_core": True,
        "base_stock": 48,
        "base_sold": 142,
        "rating": 4.8,
        "description": "Kopi Robusta berbody tebal dan krema pekat, pas untuk kopi susu gula aren maupun tubruk.",
        "tags": ["kopi", "robusta", "es kopi susu", "utama"],
        "specs": {
            "origin": "Lampung Barat",
            "roast": "Medium Dark",
            "notes": "Dark Chocolate, Nutty",
            "berat": "250g",
        },
    },
    {
        "code": "TEH",
        "name": "Teh Melati 100g",
        "image_url": "/kopibara/products/teh-melati.webp",
        "price": 32000,
        "original_price": None,
        "category": "Kopi & Teh",
        "is_core": True,
        "base_stock": 55,
        "base_sold": 120,
        "rating": 4.8,
        "description": "Daun teh pilihan dipadu bunga melati wangi alami untuk seduhan panas atau es teh segar.",
        "tags": ["teh", "melati", "jasmine", "minuman", "utama"],
        "specs": {
            "origin": "Pekalongan",
            "grade": "Whole Leaf A",
            "aroma": "Melati Alami",
            "berat": "100g",
        },
    },
    {
        "code": "COK",
        "name": "Cokelat Bubuk 200g",
        "image_url": "/kopibara/products/cokelat-bubuk.webp",
        "price": 48000,
        "original_price": 55000,
        "category": "Bahan Minuman",
        "is_core": True,
        "base_stock": 38,
        "base_sold": 115,
        "rating": 4.9,
        "description": "Bubuk kakao murni kaya rasa tanpa pemanis tambahan untuk cokelat panas maupun mocha.",
        "tags": ["cokelat", "kakao", "bahan minuman", "utama"],
        "specs": {
            "kadar_kakao": "100% Pure Cocoa",
            "gula": "Tanpa Gula Tambahan",
            "berat": "200g",
        },
    },
    {
        "code": "ARN",
        "name": "Gula Aren Cair 500ml",
        "image_url": "/kopibara/products/gula-aren-cair.webp",
        "price": 38000,
        "original_price": None,
        "category": "Bahan Minuman",
        "is_core": True,
        "base_stock": 60,
        "base_sold": 178,
        "rating": 4.9,
        "description": "Sirup gula aren organik beraroma karamel legit, pasangan wajib es kopi susu kekinian.",
        "tags": ["gula aren", "pemanis", "kopi susu", "bahan minuman", "utama"],
        "specs": {
            "brix": "65° Brix",
            "bahan": "Nira Aren Organik",
            "volume": "500ml",
        },
    },
    {
        "code": "OAT",
        "name": "Susu Oat 1L",
        "image_url": "/kopibara/products/susu-oat.webp",
        "price": 55000,
        "original_price": 62000,
        "category": "Bahan Minuman",
        "is_core": True,
        "base_stock": 36,
        "base_sold": 154,
        "rating": 4.9,
        "description": "Susu gandum barista blend tekstur creamy yang mudah di-steam tanpa menutupi karakter kopi.",
        "tags": ["susu", "oat", "barista", "plant based", "utama"],
        "specs": {
            "varian": "Barista Blend",
            "laktosa": "Bebas Laktosa",
            "volume": "1000ml",
        },
    },
    {
        "code": "SRP",
        "name": "Sirup Vanila 600ml",
        "image_url": "/kopibara/products/sirup-vanila.webp",
        "price": 62000,
        "original_price": 70000,
        "category": "Bahan Minuman",
        "is_core": True,
        "base_stock": 34,
        "base_sold": 96,
        "rating": 4.8,
        "description": "Sirup perisa vanila lembut sekelas kafe untuk racikan vanilla latte, cold foam, dan teh.",
        "tags": ["sirup", "vanila", "latte", "bahan minuman", "utama"],
        "specs": {
            "flavor": "Madagascar Vanilla",
            "takaran": "15ml per saji",
            "volume": "600ml",
        },
    },
    {
        "code": "CLD",
        "name": "Cold Brew Botol 250ml",
        "image_url": "/kopibara/products/cold-brew.webp",
        "price": 28000,
        "original_price": None,
        "category": "Siap Minum",
        "is_core": True,
        "base_stock": 45,
        "base_sold": 190,
        "rating": 4.9,
        "description": "Kopi seduh dingin 14 jam siap teguk dalam botol kaca praktis dengan rasa halus rendah asam.",
        "tags": ["cold brew", "siap minum", "kopi botol", "utama"],
        "specs": {
            "seduh": "Cold Steep 14 Jam",
            "simpan": "Chiller 2-6°C (7 hari)",
            "volume": "250ml",
        },
    },
    {
        "code": "V60",
        "name": "V60 Glass Dripper 02",
        "image_url": "/kopibara/products/v60-dripper.webp",
        "price": 115000,
        "original_price": 135000,
        "category": "Alat Seduh",
        "is_core": False,
        "base_stock": 22,
        "base_sold": 64,
        "rating": 4.9,
        "description": "Corong seduh manual kaca borosilikat bermotif rusuk spiral untuk ekstraksi pour-over seimbang.",
        "tags": ["v60", "dripper", "pour over", "alat seduh"],
        "specs": {
            "material": "Kaca Borosilikat",
            "kapasitas": "1-4 Cup (Size 02)",
            "kompatibel": "Paper Filter 02",
        },
    },
    {
        "code": "FRP",
        "name": "French Press 600ml",
        "image_url": "/kopibara/products/french-press.webp",
        "price": 145000,
        "original_price": 165000,
        "category": "Alat Seduh",
        "is_core": False,
        "base_stock": 18,
        "base_sold": 51,
        "rating": 4.8,
        "description": "Plunger kopi berbingkai baja tahan karat dengan saringan ganda untuk seduhan kopi dan teh.",
        "tags": ["french press", "plunger", "alat seduh"],
        "specs": {
            "material": "Kaca & Stainless 304",
            "kapasitas": "600ml",
            "garansi": "1 Tahun Kopibara Care",
        },
    },
    {
        "code": "FLT",
        "name": "Kertas Filter V60 (100 lbr)",
        "image_url": "/kopibara/products/filter-v60.webp",
        "price": 35000,
        "original_price": None,
        "category": "Alat Seduh",
        "is_core": False,
        "base_stock": 50,
        "base_sold": 88,
        "rating": 4.9,
        "description": "Kertas saring V60 ukuran 02 berpori rapat untuk menghasilkan seduhan bersih bebas ampas.",
        "tags": ["filter", "kertas saring", "v60", "alat seduh"],
        "specs": {
            "ukuran": "Size 02 (1-4 Cup)",
            "warna": "Natural Unbleached",
            "isi": "100 Lembar",
        },
    },
    {
        "code": "TMB",
        "name": "Tumbler Kopibara Insulated 500ml",
        "image_url": "/kopibara/products/tumbler-kopibara.webp",
        "price": 185000,
        "original_price": 210000,
        "category": "Alat Seduh",
        "is_core": False,
        "base_stock": 20,
        "base_sold": 73,
        "rating": 5.0,
        "description": "Tumbler vakum lapis ganda edisi maskot Kapibara bertopper imut, menjaga kopi tetap panas atau dingin seharian.",
        "tags": ["tumbler", "botol", "merch", "alat seduh"],
        "specs": {
            "material": "Stainless Steel 304",
            "tahan_suhu": "Panas 8 Jam / Dingin 16 Jam",
            "warna": "Sage Kapibara",
        },
    },
]

# Surabaya demo scenario: low initial stock triggers Telegram stock_low (<= 5) right after 1 checkout.
SURABAYA_LOW_STOCK_OVERRIDES: dict[str, int] = {
    "SBY-ARB": 4,
    "SBY-CLD": 3,
}


def _svg_data_uri(code: str, name: str, category: str, kota: str) -> str:
    """Build a self-contained Kopibara fallback SVG data-URI when no studio image_url is set."""
    bg_start, bg_end, accent = CATEGORY_PALETTES.get(
        category, ("#F6F3EC", "#C9CFCB", "#1E3A40")
    )
    safe_name = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    safe_cat = category.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="480" height="480" viewBox="0 0 480 480">'
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0%" stop-color="{bg_start}"/><stop offset="100%" stop-color="{bg_end}"/>'
        f"</linearGradient></defs>"
        f'<rect width="480" height="480" fill="url(#g)"/>'
        f'<rect x="28" y="26" width="84" height="28" fill="#1E3A40"/>'
        f'<text x="70" y="45" font-family="sans-serif" font-size="13" font-weight="700" '
        f'fill="#FDFBF7" text-anchor="middle">{code}</text>'
        f'<text x="240" y="232" font-family="serif" font-size="24" font-weight="600" '
        f'fill="#1E3A40" text-anchor="middle">{safe_name}</text>'
        f'<text x="240" y="266" font-family="sans-serif" font-size="14" font-weight="600" '
        f'fill="{accent}" text-anchor="middle">{safe_cat} • Kopibara {kota}</text>'
        f"</svg>"
    )
    return f"data:image/svg+xml;charset=utf-8,{quote(svg)}"


def BUILD_SELLERS() -> list[dict[str, Any]]:
    """Return the 5 official Kopibara branch records aligned 1-to-1 with app.ref_kota."""
    now = datetime.now(timezone.utc)
    return [{**meta, "created_at": now} for meta in BRANCH_SELLERS]


def BUILD_PRODUCTS() -> list[dict[str, Any]]:
    """Return 60 deterministic product listings (5 Kopibara branches x 12 SKUs)."""
    now = datetime.now(timezone.utc)
    products: list[dict[str, Any]] = []
    for branch_idx, seller in enumerate(BRANCH_SELLERS):
        prefix = seller["prefix"]
        kota = seller["kota"]
        for item_idx, tpl in enumerate(PRODUCT_TEMPLATES):
            sku_id = f"{prefix}-{tpl['code']}"
            default_stock = int(tpl["base_stock"]) + ((branch_idx * 3 + item_idx) % 9)
            stock = SURABAYA_LOW_STOCK_OVERRIDES.get(sku_id, default_stock)
            sold_count = int(tpl["base_sold"]) + ((branch_idx * 11 + item_idx * 5) % 45)
            image_url = str(tpl.get("image_url") or "").strip() or _svg_data_uri(
                tpl["code"], tpl["name"], tpl["category"], kota
            )
            products.append(
                {
                    "id": sku_id,
                    "seller_id": seller["id"],
                    "seller_name": seller["name"],
                    "kota": kota,
                    "category": tpl["category"],
                    "is_core": bool(tpl["is_core"]),
                    "name": tpl["name"],
                    "description": tpl["description"],
                    "price": int(tpl["price"]),
                    "original_price": tpl["original_price"],
                    "stock": stock,
                    "image_url": image_url,
                    "tags": list(tpl["tags"]) + [kota.lower()],
                    "specs": dict(tpl["specs"]),
                    "sold_count": sold_count,
                    "rating": float(tpl["rating"]),
                    "is_active": True,
                    "updated_at": now,
                }
            )
    return products


async def seed_kopibara_if_empty(pg_db: AsyncSession) -> dict[str, Any]:
    """Idempotently seed app.shop_sellers and app.shop_products when app.shop_sellers is empty."""
    count_res = await pg_db.execute(text("SELECT COUNT(*) FROM app.shop_sellers"))
    existing_sellers = int(count_res.scalar_one() or 0)
    if existing_sellers > 0:
        prod_res = await pg_db.execute(text("SELECT COUNT(*) FROM app.shop_products"))
        existing_products = int(prod_res.scalar_one() or 0)
        return {
            "seeded": False,
            "sellers": existing_sellers,
            "products": existing_products,
        }

    sellers = BUILD_SELLERS()
    products = BUILD_PRODUCTS()

    try:
        await pg_db.execute(
            text(
                """
                INSERT INTO app.shop_sellers (
                    id, prefix, name, tagline, category, kota,
                    whatsapp_phone, avatar_url, rating, created_at
                )
                VALUES (
                    :id, :prefix, :name, :tagline, :category, :kota,
                    :whatsapp_phone, :avatar_url, :rating, :created_at
                )
                ON CONFLICT (id) DO NOTHING
                """
            ),
            sellers,
        )

        product_rows = [
            {
                **prod,
                "tags": json.dumps(prod["tags"]),
                "specs": json.dumps(prod["specs"]),
            }
            for prod in products
        ]
        await pg_db.execute(
            text(
                """
                INSERT INTO app.shop_products (
                    id, seller_id, seller_name, kota, category, is_core,
                    name, description, price, original_price, stock, image_url,
                    tags, specs, sold_count, rating, is_active, updated_at
                )
                VALUES (
                    :id, :seller_id, :seller_name, :kota, :category, :is_core,
                    :name, :description, :price, :original_price, :stock, :image_url,
                    CAST(:tags AS jsonb), CAST(:specs AS jsonb),
                    :sold_count, :rating, :is_active, :updated_at
                )
                ON CONFLICT (id) DO NOTHING
                """
            ),
            product_rows,
        )
        await pg_db.commit()
    except Exception:
        await pg_db.rollback()
        raise

    logger.info(
        "Kopibara seed completed: sellers=%s, products=%s",
        len(sellers),
        len(products),
    )
    return {
        "seeded": True,
        "sellers": len(sellers),
        "products": len(products),
    }
