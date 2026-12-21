"""Image metadata repository (MongoDB `images` collection)."""

from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from motor.motor_asyncio import AsyncIOMotorDatabase

COLLECTION = "images"


class ImageRepo:
    """Persistence for image metadata, ownership, sharing and expiry."""

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.db = db
        self.collection = db[COLLECTION]

    async def ensure_indexes(self) -> None:
        """Create the indexes used by ownership, sharing and expiry queries."""
        await self.collection.create_index("owner_id")
        await self.collection.create_index("shared_with.user_id")
        await self.collection.create_index("expires_at")

    @staticmethod
    def to_object_id(image_id: str | ObjectId) -> ObjectId | None:
        """Convert a string id to ObjectId; None when the id is invalid."""
        if isinstance(image_id, ObjectId):
            return image_id
        try:
            return ObjectId(image_id)
        except (InvalidId, TypeError):
            return None

    async def create(self, doc: dict[str, Any]) -> dict[str, Any]:
        """Insert image metadata and return it with its new `_id`."""
        doc.setdefault("status", "pending")
        doc.setdefault("encrypted", False)
        doc.setdefault("shared_with", [])
        doc.setdefault("created_at", datetime.now(UTC))
        doc.setdefault("updated_at", None)
        result = await self.collection.insert_one(doc)
        doc["_id"] = result.inserted_id
        return doc

    async def get_by_id(self, image_id: str | ObjectId) -> dict[str, Any] | None:
        """Get image metadata by id."""
        object_id = self.to_object_id(image_id)
        if object_id is None:
            return None
        return await self.collection.find_one({"_id": object_id})

    async def list_by_owner(self, owner_id: str) -> list[dict[str, Any]]:
        """List an owner's images, newest first."""
        cursor = self.collection.find({"owner_id": owner_id}).sort("created_at", -1)
        return await cursor.to_list(length=None)

    async def list_for_user(self, user_id: str) -> list[dict[str, Any]]:
        """List owned images plus images shared with the user, newest first."""
        cursor = (
            self.collection.find(
                {"$or": [{"owner_id": user_id}, {"shared_with.user_id": user_id}]}
            ).sort("created_at", -1)
        )
        return await cursor.to_list(length=None)

    async def update_status(
        self, image_id: str | ObjectId, status: str, error: str | None = None
    ) -> bool:
        """Update the processing status; True when the image exists."""
        object_id = self.to_object_id(image_id)
        if object_id is None:
            return False
        fields: dict[str, Any] = {"status": status, "updated_at": datetime.now(UTC)}
        if error is not None:
            fields["error"] = error
        result = await self.collection.update_one({"_id": object_id}, {"$set": fields})
        return result.matched_count == 1

    async def set_encrypted(self, image_id: str | ObjectId, encrypted: bool) -> bool:
        """Set the `encrypted` flag; True when the image exists."""
        object_id = self.to_object_id(image_id)
        if object_id is None:
            return False
        result = await self.collection.update_one(
            {"_id": object_id},
            {"$set": {"encrypted": encrypted, "updated_at": datetime.now(UTC)}},
        )
        return result.matched_count == 1

    async def grant_access(
        self,
        image_id: str | ObjectId,
        owner_id: str,
        user_id: str,
        expires_at: datetime | None = None,
    ) -> bool:
        """Grant `user_id` access; only the owner can grant. False if no match."""
        object_id = self.to_object_id(image_id)
        if object_id is None:
            return False
        query = {"_id": object_id, "owner_id": owner_id}
        share = {
            "user_id": user_id,
            "granted_at": datetime.now(UTC),
            "expires_at": expires_at,
        }
        # Single atomic update: drop any old entry for this user, then append the fresh one.
        result = await self.collection.update_one(
            query,
            [
                {
                    "$set": {
                        "shared_with": {
                            "$concatArrays": [
                                {
                                    "$filter": {
                                        "input": {"$ifNull": ["$shared_with", []]},
                                        "as": "share",
                                        "cond": {"$ne": ["$$share.user_id", user_id]},
                                    }
                                },
                                [share],
                            ]
                        }
                    }
                }
            ],
        )
        return result.matched_count == 1

    async def revoke_access(
        self, image_id: str | ObjectId, owner_id: str, user_id: str
    ) -> bool:
        """Remove a granted share; False when there was nothing to revoke."""
        object_id = self.to_object_id(image_id)
        if object_id is None:
            return False
        result = await self.collection.update_one(
            {"_id": object_id, "owner_id": owner_id},
            {"$pull": {"shared_with": {"user_id": user_id}}},
        )
        return result.modified_count == 1

    async def list_expired(
        self, now: datetime | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Return images whose `expires_at` has passed (oldest first)."""
        now = now or datetime.now(UTC)
        cursor = (
            self.collection.find({"expires_at": {"$lte": now}})
            .sort("expires_at", 1)
            .limit(limit)
        )
        return await cursor.to_list(length=limit)

    async def delete(self, image_id: str | ObjectId) -> bool:
        """Delete image metadata; True when a document was removed."""
        object_id = self.to_object_id(image_id)
        if object_id is None:
            return False
        result = await self.collection.delete_one({"_id": object_id})
        return result.deleted_count == 1
