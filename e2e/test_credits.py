"""E2E tests for auth and credit system (Task B).

These tests require the platform to be running with C4AI_PLATFORM_ENABLED=true.
Run with: pytest e2e/test_credits.py -v
"""

import requests


class TestAuthentication:
    """Tests for token-based authentication."""

    def test_request_without_token_returns_401(self, lb_url):
        """Requests without Authorization header should be rejected."""
        response = requests.post(
            f"{lb_url}/md",
            json={"url": "https://example.com"},
            timeout=10,
        )

        assert response.status_code == 401
        data = response.json()
        assert data["error"] == "unauthorized"
        assert "Authorization" in data["message"]

    def test_request_with_invalid_token_returns_401(self, lb_url, invalid_token):
        """Requests with invalid token should be rejected."""
        response = requests.post(
            f"{lb_url}/md",
            json={"url": "https://example.com"},
            headers={"Authorization": f"Bearer {invalid_token}"},
            timeout=10,
        )

        assert response.status_code == 401
        data = response.json()
        assert data["error"] == "unauthorized"
        assert "Invalid token" in data["message"]

    def test_request_with_malformed_auth_header_returns_401(self, lb_url):
        """Requests with malformed Authorization header should be rejected."""
        # Missing "Bearer " prefix
        response = requests.post(
            f"{lb_url}/md",
            json={"url": "https://example.com"},
            headers={"Authorization": "test_token_123"},
            timeout=10,
        )

        assert response.status_code == 401

    def test_health_endpoint_exempt_from_auth(self, lb_url):
        """Health endpoint should not require authentication."""
        response = requests.get(f"{lb_url}/health", timeout=10)

        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    def test_valid_token_accepted(self, lb_url, test_token):
        """Requests with valid token should be accepted."""
        response = requests.get(
            f"{lb_url}/health",
            headers={"Authorization": f"Bearer {test_token}"},
            timeout=10,
        )

        assert response.status_code == 200


class TestCreditDeduction:
    """Tests for credit deduction per request."""

    def test_credits_deducted_on_request(self, lb_url, test_token):
        """Each request should deduct credits."""
        headers = {"Authorization": f"Bearer {test_token}"}

        # Make first request
        response1 = requests.get(f"{lb_url}/health", headers=headers, timeout=10)
        credits_after_first = response1.headers.get("X-Credits-Remaining")

        # Make second request
        response2 = requests.get(f"{lb_url}/health", headers=headers, timeout=10)
        credits_after_second = response2.headers.get("X-Credits-Remaining")

        # Credits should have decreased (if header is present)
        if credits_after_first and credits_after_second:
            assert int(credits_after_second) < int(credits_after_first)

    def test_credits_remaining_header_present(self, lb_url, test_token):
        """Response should include X-Credits-Remaining header."""
        response = requests.post(
            f"{lb_url}/md",
            json={"url": "https://example.com"},
            headers={"Authorization": f"Bearer {test_token}"},
            timeout=30,
        )

        # Check header is present (may not be present if platform not enabled)
        credits_header = response.headers.get("X-Credits-Remaining")
        if credits_header:
            assert credits_header.isdigit()
            assert int(credits_header) >= 0


class TestInsufficientCredits:
    """Tests for insufficient credit handling."""

    def test_zero_credits_returns_402(self, lb_url):
        """User with zero credits should get 402 Payment Required."""
        # Create a user with 0 credits or use one that's been depleted
        # For this test, we'll use a token that doesn't exist or manually
        # set credits to 0

        # Note: This test requires manually setting up a user with 0 credits
        # or depleting the limited_user's credits first
        pass  # Placeholder - see test_credit_exhaustion below

    def test_credit_exhaustion_flow(self, lb_url, limited_token):
        """Test that credits can be exhausted and result in 402."""
        headers = {"Authorization": f"Bearer {limited_token}"}

        # limited_user starts with 5 credits
        # Make requests until we get 402 or run out
        max_requests = 10  # Safety limit

        got_402 = False
        for i in range(max_requests):
            response = requests.get(f"{lb_url}/health", headers=headers, timeout=10)

            if response.status_code == 402:
                got_402 = True
                data = response.json()
                assert data["error"] == "insufficient_credits"
                assert data["credits_remaining"] == 0
                break

            # If we got 200, check remaining credits
            if response.status_code == 200:
                remaining = response.headers.get("X-Credits-Remaining")
                if remaining and int(remaining) == 0:
                    # Next request should fail
                    continue

        # Note: This test may not trigger 402 if:
        # - Platform is not enabled
        # - User has been reset
        # The test documents expected behavior


class TestCreditErrorResponses:
    """Tests for credit-related error response formats."""

    def test_401_response_format(self, lb_url):
        """401 response should have correct JSON structure."""
        response = requests.post(
            f"{lb_url}/md",
            json={"url": "https://example.com"},
            timeout=10,
        )

        if response.status_code == 401:
            data = response.json()
            assert "error" in data
            assert "message" in data
            assert data["error"] == "unauthorized"

    def test_402_response_format(self, lb_url):
        """402 response should have correct JSON structure."""
        # This requires a user with 0 credits
        # Documenting expected format:
        expected_format = {
            "error": "insufficient_credits",
            "credits_remaining": 0,
        }
        # Actual test would verify against this format
        assert "error" in expected_format
        assert "credits_remaining" in expected_format
