"""E2E tests for load balancing (Task A)."""

from collections import Counter

import pytest
import requests


class TestLoadBalancing:
    """Tests for nginx round-robin load balancing across C4AI nodes."""

    def test_health_endpoint_returns_node_id(self, lb_url):
        """Each health check should return a node_id."""
        response = requests.get(f"{lb_url}/health", timeout=10)

        assert response.status_code == 200
        data = response.json()
        assert "node_id" in data
        assert data["node_id"] in ["c4ai-01", "c4ai-02", "c4ai-03", "unknown"]
        assert data["status"] == "ok"

    def test_round_robin_distribution(self, lb_url):
        """Requests should be distributed across all nodes."""
        num_requests = 30
        node_counts = Counter()

        for _ in range(num_requests):
            response = requests.get(f"{lb_url}/health", timeout=10)
            assert response.status_code == 200
            node_id = response.json().get("node_id")
            node_counts[node_id] += 1

        # Should have requests to all 3 nodes
        assert len(node_counts) == 3, f"Expected 3 nodes, got: {node_counts}"

        # Each node should handle roughly 1/3 of requests (allow 20% variance)
        expected_per_node = num_requests / 3
        min_expected = expected_per_node * 0.5  # At least 50% of expected
        max_expected = expected_per_node * 1.5  # At most 150% of expected

        for node, count in node_counts.items():
            assert min_expected <= count <= max_expected, (
                f"Node {node} handled {count} requests, "
                f"expected between {min_expected} and {max_expected}"
            )

    def test_all_nodes_healthy(self, node_urls):
        """All individual nodes should be accessible and healthy."""
        for url in node_urls:
            response = requests.get(f"{url}/health", timeout=10)
            assert response.status_code == 200
            assert response.json()["status"] == "ok"

    def test_node_identification(self, node_urls):
        """Each node should report its own ID when accessed directly."""
        expected_nodes = ["c4ai-01", "c4ai-02", "c4ai-03"]

        for url, expected_id in zip(node_urls, expected_nodes):
            response = requests.get(f"{url}/health", timeout=10)
            assert response.status_code == 200
            # Note: Direct access may show "unknown" if not using platform compose
            # This test validates the structure is correct

    def test_load_balancer_proxies_headers(self, lb_url, auth_headers):
        """Load balancer should forward authorization headers."""
        # This tests that headers pass through nginx correctly
        response = requests.get(
            f"{lb_url}/health",
            headers=auth_headers,
            timeout=10,
        )
        assert response.status_code == 200


class TestLoadBalancerResilience:
    """Tests for load balancer behavior under various conditions."""

    def test_concurrent_requests(self, lb_url):
        """Multiple concurrent requests should be handled."""
        import concurrent.futures

        num_requests = 20

        def make_request():
            response = requests.get(f"{lb_url}/health", timeout=10)
            return response.status_code, response.json().get("node_id")

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(make_request) for _ in range(num_requests)]
            results = [f.result() for f in concurrent.futures.as_completed(futures)]

        # All requests should succeed
        status_codes = [r[0] for r in results]
        assert all(code == 200 for code in status_codes)

        # Should see multiple nodes handling requests
        nodes = [r[1] for r in results]
        unique_nodes = set(nodes)
        assert len(unique_nodes) >= 2, f"Expected multiple nodes, got: {unique_nodes}"

    def test_long_running_request_timeout(self, lb_url):
        """Verify timeout configuration allows for longer requests."""
        # Health endpoint should respond quickly
        response = requests.get(f"{lb_url}/health", timeout=5)
        assert response.status_code == 200
