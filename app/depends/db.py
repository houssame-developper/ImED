"""Database dependencies for the image-edit application."""

from collections.abc import AsyncGenerator, Generator

from app.config.settings import settings
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import MongoClient


def get_sync_mongo_client() -> MongoClient:
    """Get a synchronous MongoDB client."""
    return MongoClient(settings.mongo_uri)


async def get_async_mongo_client() -> AsyncIOMotorClient:
    """Get an asynchronous MongoDB client."""
    return AsyncIOMotorClient(settings.mongo_uri)


def get_db_sync(client: MongoClient | None = None) -> Generator:
    """Get a synchronous MongoDB database instance."""
    if client is None:
        client = get_sync_mongo_client()
    db = client[settings.mongo_db]
    yield db


async def get_db_async() -> AsyncGenerator:
    """Get an asynchronous MongoDB database instance (one per request)."""
    client = await get_async_mongo_client()
    db = client[settings.mongo_db]
    yield db