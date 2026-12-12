"""Olist seed tests on a tiny made-up dataset.

Each test runs in a transaction that is rolled back, so real loaded data is
left untouched.
"""

from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError

from datadesk.db import create_db_engine
from datadesk.seed import OLIST_FILES, SeedError, load_olist

FIXTURE = {
    "customers": "customer_id,customer_unique_id,customer_zip_code_prefix,customer_city,"
    "customer_state\nc1,u1,01000,sao paulo,SP\n",
    "sellers": "seller_id,seller_zip_code_prefix,seller_city,seller_state\ns1,02000,rio,RJ\n",
    "products": "product_id,product_category_name,product_name_lenght,"
    "product_description_lenght,product_photos_qty,product_weight_g,product_length_cm,"
    'product_height_cm,product_width_cm\np1,"",,,,,,,\n',
    "product_category_name_translation": "﻿product_category_name,"
    "product_category_name_english\nbeleza,beauty\n",
    "geolocation": "geolocation_zip_code_prefix,geolocation_lat,geolocation_lng,"
    "geolocation_city,geolocation_state\n01000,-23.5,-46.6,sao paulo,SP\n",
    "orders": "order_id,customer_id,order_status,order_purchase_timestamp,order_approved_at,"
    "order_delivered_carrier_date,order_delivered_customer_date,order_estimated_delivery_date\n"
    "o1,c1,created,2018-01-01 10:00:00,,,,2018-01-20 00:00:00\n",
    "order_items": "order_id,order_item_id,product_id,seller_id,shipping_limit_date,price,"
    "freight_value\no1,1,p1,s1,2018-01-05 10:00:00,58.90,13.29\n",
    "order_payments": "order_id,payment_sequential,payment_type,payment_installments,"
    "payment_value\no1,1,credit_card,1,72.19\n",
    "order_reviews": "review_id,order_id,review_score,review_comment_title,"
    "review_comment_message,review_creation_date,review_answer_timestamp\n"
    'r1,o1,5,,"good,\nfast",2018-01-21 00:00:00,2018-01-22 00:00:00\n',
}


@pytest.fixture
def conn():
    engine: Engine = create_db_engine()
    try:
        connection = engine.connect()
    except OperationalError:
        pytest.skip("Postgres unreachable — start it with `docker compose up -d`")
    transaction = connection.begin()
    yield connection
    transaction.rollback()
    connection.close()
    engine.dispose()


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    for name, table in OLIST_FILES:
        (tmp_path / name).write_text(FIXTURE[table], encoding="utf-8")
    return tmp_path


def _count(conn: Connection, table: str) -> int:
    return conn.execute(text(f"SELECT count(*) FROM olist.{table}")).scalar_one()


def test_load_then_rerun_is_a_no_op(conn: Connection, data_dir: Path) -> None:
    counts = load_olist(conn, data_dir)
    assert counts == {table: 1 for _, table in OLIST_FILES}
    assert load_olist(conn, data_dir) is None
    assert _count(conn, "orders") == 1
    category = conn.execute(text("SELECT product_category_name FROM olist.products"))
    assert category.scalar_one() is None


def test_changed_file_reloads_without_duplicates(conn: Connection, data_dir: Path) -> None:
    load_olist(conn, data_dir)
    path = data_dir / "olist_sellers_dataset.csv"
    path.write_text(path.read_text() + "s2,03000,recife,PE\n")
    assert load_olist(conn, data_dir) is not None
    assert _count(conn, "sellers") == 2
    assert _count(conn, "orders") == 1


def test_failed_load_keeps_previous_data(conn: Connection, data_dir: Path) -> None:
    load_olist(conn, data_dir)
    path = data_dir / "olist_order_items_dataset.csv"
    path.write_text(path.read_text().replace("o1,1,p1", "no_such_order,1,p1"))
    with pytest.raises(Exception, match="foreign key"), conn.begin_nested():
        load_olist(conn, data_dir)
    assert _count(conn, "order_items") == 1


def test_missing_file_is_reported(conn: Connection, data_dir: Path) -> None:
    (data_dir / "olist_orders_dataset.csv").unlink()
    with pytest.raises(SeedError, match="olist_orders_dataset.csv"):
        load_olist(conn, data_dir)
