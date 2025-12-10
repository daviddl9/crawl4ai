"""File-based credit storage for API platform."""

import fcntl
import json
from pathlib import Path
from typing import Optional

from pydantic import BaseModel


class UserData(BaseModel):
    """User data stored in the credit store."""

    token: str
    credits_remaining: int


class Store(BaseModel):
    """Root store model mapping user IDs to their data."""

    users: dict[str, UserData] = {}


class CreditStore:
    """Thread-safe file-based credit store using file locking."""

    def __init__(self, store_path: str = "/app/platform-data/users.json"):
        self.store_path = Path(store_path)
        self._ensure_store_exists()

    def _ensure_store_exists(self) -> None:
        """Create store file if it doesn't exist."""
        if not self.store_path.exists():
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            self._write_store(Store())

    def _read_store(self) -> Store:
        """Read store with shared lock."""
        with open(self.store_path, "r") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            try:
                data = json.load(f)
                return Store(users=data)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def _write_store(self, store: Store) -> None:
        """Write store with exclusive lock."""
        with open(self.store_path, "w") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                json.dump(store.users, f, indent=2, default=lambda o: o.model_dump())
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def get_user_by_token(self, token: str) -> Optional[tuple[str, UserData]]:
        """Look up user by token.

        Returns:
            Tuple of (user_id, user_data) if found, None otherwise.
        """
        store = self._read_store()
        for user_id, user_data in store.users.items():
            if user_data.token == token:
                return (user_id, user_data)
        return None

    def deduct_credits(self, user_id: str, amount: int = 1) -> int:
        """Deduct credits from user account.

        Args:
            user_id: The user identifier.
            amount: Number of credits to deduct.

        Returns:
            Remaining credits after deduction.

        Raises:
            ValueError: If user not found or insufficient credits.
        """
        store = self._read_store()
        if user_id not in store.users:
            raise ValueError(f"User {user_id} not found")

        current = store.users[user_id].credits_remaining
        if current < amount:
            raise ValueError("Insufficient credits")

        store.users[user_id].credits_remaining = current - amount
        self._write_store(store)
        return store.users[user_id].credits_remaining

    def get_credits(self, user_id: str) -> int:
        """Get current credit balance for user."""
        store = self._read_store()
        user = store.users.get(user_id)
        return user.credits_remaining if user else 0

    def add_credits(self, user_id: str, amount: int) -> int:
        """Add credits to user account.

        Returns:
            New credit balance.

        Raises:
            ValueError: If user not found.
        """
        store = self._read_store()
        if user_id not in store.users:
            raise ValueError(f"User {user_id} not found")

        store.users[user_id].credits_remaining += amount
        self._write_store(store)
        return store.users[user_id].credits_remaining
