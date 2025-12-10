"""JSON Lines usage logger for API platform."""

import asyncio
import json
import os
from collections import deque
from datetime import datetime
from pathlib import Path


class UsageLogger:
    """Async-safe usage logger with file persistence and memory buffer."""

    def __init__(
        self,
        log_path: str = "/app/platform-data/usage.jsonl",
        buffer_size: int = 1000,
    ):
        self.log_path = Path(log_path)
        self.buffer: deque = deque(maxlen=buffer_size)
        self.write_buffer: list = []
        self.node_id = os.environ.get("C4AI_NODE_ID", "unknown")
        self._write_lock = asyncio.Lock()
        self._ensure_log_exists()

    def _ensure_log_exists(self) -> None:
        """Create log file and parent directories if needed."""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.log_path.exists():
            self.log_path.touch()

    def log(
        self,
        user: str,
        endpoint: str,
        method: str,
        status: int,
        duration_ms: float,
    ) -> None:
        """Record a usage entry.

        Args:
            user: User identifier.
            endpoint: API endpoint path.
            method: HTTP method (GET, POST, etc.).
            status: Response status code.
            duration_ms: Request duration in milliseconds.
        """
        entry = {
            "ts": datetime.utcnow().isoformat() + "Z",
            "user": user,
            "endpoint": endpoint,
            "method": method,
            "status": status,
            "ms": round(duration_ms, 2),
            "node": self.node_id,
        }
        self.buffer.append(entry)
        self.write_buffer.append(entry)

    async def flush(self) -> None:
        """Flush buffered entries to disk."""
        if not self.write_buffer:
            return

        async with self._write_lock:
            entries_to_write = self.write_buffer.copy()
            self.write_buffer.clear()

            with open(self.log_path, "a") as f:
                for entry in entries_to_write:
                    f.write(json.dumps(entry) + "\n")

    def get_recent(self, limit: int = 100) -> list:
        """Get recent log entries from memory buffer.

        Args:
            limit: Maximum number of entries to return.

        Returns:
            List of recent log entries.
        """
        entries = list(self.buffer)
        return entries[-limit:] if limit < len(entries) else entries

    def get_stats(self) -> dict:
        """Get aggregated statistics from recent entries."""
        entries = list(self.buffer)
        if not entries:
            return {"total_requests": 0, "endpoints": {}, "users": {}}

        endpoints: dict = {}
        users: dict = {}

        for entry in entries:
            ep = entry["endpoint"]
            user = entry["user"]

            if ep not in endpoints:
                endpoints[ep] = {"count": 0, "total_ms": 0, "errors": 0}
            endpoints[ep]["count"] += 1
            endpoints[ep]["total_ms"] += entry["ms"]
            if entry["status"] >= 400:
                endpoints[ep]["errors"] += 1

            if user not in users:
                users[user] = {"count": 0}
            users[user]["count"] += 1

        # Calculate averages
        for ep_stats in endpoints.values():
            ep_stats["avg_ms"] = round(ep_stats["total_ms"] / ep_stats["count"], 2)
            del ep_stats["total_ms"]

        return {
            "total_requests": len(entries),
            "endpoints": endpoints,
            "users": users,
        }


# Global instance
usage_logger = UsageLogger()
