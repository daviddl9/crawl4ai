# Quickstart

## Start Platform

```bash
cd deploy/platform
docker-compose -f docker-compose.platform.yml up -d
```

## Test It

```bash
# Health check (no auth needed)
curl http://localhost:8080/health

# Authenticated request
curl -H "Authorization: Bearer test_token_123" http://localhost:8080/health

# Check credits remaining (in response header)
curl -I -H "Authorization: Bearer test_token_123" http://localhost:8080/health 2>&1 | grep X-Credits

# View usage logs
curl -H "Authorization: Bearer test_token_123" http://localhost:8080/admin/usage | jq .
```

## Verify Load Balancing

```bash
for i in {1..9}; do curl -s localhost:8080/health | jq -r .node_id; done
```

Should output ~3 each of: `c4ai-01`, `c4ai-02`, `c4ai-03`

## Test Tokens

| Token | User | Credits |
|-------|------|---------|
| `test_token_123` | test_user | 100 |
| `demo_token_456` | demo_user | 50 |
| `limited_token_789` | limited_user | 5 |

## Stop Platform

```bash
docker-compose -f docker-compose.platform.yml down
```

## Direct Node Access

| Node | URL |
|------|-----|
| c4ai-01 | http://localhost:11235 |
| c4ai-02 | http://localhost:11236 |
| c4ai-03 | http://localhost:11237 |
| Load Balancer | http://localhost:8080 |
