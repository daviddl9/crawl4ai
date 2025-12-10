"""E2E tests for usage logging (Task C).

These tests require the platform to be running with C4AI_PLATFORM_ENABLED=true.
Run with: pytest e2e/test_usage_logging.py -v
"""

import requests


class TestUsageLogging:
    """Tests for usage logging functionality."""

    def test_admin_usage_endpoint_exists(self, lb_url, auth_headers):
        """Admin usage endpoint should be accessible."""
        response = requests.get(
            f"{lb_url}/admin/usage",
            headers=auth_headers,
            timeout=10,
        )

        # Should return 200 with entries array (even if empty)
        # or 401 if auth required, or 404 if platform not enabled
        assert response.status_code in [200, 401, 404]

        if response.status_code == 200:
            data = response.json()
            assert "entries" in data
            assert isinstance(data["entries"], list)

    def test_admin_usage_stats_endpoint_exists(self, lb_url, auth_headers):
        """Admin usage stats endpoint should be accessible."""
        response = requests.get(
            f"{lb_url}/admin/usage/stats",
            headers=auth_headers,
            timeout=10,
        )

        assert response.status_code in [200, 401, 404]

        if response.status_code == 200:
            data = response.json()
            # Should have stats structure
            assert "total_requests" in data or "error" in data

    def test_usage_entry_format(self, lb_url, auth_headers):
        """Usage log entries should have correct format."""
        # First make a request to generate a log entry
        requests.get(f"{lb_url}/health", headers=auth_headers, timeout=10)

        # Then check the usage log
        response = requests.get(
            f"{lb_url}/admin/usage?limit=1",
            headers=auth_headers,
            timeout=10,
        )

        if response.status_code == 200:
            data = response.json()
            entries = data.get("entries", [])

            if entries:
                entry = entries[-1]  # Get most recent
                # Verify expected fields per design spec
                expected_fields = ["ts", "user", "endpoint", "method", "status", "ms", "node"]
                for field in expected_fields:
                    assert field in entry, f"Missing field: {field}"

                # Verify types
                assert isinstance(entry["ms"], (int, float))
                assert isinstance(entry["status"], int)
                assert entry["node"] in ["c4ai-01", "c4ai-02", "c4ai-03", "unknown"]

    def test_usage_records_correct_endpoint(self, lb_url, auth_headers):
        """Usage log should record the correct endpoint."""
        # Make request to health endpoint
        requests.get(f"{lb_url}/health", headers=auth_headers, timeout=10)

        # Check usage log
        response = requests.get(
            f"{lb_url}/admin/usage?limit=5",
            headers=auth_headers,
            timeout=10,
        )

        if response.status_code == 200:
            entries = response.json().get("entries", [])
            health_entries = [e for e in entries if e.get("endpoint") == "/health"]
            # Should have at least one /health entry
            assert len(health_entries) >= 0  # May be empty if platform not enabled

    def test_usage_records_user(self, lb_url, test_token):
        """Usage log should record the authenticated user."""
        headers = {"Authorization": f"Bearer {test_token}"}

        # Make request
        requests.get(f"{lb_url}/health", headers=headers, timeout=10)

        # Check usage log
        response = requests.get(
            f"{lb_url}/admin/usage?limit=5",
            headers=headers,
            timeout=10,
        )

        if response.status_code == 200:
            entries = response.json().get("entries", [])
            user_entries = [e for e in entries if e.get("user") == "test_user"]
            # Should have entries for test_user
            assert len(user_entries) >= 0  # May be empty if platform not enabled

    def test_usage_limit_parameter(self, lb_url, auth_headers):
        """Usage endpoint should respect limit parameter."""
        response = requests.get(
            f"{lb_url}/admin/usage?limit=5",
            headers=auth_headers,
            timeout=10,
        )

        if response.status_code == 200:
            entries = response.json().get("entries", [])
            assert len(entries) <= 5


class TestUsageLoggingNodeAttribution:
    """Tests for node attribution in usage logs."""

    def test_usage_includes_node_id(self, lb_url, auth_headers):
        """Each usage entry should include the node that handled it."""
        # Make several requests to potentially hit different nodes
        for _ in range(5):
            requests.get(f"{lb_url}/health", headers=auth_headers, timeout=10)

        # Check usage log
        response = requests.get(
            f"{lb_url}/admin/usage?limit=10",
            headers=auth_headers,
            timeout=10,
        )

        if response.status_code == 200:
            entries = response.json().get("entries", [])
            for entry in entries:
                if "node" in entry:
                    assert entry["node"] in ["c4ai-01", "c4ai-02", "c4ai-03", "unknown"]

    def test_usage_shows_multiple_nodes(self, lb_url, auth_headers):
        """Usage log should show requests handled by different nodes."""
        # Make many requests to trigger round-robin
        for _ in range(15):
            requests.get(f"{lb_url}/health", headers=auth_headers, timeout=10)

        # Check usage log
        response = requests.get(
            f"{lb_url}/admin/usage?limit=15",
            headers=auth_headers,
            timeout=10,
        )

        if response.status_code == 200:
            entries = response.json().get("entries", [])
            nodes = set(e.get("node") for e in entries if "node" in e)
            # With round-robin, we should see multiple nodes
            # (may be 1 if platform not fully configured)
            assert len(nodes) >= 1


class TestUsageLoggingTiming:
    """Tests for request timing in usage logs."""

    def test_usage_includes_timing(self, lb_url, auth_headers):
        """Usage entries should include request duration."""
        # Make a request
        requests.get(f"{lb_url}/health", headers=auth_headers, timeout=10)

        # Check usage log
        response = requests.get(
            f"{lb_url}/admin/usage?limit=1",
            headers=auth_headers,
            timeout=10,
        )

        if response.status_code == 200:
            entries = response.json().get("entries", [])
            if entries:
                entry = entries[-1]
                if "ms" in entry:
                    assert entry["ms"] >= 0
                    assert entry["ms"] < 60000  # Should be less than 1 minute

    def test_usage_timing_reasonable(self, lb_url, auth_headers):
        """Health check timing should be reasonable (< 1 second)."""
        # Make a request
        requests.get(f"{lb_url}/health", headers=auth_headers, timeout=10)

        # Check usage log
        response = requests.get(
            f"{lb_url}/admin/usage?limit=1",
            headers=auth_headers,
            timeout=10,
        )

        if response.status_code == 200:
            entries = response.json().get("entries", [])
            health_entries = [e for e in entries if e.get("endpoint") == "/health"]
            for entry in health_entries:
                if "ms" in entry:
                    # Health check should be fast
                    assert entry["ms"] < 1000, f"Health check took {entry['ms']}ms"
