# Crawl4AI API Platform - Technical Design

## 1. Executive Summary

This document describes the technical design for a minimal API platform infrastructure that demonstrates multi-node deployment, authentication with credit-based metering, and usage logging for Crawl4AI.

**Scope**: Educational/exploratory implementation to understand API lifecycle and resource accounting.

**Goals**:
- Run 3 C4AI Docker nodes behind a load balancer
- Implement simple token-based auth with credit deduction
- Log usage with node attribution

---

## 2. System Architecture

### 2.1 High-Level Overview

```
                              ┌─────────────────────┐
                              │      Clients        │
                              └──────────┬──────────┘
                                         │
                                         ▼
                              ┌─────────────────────┐
                              │   nginx (LB)        │
                              │   Port 8080         │
                              │   Round-Robin       │
                              └──────────┬──────────┘
                                         │
              ┌──────────────────────────┼──────────────────────────┐
              │                          │                          │
              ▼                          ▼                          ▼
    ┌─────────────────┐        ┌─────────────────┐        ┌─────────────────┐
    │    c4ai-01      │        │    c4ai-02      │        │    c4ai-03      │
    │    Port 11235   │        │    Port 11236   │        │    Port 11237   │
    │                 │        │                 │        │                 │
    │  ┌───────────┐  │        │  ┌───────────┐  │        │  ┌───────────┐  │
    │  │ FastAPI   │  │        │  │ FastAPI   │  │        │  │ FastAPI   │  │
    │  │ + Redis   │  │        │  │ + Redis   │  │        │  │ + Redis   │  │
    │  │ + Browser │  │        │  │ + Browser │  │        │  │ + Browser │  │
    │  │   Pool    │  │        │  │   Pool    │  │        │  │   Pool    │  │
    │  └───────────┘  │        │  └───────────┘  │        │  └───────────┘  │
    └────────┬────────┘        └────────┬────────┘        └────────┬────────┘
             │                          │                          │
             └──────────────────────────┼──────────────────────────┘
                                        │
                                        ▼
                              ┌─────────────────────┐
                              │   Shared Volume     │
                              │                     │
                              │  • users.json       │
                              │  • usage.jsonl      │
                              └─────────────────────┘
```

### 2.2 Component Responsibilities

| Component | Responsibility |
|-----------|---------------|
| **nginx** | Load balancing, request routing, health checks |
| **c4ai-01/02/03** | Web crawling, content extraction, API serving |
| **Credit Store** | Token validation, credit tracking, deduction |
| **Usage Logger** | Request timing, node attribution, audit trail |
| **Shared Volume** | Persistent storage for auth data and logs |

---

## 3. Task A: Multi-Node Load Balancing

### 3.1 Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Load Balancer | nginx | Simpler config than traefik, sufficient for educational purposes |
| Algorithm | Round-robin | Default nginx behavior, easy to verify |
| Health Checks | Passive | nginx marks backend unhealthy on connection failures |
| Node ID | Environment variable | Simple, no code changes to C4AI core |

### 3.2 Docker Compose Configuration

```yaml
# deploy/platform/docker-compose.platform.yml

version: '3.8'

x-base-config: &base-config
  image: unclecode/crawl4ai:latest
  volumes:
    - /dev/shm:/dev/shm
    - ./data:/app/platform-data
  deploy:
    resources:
      limits:
        memory: 4G
      reservations:
        memory: 1G
  restart: unless-stopped
  healthcheck:
    test: ["CMD", "curl", "-f", "http://localhost:11235/health"]
    interval: 30s
    timeout: 10s
    retries: 3
    start_period: 40s

services:
  nginx:
    image: nginx:alpine
    ports:
      - "8080:80"
    volumes:
      - ./nginx/nginx.conf:/etc/nginx/nginx.conf:ro
    depends_on:
      - c4ai-01
      - c4ai-02
      - c4ai-03

  c4ai-01:
    <<: *base-config
    environment:
      - C4AI_NODE_ID=c4ai-01
      - C4AI_PLATFORM_ENABLED=true
    ports:
      - "11235:11235"

  c4ai-02:
    <<: *base-config
    environment:
      - C4AI_NODE_ID=c4ai-02
      - C4AI_PLATFORM_ENABLED=true
    ports:
      - "11236:11235"

  c4ai-03:
    <<: *base-config
    environment:
      - C4AI_NODE_ID=c4ai-03
      - C4AI_PLATFORM_ENABLED=true
    ports:
      - "11237:11235"
```

### 3.3 nginx Configuration

