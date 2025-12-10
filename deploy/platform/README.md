# Crawl4AI API Platform

A minimal API platform infrastructure demonstrating multi-node deployment, token-based authentication with credit metering, and usage logging.

## Overview

This platform provides:
- **Load Balancing**: 3 C4AI nodes behind nginx with round-robin distribution
- **Auth + Credits**: Simple token-based authentication with per-request credit deduction
- **Usage Logging**: Request tracking with timing, user attribution, and node identification

```
                         ┌─────────────────────┐
                         │      Clients        │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │   nginx (LB)        │
                         │   Port 8080         │
                         └──────────┬──────────┘
                                    │
         ┌──────────────────────────┼──────────────────────────┐
         │                          │                          │
         ▼                          ▼                          ▼
   ┌───────────┐            ┌───────────┐            ┌───────────┐
   │  c4ai-01  │            │  c4ai-02  │            │  c4ai-03  │
   │  :11235   │            │  :11236   │            │  :11237   │
   └─────┬─────┘            └─────┬─────┘            └─────┬─────┘
         │                        │                        │
         └────────────────────────┼────────────────────────┘
                                  │
                         ┌────────▼────────┐
                         │  Shared Volume  │
                         │  users.json     │
                         │  usage.jsonl    │
                         └─────────────────┘
```

## Quick Start

### 1. Start the Platform

```bash
cd deploy/platform
docker-compose -f docker-compose.platform.yml up -d
```

### 2. Verify All Nodes Are Healthy

```bash
# Check container status
docker-compose -f docker-compose.platform.yml ps

# Test load balancer
curl http://localhost:8080/health
```

### 3. Test Load Balancing

```bash
# Send 10 requests and see which nodes handle them
for i in {1..10}; do
  curl -s http://localhost:8080/health | jq -r '.node_id'
done
```

Expected output shows requests distributed across c4ai-01, c4ai-02, c4ai-03.

### 4. Test Authentication

```bash
# Without token (401 Unauthorized)
curl -X POST http://localhost:8080/md \
  -H "Content-Type: application/json" \
  -d '{"urls": ["https://example.com"]}'

# With valid token (200 OK)
curl -X POST http://localhost:8080/md \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer test_token_123" \
  -d '{"urls": ["https://example.com"]}'
```

### 5. Check Usage Logs

```bash
# View recent usage via API
curl -H "Authorization: Bearer test_token_123" \
  http://localhost:8080/admin/usage?limit=10 | jq .

# View raw log file
cat data/usage.jsonl | jq .
```

### 6. Stop the Platform

```bash
docker-compose -f docker-compose.platform.yml down
```

## Test Users

Pre-configured users in `data/users.json`:

| User | Token | Credits |
|------|-------|---------|
| test_user | `test_token_123` | 100 |
| demo_user | `demo_token_456` | 50 |
| limited_user | `limited_token_789` | 5 |

## API Endpoints

### Standard Endpoints (via Load Balancer)

| Endpoint | Auth Required | Description |
|----------|--------------|-------------|
| `GET /health` | No | Health check with node_id |
| `POST /md` | Yes | Extract markdown from URL |
| `POST /crawl` | Yes | Full crawl with all features |
| `POST /screenshot` | Yes | Capture page screenshot |

### Admin Endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /admin/usage?limit=N` | Recent usage log entries |
| `GET /admin/usage/stats` | Aggregated usage statistics |

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `C4AI_NODE_ID` | `unknown` | Node identifier (set per container) |
| `C4AI_PLATFORM_ENABLED` | `false` | Enable platform middlewares |
| `C4AI_CREDIT_STORE_PATH` | `/app/platform-data/users.json` | Path to credit store |

### Adding Credits

Edit `data/users.json` directly:

```bash
# Add 50 credits to test_user
jq '.test_user.credits_remaining += 50' data/users.json > tmp.json && mv tmp.json data/users.json
```

### Adding Users

```bash
# Add new user
jq '. + {"new_user": {"token": "new_token_abc", "credits_remaining": 100, "created_at": "2025-12-08T00:00:00Z"}}' \
  data/users.json > tmp.json && mv tmp.json data/users.json
```

## File Structure

```
deploy/platform/
├── docker-compose.platform.yml    # Multi-node orchestration
├── nginx/
│   └── nginx.conf                 # Load balancer config
├── credits/
│   ├── __init__.py
│   ├── credit_store.py            # File-based credit storage
│   └── credit_middleware.py       # Auth + credit middleware
├── logging/
│   ├── __init__.py
│   ├── usage_logger.py            # JSON Lines logger
│   └── usage_middleware.py        # Request timing middleware
└── data/
    ├── users.json                 # User credentials + credits
    └── usage.jsonl                # Usage logs (created at runtime)
```

## Running E2E Tests

```bash
# From project root
pip install pytest requests
./e2e/run_tests.sh

# Or run specific tests
pytest e2e/test_load_balancing.py -v
pytest e2e/test_credits.py -v
pytest e2e/test_usage_logging.py -v
```

## Troubleshooting

### Containers not starting

```bash
# Check logs
docker-compose -f docker-compose.platform.yml logs -f

# Check individual node
docker logs c4ai-01
```

### Load balancer returning 502

```bash
# Verify nodes are healthy
curl http://localhost:11235/health  # c4ai-01
curl http://localhost:11236/health  # c4ai-02
curl http://localhost:11237/health  # c4ai-03
```

### Credits not deducting

Ensure platform is enabled:
```bash
docker-compose -f docker-compose.platform.yml exec c4ai-01 env | grep C4AI
```

Should show `C4AI_PLATFORM_ENABLED=true`.

## Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Load Balancer | nginx | Simple, reliable, minimal config |
| Auth | Bearer tokens | Simpler than JWT for educational use |
| Credit Storage | JSON file | Human-readable, no DB dependency |
| Usage Logging | JSON Lines | Append-only, easy to parse |
| Concurrency | File locking | Handles multi-node writes safely |

## Limitations

This is an educational implementation, not production-ready:

- No distributed credit tracking (each node reads same file)
- No token expiration or refresh
- No log rotation
- No credit replenishment API
- Single-threaded file I/O

For production, consider Redis for distributed state and proper observability tooling.
