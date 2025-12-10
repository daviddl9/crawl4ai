# E2E Tests for Crawl4AI API Platform

These end-to-end tests verify the platform infrastructure including load balancing, authentication, credit system, and usage logging.

## Prerequisites

1. Start the platform:
   ```bash
   cd deploy/platform
   docker-compose -f docker-compose.platform.yml up -d
   ```

2. Wait for all nodes to be healthy:
   ```bash
   docker-compose -f docker-compose.platform.yml ps
   ```

3. Install test dependencies:
   ```bash
   pip install pytest requests
   ```

## Running Tests

Run all e2e tests:
```bash
pytest e2e/ -v
```

Run specific test categories:
```bash
# Load balancing tests
pytest e2e/test_load_balancing.py -v

# Credit system tests
pytest e2e/test_credits.py -v

# Usage logging tests
pytest e2e/test_usage_logging.py -v
```

## Test Configuration

Environment variables:
- `C4AI_LB_URL`: Load balancer URL (default: `http://localhost:8080`)

## Test Users

The tests use these pre-configured users from `deploy/platform/data/users.json`:

| User | Token | Credits |
|------|-------|---------|
| test_user | test_token_123 | 100 |
| demo_user | demo_token_456 | 50 |
| limited_user | limited_token_789 | 5 |