```nginx
# deploy/platform/nginx/nginx.conf

events {
    worker_connections 1024;
}

http {
    upstream c4ai_cluster {
        # Round-robin is default
        server c4ai-01:11235;
        server c4ai-02:11235;
        server c4ai-03:11235;
    }

    server {
        listen 80;

        location / {
            proxy_pass http://c4ai_cluster;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;

            # Timeouts for long-running crawls
            proxy_connect_timeout 60s;
            proxy_send_timeout 300s;
            proxy_read_timeout 300s;
        }

        location /health {
            proxy_pass http://c4ai_cluster;
            proxy_connect_timeout 5s;
            proxy_read_timeout 5s;
        }
    }
}
```

### 3.4 Health Endpoint Modification

Modify `/health` endpoint in `deploy/docker/server.py` to include node identification:

```python
@app.get("/health")
async def health():
    node_id = os.environ.get("C4AI_NODE_ID", "unknown")
    return {
        "status": "healthy",
        "timestamp": time.time(),
        "node_id": node_id
    }
```

---

## 4. Task B: Auth + Credit System

### 4.1 Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Auth Method | Bearer token | Simpler than JWT for this use case |
| Storage | JSON file | Persistent, human-readable, no DB dependency |
| Concurrency | File locking | Handles multi-node writes safely |
| Credit Cost | Fixed (1 per request) | Simple, predictable |

### 4.2 Data Model

```json
// deploy/platform/data/users.json
{
  "test_user": {
    "token": "test_token_123",
    "credits_remaining": 100,
    "created_at": "2025-12-08T00:00:00Z"
  },
  "demo_user": {
    "token": "demo_token_456",
    "credits_remaining": 50,
    "created_at": "2025-12-08T00:00:00Z"
  }
}
```

### 4.3 Credit Store Implementation

```python
# deploy/platform/credits/credit_store.py

import json
import fcntl
import os
from pathlib import Path
from typing import Optional, Dict, Any

class CreditStore:
    def __init__(self, store_path: str = "/app/platform-data/users.json"):
        self.store_path = Path(store_path)
        self._ensure_store_exists()

    def _ensure_store_exists(self):
        if not self.store_path.exists():
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            self._write_store({})

    def _read_store(self) -> Dict[str, Any]:
        with open(self.store_path, 'r') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)
            try:
                return json.load(f)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def _write_store(self, data: Dict[str, Any]):
        with open(self.store_path, 'w') as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                json.dump(data, f, indent=2)
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def get_user_by_token(self, token: str) -> Optional[tuple[str, Dict]]:
        """Returns (user_id, user_data) if token valid, else None."""
        store = self._read_store()
        for user_id, user_data in store.items():
            if user_data.get("token") == token:
                return (user_id, user_data)
        return None

    def deduct_credits(self, user_id: str, amount: int = 1) -> int:
        """Deducts credits and returns remaining. Raises if insufficient."""
        store = self._read_store()
        if user_id not in store:
            raise ValueError(f"User {user_id} not found")

        current = store[user_id]["credits_remaining"]
        if current < amount:
            raise ValueError("Insufficient credits")

        store[user_id]["credits_remaining"] = current - amount
        self._write_store(store)
        return store[user_id]["credits_remaining"]

    def get_credits(self, user_id: str) -> int:
        store = self._read_store()
        return store.get(user_id, {}).get("credits_remaining", 0)
```

### 4.4 Credit Middleware Implementation

```python
# deploy/platform/credits/credit_middleware.py

import os
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from .credit_store import CreditStore

# Endpoints that don't require auth
EXEMPT_PATHS = {"/health", "/docs", "/openapi.json", "/favicon.ico"}

class CreditMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, store_path: str = "/app/platform-data/users.json"):
        super().__init__(app)
        self.store = CreditStore(store_path)

    async def dispatch(self, request: Request, call_next):
        # Skip auth for exempt paths
        if request.url.path in EXEMPT_PATHS:
            return await call_next(request)

        # Extract token
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "message": "Missing or invalid Authorization header"}
            )

        token = auth_header[7:]  # Remove "Bearer " prefix

        # Validate token
        user_info = self.store.get_user_by_token(token)
        if not user_info:
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "message": "Invalid token"}
            )

        user_id, user_data = user_info

        # Check credits
        if user_data["credits_remaining"] <= 0:
            return JSONResponse(
                status_code=402,
                content={"error": "insufficient_credits", "credits_remaining": 0}
            )

        # Deduct credit
        try:
            remaining = self.store.deduct_credits(user_id, 1)
        except ValueError:
            return JSONResponse(
                status_code=402,
                content={"error": "insufficient_credits", "credits_remaining": 0}
            )

        # Store user info in request state for logging
        request.state.user_id = user_id
        request.state.credits_remaining = remaining

        # Add remaining credits to response headers
        response = await call_next(request)
        response.headers["X-Credits-Remaining"] = str(remaining)
        return response
```

### 4.5 Error Response Format

```json
// 401 Unauthorized
{
  "error": "unauthorized",
  "message": "Invalid token"
}

// 402 Payment Required
{
  "error": "insufficient_credits",
  "credits_remaining": 0
}
```

