"""Pytest fixtures for e2e tests."""

import os

import pytest

# Default test configuration
DEFAULT_LB_URL = "http://localhost:8080"
DEFAULT_NODE_URLS = [
    "http://localhost:11235",
    "http://localhost:11236",
    "http://localhost:11237",
]

# Test tokens from users.json
TEST_TOKENS = {
    "test_user": "test_token_123",
    "demo_user": "demo_token_456",
    "limited_user": "limited_token_789",
}


@pytest.fixture
def lb_url():
    """Load balancer URL."""
    return os.environ.get("C4AI_LB_URL", DEFAULT_LB_URL)


@pytest.fixture
def node_urls():
    """Individual node URLs for direct testing."""
    return DEFAULT_NODE_URLS


@pytest.fixture
def test_token():
    """Token for test_user with 100 credits."""
    return TEST_TOKENS["test_user"]


@pytest.fixture
def demo_token():
    """Token for demo_user with 50 credits."""
    return TEST_TOKENS["demo_user"]


@pytest.fixture
def limited_token():
    """Token for limited_user with 5 credits."""
    return TEST_TOKENS["limited_user"]


@pytest.fixture
def invalid_token():
    """An invalid token for testing auth failures."""
    return "invalid_token_xxx"


@pytest.fixture
def auth_headers(test_token):
    """Authorization headers with test token."""
    return {"Authorization": f"Bearer {test_token}"}
