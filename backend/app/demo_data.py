"""Deterministic demo commerce dataset used by the seeded workspace.

The dataset is synthetic: no real customer data is present.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Bump when the generated schema changes, so an existing sandbox is rebuilt instead of
# silently keeping an old shape.
DEMO_DATA_VERSION = 2

COUNTRIES = ["United Kingdom", "Germany", "France", "Netherlands", "Spain", "Ireland"]
SEGMENTS = ["consumer", "small_business", "enterprise"]
CHANNELS = ["web", "mobile_app", "marketplace", "retail"]
CATEGORIES = ["Outdoor", "Home", "Electronics", "Apparel", "Fitness"]
PRODUCT_NAMES = {
    "Outdoor": ["Trail Jacket", "Camp Stove", "Hiking Poles", "Dry Bag", "Head Torch"],
    "Home": ["Linen Duvet", "Ceramic Mug Set", "Oak Side Table", "Wool Throw", "Desk Lamp"],
    "Electronics": ["Wireless Earbuds", "USB-C Hub", "Portable SSD", "Smart Speaker", "E-Reader"],
    "Apparel": ["Merino Base Layer", "Rain Shell", "Everyday Tee", "Canvas Belt", "Wool Socks"],
    "Fitness": ["Yoga Mat", "Kettlebell 12kg", "Resistance Bands", "Foam Roller", "Water Bottle"],
}
FIRST_NAMES = [
    "Ada",
    "Milo",
    "Bea",
    "Nadia",
    "Owen",
    "Priya",
    "Lars",
    "Sofia",
    "Kenji",
    "Ruth",
    "Hugo",
    "Amara",
    "Ines",
    "Tomas",
    "Leah",
    "Mateo",
    "Yara",
    "Felix",
    "Zara",
    "Noah",
]
LAST_NAMES = [
    "Okafor",
    "Lindqvist",
    "Moreau",
    "Silva",
    "Novak",
    "Haddad",
    "Nakamura",
    "Ortiz",
    "Kowalski",
    "Byrne",
    "Rossi",
    "Andersen",
    "Fischer",
    "Duarte",
    "Khan",
    "Weber",
]

SCHEMA = """
CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT,
    country TEXT NOT NULL,
    segment TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price REAL NOT NULL
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    status TEXT NOT NULL,
    ordered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    channel TEXT NOT NULL,
    currency TEXT NOT NULL
);
CREATE TABLE order_items (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    discount_amount REAL NOT NULL
);
CREATE TABLE refunds (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    amount REAL NOT NULL,
    refunded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE staff (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    role TEXT NOT NULL,
    salary REAL NOT NULL
);
CREATE VIEW order_revenue AS
SELECT o.id AS order_id,
       o.customer_id AS customer_id,
       o.status AS status,
       o.ordered_at AS ordered_at,
       o.channel AS channel,
       SUM(oi.quantity * oi.unit_price - oi.discount_amount) AS gross_amount,
       COALESCE((SELECT SUM(r.amount) FROM refunds r WHERE r.order_id = o.id), 0) AS refund_amount
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
GROUP BY o.id;
"""


def build_demo_database(path: Path, now: datetime | None = None, seed: int = 20261224) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    rng = random.Random(seed)
    now = now or datetime.now(UTC)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        customers = []
        for customer_id in range(1, 401):
            first = rng.choice(FIRST_NAMES)
            last = rng.choice(LAST_NAMES)
            customers.append(
                (
                    customer_id,
                    f"{first} {last}",
                    f"{first.lower()}.{last.lower()}{customer_id}@example.com",
                    rng.choice(COUNTRIES),
                    rng.choice(SEGMENTS),
                    (now - timedelta(days=rng.randint(30, 900))).isoformat(),
                )
            )
        conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", customers)

        products = []
        product_id = 1
        for category in CATEGORIES:
            for name in PRODUCT_NAMES[category]:
                products.append((product_id, name, category, round(rng.uniform(9, 320), 2)))
                product_id += 1
        conn.executemany("INSERT INTO products VALUES (?,?,?,?)", products)

        orders, items, refunds = [], [], []
        item_id = 1
        refund_id = 1
        for order_id in range(1, 2401):
            days_ago = int((order_id / 2401) ** 1.6 * 179)
            ordered_at = now - timedelta(days=179 - days_ago, hours=rng.randint(0, 23))
            roll = rng.random()
            if roll < 0.78:
                status = "completed"
            elif roll < 0.86:
                status = "cancelled"
            elif roll < 0.94:
                status = "refunded"
            else:
                status = "pending"
            orders.append(
                (
                    order_id,
                    rng.randint(1, 400),
                    status,
                    ordered_at.isoformat(),
                    rng.choice(CHANNELS),
                    "GBP",
                )
            )
            order_total = 0.0
            for _ in range(rng.randint(1, 4)):
                product = products[rng.randrange(len(products))]
                quantity = rng.randint(1, 3)
                discount = round(product[3] * quantity * rng.choice([0, 0, 0.05, 0.1, 0.15]), 2)
                items.append((item_id, order_id, product[0], quantity, product[3], discount))
                item_id += 1
                order_total += product[3] * quantity - discount
            if status == "refunded" or (status == "completed" and rng.random() < 0.04):
                refunds.append(
                    (
                        refund_id,
                        order_id,
                        round(order_total * rng.uniform(0.3, 1.0), 2),
                        (ordered_at + timedelta(days=rng.randint(1, 21))).isoformat(),
                    )
                )
                refund_id += 1

        conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?)", orders)
        conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?,?)", items)
        conn.executemany("INSERT INTO refunds VALUES (?,?,?,?)", refunds)
        conn.executemany(
            "INSERT INTO staff VALUES (?,?,?,?,?)",
            [
                (
                    index + 1,
                    f"{name} {rng.choice(LAST_NAMES)}",
                    f"staff{index + 1}@example.com",
                    rng.choice(["analyst", "support", "engineer"]),
                    round(rng.uniform(32_000, 96_000), 2),
                )
                for index, name in enumerate(FIRST_NAMES)
            ],
        )
        conn.execute(f"PRAGMA user_version = {DEMO_DATA_VERSION}")
        conn.commit()
    finally:
        conn.close()


def demo_data_version(path: Path) -> int:
    """Read the generator version stamped into an existing demo database (0 when unknown)."""
    path = Path(path)
    if not path.exists():
        return 0
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return 0
    try:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])
    except sqlite3.Error:
        return 0
    finally:
        conn.close()