---

## 5. Task C: Usage Logging

### 5.1 Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Format | JSON Lines | Easy to parse, append-only, grep-friendly |
| Storage | File + memory buffer | Persistent logs + fast recent queries |
| Buffer Size | 1000 entries | Sufficient for debugging, bounded memory |
| Async Writes | Buffered | Don't block request handling |

### 5.2 Log Entry Format

```json
{
  "ts": "2025-12-08T10:30:00.123Z",
  "user": "test_user",
  "endpoint": "/crawl",
  "method": "POST",
  "status": 200,
  "ms": 214,
  "node": "c4ai-02"
}
```

### 5.3 Usage Logger Implementation

```python
# deploy/platform/logging/usage_logger.py

import json
import os
import asyncio
from datetime import datetime
from collections import deque
from pathlib import Path
from typing import Dict, Any, List

class UsageLogger:
    def __init__(self, log_path: str = "/app/platform-data/usage.jsonl", buffer_size: int = 1000):
        self.log_path = Path(log_path)
        self.buffer = deque(maxlen=buffer_size)
        self.write_buffer: List[Dict] = []
        self.node_id = os.environ.get("C4AI_NODE_ID", "unknown")
        self._ensure_log_exists()
        self._write_lock = asyncio.Lock()

    def _ensure_log_exists(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.log_path.exists():
            self.log_path.touch()

    def log(self, user: str, endpoint: str, method: str, status: int, duration_ms: float):
        entry = {
            "ts": datetime.utcnow().isoformat() + "Z",
            "user": user,
            "endpoint": endpoint,
            "method": method,
            "status": status,
            "ms": round(duration_ms, 2),
            "node": self.node_id
        }
        self.buffer.append(entry)
        self.write_buffer.append(entry)

    async def flush(self):
        """Flush buffered entries to disk."""
        if not self.write_buffer:
            return

        async with self._write_lock:
            entries_to_write = self.write_buffer.copy()
            self.write_buffer.clear()

            with open(self.log_path, 'a') as f:
                for entry in entries_to_write:
                    f.write(json.dumps(entry) + "\n")

    def get_recent(self, limit: int = 100) -> List[Dict]:
        """Get recent log entries from memory buffer."""
        entries = list(self.buffer)
        return entries[-limit:] if limit < len(entries) else entries

# Global instance
usage_logger = UsageLogger()
```

### 5.4 Usage Middleware Implementation

```python
# deploy/platform/logging/usage_middleware.py

import time
import asyncio
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from .usage_logger import usage_logger

class UsageMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, flush_interval: float = 5.0):
        super().__init__(app)
        self.flush_interval = flush_interval
        self._flush_task = None

    async def dispatch(self, request: Request, call_next):
        start_time = time.perf_counter()

        response = await call_next(request)

        duration_ms = (time.perf_counter() - start_time) * 1000

        # Get user from request state (set by credit middleware)
        user = getattr(request.state, 'user_id', 'anonymous')

        # Log the request
        usage_logger.log(
            user=user,
            endpoint=request.url.path,
            method=request.method,
            status=response.status_code,
            duration_ms=duration_ms
        )

        # Schedule async flush
        asyncio.create_task(usage_logger.flush())

        return response
```

### 5.5 Admin Endpoint

```python
# Add to server.py

@app.get("/admin/usage")
async def get_usage(limit: int = 100):
    """Get recent usage log entries."""
    from platform.logging.usage_logger import usage_logger
    return {"entries": usage_logger.get_recent(limit)}
```

---

## 6. Integration

### 6.1 Server.py Modifications

```python
# deploy/docker/server.py - additions

import os

# Near top of file, after imports
PLATFORM_ENABLED = os.environ.get("C4AI_PLATFORM_ENABLED", "false").lower() == "true"

# After existing middleware setup
if PLATFORM_ENABLED:
    from platform.credits.credit_middleware import CreditMiddleware
    from platform.logging.usage_middleware import UsageMiddleware

    # Order matters: logging wraps credit check
    app.add_middleware(UsageMiddleware)
    app.add_middleware(CreditMiddleware)

# Modify health endpoint
@app.get("/health")
async def health():
    node_id = os.environ.get("C4AI_NODE_ID", "unknown")
    return {
        "status": "healthy",
        "timestamp": time.time(),
        "node_id": node_id
    }

# Add admin endpoint
if PLATFORM_ENABLED:
    @app.get("/admin/usage")
    async def get_usage(limit: int = 100):
        from platform.logging.usage_logger import usage_logger
        return {"entries": usage_logger.get_recent(limit)}
```

### 6.2 Middleware Execution Order

