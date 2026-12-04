"""MongoDB connection, collection helpers, and index management."""

from __future__ import annotations

from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from django.conf import settings
from pymongo import ASCENDING, DESCENDING, MongoClient

_client: MongoClient | None = None


def get_client() -> MongoClient:
    """Return a lazily-initialized singleton MongoClient."""
    global _client
    if _client is None:
        _client = MongoClient(settings.MONGO_URI, serverSelectionTimeoutMS=5000)
    return _client


def get_db():
    """Return the configured MongoDB database instance."""
    return get_client()[settings.MONGO_DB_NAME]


def get_collection(name: str):
    """Return a named MongoDB collection from the configured database."""
    return get_db()[name]


def users_col():
    return get_collection('users')


def farmers_col():
    return get_collection('farmers')


def buyers_col():
    return get_collection('buyers')


def products_col():
    return get_collection('products')


def orders_col():
    return get_collection('orders')


def enquiries_col():
    return get_collection('enquiries')


def parse_object_id(value: Any) -> ObjectId | None:
    """Safely parse a string or ObjectId into an ObjectId, returning None if invalid."""
    if isinstance(value, ObjectId):
        return value
    if not value or not isinstance(value, str):
        return None
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        return None


def serialize_doc(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """Copy a MongoDB document and expose `_id` as string `id` for Django templates."""
    if doc is None:
        return None
    result = dict(doc)
    if '_id' in result:
        result['id'] = str(result['_id'])
    return result


def serialize_docs(docs) -> list[dict[str, Any]]:
    """Serialize an iterable of MongoDB documents for template rendering."""
    return [serialize_doc(doc) for doc in docs if doc is not None]


def ensure_indexes() -> None:
    """Create indexes for all marketplace MongoDB collections."""
    users_col().create_index([('django_user_id', ASCENDING)], unique=True)
    users_col().create_index([('username', ASCENDING)], unique=True)
    users_col().create_index([('email', ASCENDING)])
    users_col().create_index([('role', ASCENDING)])

    farmers_col().create_index([('django_user_id', ASCENDING)], unique=True)
    farmers_col().create_index([('location', ASCENDING)])

    buyers_col().create_index([('django_user_id', ASCENDING)], unique=True)

    products_col().create_index([('farmer_id', ASCENDING)])
    products_col().create_index([('category', ASCENDING), ('status', ASCENDING)])
    products_col().create_index([('quality_grade', ASCENDING)])
    products_col().create_index([('price_per_kg', ASCENDING)])
    products_col().create_index([('created_at', DESCENDING)])

    orders_col().create_index([('buyer_id', ASCENDING), ('created_at', DESCENDING)])
    orders_col().create_index([('farmer_id', ASCENDING), ('created_at', DESCENDING)])
    orders_col().create_index([('product_id', ASCENDING)])
    orders_col().create_index([('status', ASCENDING)])

    enquiries_col().create_index([('buyer_id', ASCENDING), ('created_at', DESCENDING)])
    enquiries_col().create_index([('farmer_id', ASCENDING), ('created_at', DESCENDING)])
    enquiries_col().create_index([('product_id', ASCENDING)])
    enquiries_col().create_index([('status', ASCENDING)])
