"""User repository for database operations."""

from typing import Optional, Dict, Any
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from motor.motor_asyncio import AsyncIOMotorDatabase
from app.config.settings import settings
from app.schemas.user import UserResponse


class UserRepo:
    """Repository for user database operations."""

    def __init__(self, db: AsyncIOMotorDatabase | None = None):
        # pymongo forbids bool(db), so compare with None explicitly.
        self.db = db if db is not None else self._get_default_db()
        self.collection_name = "users"

    def _get_default_db(self) -> AsyncIOMotorDatabase:
        """Get the default database instance from settings."""
        from motor.motor_asyncio import AsyncIOMotorClient
        client = AsyncIOMotorClient(settings.mongo_uri)
        return client[settings.mongo_db]

    async def get_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        """Get a user by email address."""
        collection = self.db[self.collection_name]
        return await collection.find_one({"email": email})

    @staticmethod
    def _to_object_id(user_id: str) -> Optional[ObjectId]:
        """Convert a string user ID to ObjectId; None when the ID is invalid."""
        try:
            return ObjectId(user_id)
        except (InvalidId, TypeError):
            return None

    async def get_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Get a user by its string ID."""
        object_id = self._to_object_id(user_id)
        if object_id is None:
            return None
        collection = self.db[self.collection_name]
        return await collection.find_one({"_id": object_id})

    async def create(self, user_doc: Dict[str, Any]) -> Dict[str, Any]:
        """Create a new user document."""
        from datetime import timezone as tz
        if "created_at" not in user_doc:
            user_doc["created_at"] = datetime.now(tz.utc)
        
        collection = self.db[self.collection_name]
        result = await collection.insert_one(user_doc)
        user_doc["_id"] = result.inserted_id
        return user_doc

    async def update(self, user_id: str, update_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Update a user document."""
        # MongoDB stores _id as ObjectId, so a string filter would never match.
        object_id = self._to_object_id(user_id)
        if object_id is None:
            return None

        from datetime import datetime, timezone
        update_data["updated_at"] = datetime.now(timezone.utc)

        collection = self.db[self.collection_name]
        result = await collection.update_one(
            {"_id": object_id},
            {"$set": update_data}
        )

        # matched_count keeps the response valid even when nothing actually changed.
        if result.matched_count == 0:
            return None

        return await collection.find_one({"_id": object_id})

    async def delete(self, user_id: str) -> bool:
        """Delete a user by ID; True when a document was actually removed."""
        object_id = self._to_object_id(user_id)
        if object_id is None:
            return False

        collection = self.db[self.collection_name]
        result = await collection.delete_one({"_id": object_id})
        return result.deleted_count == 1