```
Request Flow:
┌──────────────────────────────────────────────────────────────┐
│                         nginx                                 │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────┐
│                    Usage Middleware                          │
│                    (start timer)                             │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────┐
│                   Credit Middleware                          │
│              (auth + credit check/deduct)                    │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────┐
│                   Existing Middleware                        │
│              (security headers, rate limit)                  │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌──────────────────────────────────────────────────────────────┐
│                    Route Handler                             │
│                  (/crawl, /md, etc.)                         │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
                    Response flows back up
                    (Usage Middleware logs duration)
```

---

## 7. File Structure

```
deploy/
├── platform/                              # NEW
│   ├── docker-compose.platform.yml        # Multi-node compose
│   ├── nginx/
│   │   └── nginx.conf                     # Load balancer config
│   ├── credits/
│   │   ├── __init__.py
│   │   ├── credit_store.py                # File-based credit storage
│   │   └── credit_middleware.py           # Auth + credit middleware
│   ├── logging/
│   │   ├── __init__.py
│   │   ├── usage_logger.py                # JSON Lines logger
│   │   └── usage_middleware.py            # Request timing middleware
│   └── data/
│       ├── users.json                     # Initial user credentials
│       └── usage.jsonl                    # Usage logs (created at runtime)
│
└── docker/                                # EXISTING
    ├── server.py                          # Modified: add middlewares, node_id
    └── config.yml                         # No changes needed
```

---

## 8. Testing & Verification

### 8.1 Load Balancing Test

```bash
#!/bin/bash
# test_load_balancing.sh

echo "Sending 30 requests to verify round-robin distribution..."

for i in {1..30}; do
  curl -s http://localhost:8080/health | jq -r '.node_id'
done | sort | uniq -c | while read count node; do
  echo "$node: $count requests"
done

echo ""
echo "Expected: ~10 requests per node"
```

### 8.2 Credit System Test

```bash
#!/bin/bash
# test_credits.sh

TOKEN="test_token_123"
URL="http://localhost:8080/md"
BODY='{"urls": ["https://example.com"]}'

echo "1. Test without token (expect 401):"
curl -s -w "\nStatus: %{http_code}\n" $URL -d "$BODY" -H "Content-Type: application/json"

echo ""
echo "2. Test with valid token (expect 200):"
curl -s -w "\nStatus: %{http_code}\n" $URL -d "$BODY" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN"

echo ""
echo "3. Check remaining credits in response header:"
curl -s -I $URL -d "$BODY" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" | grep "X-Credits-Remaining"
```

### 8.3 Usage Logging Test

```bash
#!/bin/bash
# test_usage_logging.sh

TOKEN="test_token_123"

echo "1. Make some requests..."
for i in {1..5}; do
  curl -s http://localhost:8080/health -H "Authorization: Bearer $TOKEN" > /dev/null
done

echo "2. Check usage logs via API:"
curl -s http://localhost:8080/admin/usage?limit=5 | jq .

echo ""
echo "3. Check raw log file:"
tail -5 deploy/platform/data/usage.jsonl
```

---

## 9. Startup & Operations

### 9.1 Starting the Platform

```bash
# Navigate to platform directory
cd deploy/platform

# Start all services
docker-compose -f docker-compose.platform.yml up -d

# Check status
docker-compose -f docker-compose.platform.yml ps

# View logs
docker-compose -f docker-compose.platform.yml logs -f

# Stop
docker-compose -f docker-compose.platform.yml down
```

### 9.2 Monitoring

```bash
# Check which node handles requests
curl -s http://localhost:8080/health | jq '.node_id'

# View recent usage
curl -s http://localhost:8080/admin/usage?limit=20 | jq .

# Tail usage log file
tail -f deploy/platform/data/usage.jsonl | jq .

# Check individual node health
curl http://localhost:11235/health  # c4ai-01
curl http://localhost:11236/health  # c4ai-02
curl http://localhost:11237/health  # c4ai-03
```

### 9.3 Adding Credits

```bash
# Edit users.json directly
vim deploy/platform/data/users.json

# Or use jq to add credits
jq '.test_user.credits_remaining += 100' deploy/platform/data/users.json > tmp.json \
  && mv tmp.json deploy/platform/data/users.json
```

---

## 10. Limitations & Future Considerations

### Current Limitations (Intentional for MVP)

1. **No distributed credit tracking** - Each node reads/writes the same file, works but not scalable
2. **No token refresh** - Tokens are static, no expiration
3. **No rate limiting per user** - Only global rate limits from existing implementation
4. **No log rotation** - usage.jsonl will grow indefinitely
5. **No credit replenishment API** - Manual file editing required

### Production Enhancements (Out of Scope)

- Redis for distributed credit store
- JWT tokens with expiration
- Per-user rate limiting
- Log rotation with logrotate or similar
- Admin API for user/credit management
- Metrics export to Prometheus
- Alerting on low credits / high error rates
