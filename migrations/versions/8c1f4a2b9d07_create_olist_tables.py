"""create olist tables

A faithful copy of the nine Olist CSVs: same column names (including the
source's "lenght" typo), no cleaning. A constraint is declared only where the
source data satisfies it.

Revision ID: 8c1f4a2b9d07
Revises: 5db0a11de417
Create Date: 2026-12-12

"""

from collections.abc import Sequence

from alembic import op

revision: str = "8c1f4a2b9d07"
down_revision: str | Sequence[str] | None = "5db0a11de417"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Order matters: a table must exist before another can point to it.
TABLES = (
    """
    CREATE TABLE olist.customers (
        customer_id              text PRIMARY KEY,
        customer_unique_id       text NOT NULL,
        customer_zip_code_prefix text NOT NULL,
        customer_city            text NOT NULL,
        customer_state           text NOT NULL
    )
    """,
    """
    CREATE TABLE olist.sellers (
        seller_id              text PRIMARY KEY,
        seller_zip_code_prefix text NOT NULL,
        seller_city            text NOT NULL,
        seller_state           text NOT NULL
    )
    """,
    """
    CREATE TABLE olist.products (
        product_id                 text PRIMARY KEY,
        product_category_name      text,
        product_name_lenght        integer,
        product_description_lenght integer,
        product_photos_qty         integer,
        product_weight_g           integer,
        product_length_cm          integer,
        product_height_cm          integer,
        product_width_cm           integer
    )
    """,
    """
    CREATE TABLE olist.product_category_name_translation (
        product_category_name         text PRIMARY KEY,
        product_category_name_english text NOT NULL
    )
    """,
    """
    CREATE TABLE olist.geolocation (
        geolocation_zip_code_prefix text NOT NULL,
        geolocation_lat             double precision NOT NULL,
        geolocation_lng             double precision NOT NULL,
        geolocation_city            text NOT NULL,
        geolocation_state           text NOT NULL
    )
    """,
    """
    CREATE TABLE olist.orders (
        order_id                      text PRIMARY KEY,
        customer_id                   text NOT NULL REFERENCES olist.customers,
        order_status                  text NOT NULL,
        order_purchase_timestamp      timestamp NOT NULL,
        order_approved_at             timestamp,
        order_delivered_carrier_date  timestamp,
        order_delivered_customer_date timestamp,
        order_estimated_delivery_date timestamp NOT NULL
    )
    """,
    """
    CREATE TABLE olist.order_items (
        order_id            text NOT NULL REFERENCES olist.orders,
        order_item_id       integer NOT NULL,
        product_id          text NOT NULL REFERENCES olist.products,
        seller_id           text NOT NULL REFERENCES olist.sellers,
        shipping_limit_date timestamp NOT NULL,
        price               numeric(12, 2) NOT NULL,
        freight_value       numeric(12, 2) NOT NULL,
        PRIMARY KEY (order_id, order_item_id)
    )
    """,
    """
    CREATE TABLE olist.order_payments (
        order_id             text NOT NULL REFERENCES olist.orders,
        payment_sequential   integer NOT NULL,
        payment_type         text NOT NULL,
        payment_installments integer NOT NULL,
        payment_value        numeric(12, 2) NOT NULL,
        PRIMARY KEY (order_id, payment_sequential)
    )
    """,
    """
    CREATE TABLE olist.order_reviews (
        review_id               text NOT NULL,
        order_id                text NOT NULL REFERENCES olist.orders,
        review_score            integer NOT NULL,
        review_comment_title    text,
        review_comment_message  text,
        review_creation_date    timestamp NOT NULL,
        review_answer_timestamp timestamp NOT NULL,
        PRIMARY KEY (review_id, order_id)
    )
    """,
)


def upgrade() -> None:
    """Create the olist schema (a folder for business data) and its tables."""
    op.execute("CREATE SCHEMA olist")
    for statement in TABLES:
        op.execute(statement)


def downgrade() -> None:
    """Drop every Olist table. The data can be reloaded from the CSVs."""
    op.execute("DROP SCHEMA olist CASCADE")
