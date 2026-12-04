import unittest

from api_client import RateLimitError, ResourceNotFoundError
from github_intelligence import GitHubIntelligence
from npm_intelligence import NpmRegistryIntelligence


class FakeResponse:
    def __init__(self, status_code, data=None, headers=None, text=""):
        self.status_code = status_code
        self.data = data
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self.data


class FakeSession:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers, timeout))
        for key, response in self.responses.items():
            if url.endswith(key):
                return response
        raise AssertionError("Unexpected API URL: %s" % url)


class PublicIntelligenceTests(unittest.TestCase):
    def test_github_repository_search_and_optional_token(self):
        session = FakeSession(
            {
                "search/repositories": FakeResponse(
                    200,
                    {
                        "items": [
                            {
                                "full_name": "example/project",
                                "html_url": "https://github.com/example/project",
                                "stargazers_count": 12,
                                "forks_count": 3,
                                "open_issues_count": 4,
                                "language": "Python",
                                "updated_at": "2026-01-01T00:00:00Z",
                                "archived": False,
                            }
                        ]
                    },
                )
            }
        )
        client = GitHubIntelligence(token="test-token", session=session)
        results = client.search_repositories("project", limit=5)
        self.assertEqual(results[0]["stars"], 12)
        self.assertEqual(session.calls[0][2]["Authorization"], "Bearer test-token")
        self.assertEqual(session.calls[0][1]["per_page"], 5)

    def test_github_maintenance_is_explicitly_estimated(self):
        assessment = GitHubIntelligence.analyze_maintenance(
            {"pushed_at": "2025-01-01T00:00:00Z", "archived": False},
            inactivity_days=180,
        )
        self.assertEqual(assessment["status"], "possibly_inactive")
        self.assertIn("estimate", assessment["basis"])
        missing = GitHubIntelligence.analyze_maintenance({})
        self.assertEqual(missing["status"], "unknown")
        self.assertIsNone(missing["archived"])

    def test_github_repository_intelligence_collects_public_signals(self):
        repository = {
            "full_name": "example/project",
            "html_url": "https://github.com/example/project",
            "stargazers_count": 9,
            "forks_count": 2,
            "open_issues_count": 3,
            "pushed_at": "2026-01-01T00:00:00Z",
            "archived": False,
        }
        session = FakeSession(
            {
                "/repos/example/project": FakeResponse(200, repository),
                "/contributors": FakeResponse(
                    200, [{"login": "dev", "contributions": 7, "html_url": "https://github.com/dev"}]
                ),
                "/languages": FakeResponse(200, {"Python": 2000, "Shell": 20}),
                "/issues": FakeResponse(
                    200,
                    [
                        {"number": 1, "title": "Issue", "state": "open"},
                        {"number": 2, "title": "PR", "state": "open", "pull_request": {}},
                    ],
                ),
                "/commits": FakeResponse(
                    200,
                    [
                        {
                            "commit": {
                                "committer": {"date": "2026-01-02T00:00:00Z"},
                                "author": {"date": "2026-01-02T00:00:00Z"},
                            }
                        }
                    ],
                ),
            }
        )
        result = GitHubIntelligence(session=session).repository_intelligence("example/project")
        self.assertEqual(result["repository"]["stars"], 9)
        self.assertEqual(result["contributors"][0]["login"], "dev")
        self.assertEqual(result["languages_bytes"]["Python"], 2000)
        self.assertEqual(result["issues_sample_count"], 1)
        self.assertEqual(result["latest_commit_at"], "2026-01-02T00:00:00Z")

    def test_api_rate_limit_and_missing_resource_errors(self):
        rate_limited = GitHubIntelligence(
            session=FakeSession(
                {
                    "search/repositories": FakeResponse(
                        403, headers={"X-RateLimit-Remaining": "0", "Retry-After": "30"}
                    )
                }
            )
        )
        with self.assertRaises(RateLimitError):
            rate_limited.search_repositories("repo")

        missing = NpmRegistryIntelligence(
            session=FakeSession({"unknown-package": FakeResponse(404)})
        )
        with self.assertRaises(ResourceNotFoundError):
            missing.package_metadata("unknown-package")

    def test_npm_metadata_and_transitive_dependency_graph(self):
        responses = {
            "root-package": FakeResponse(
                200,
                {
                    "name": "root-package",
                    "description": "Root",
                    "dist-tags": {"latest": "1.0.0"},
                    "versions": {
                        "1.0.0": {
                            "dependencies": {"shared-package": "^2.0.0", "missing-package": "*"}
                        }
                    },
                    "maintainers": [{"name": "maintainer", "email": "maintainer@example.org"}],
                    "time": {"1.0.0": "2026-01-01T00:00:00Z"},
                },
            ),
            "shared-package": FakeResponse(
                200,
                {
                    "name": "shared-package",
                    "dist-tags": {"latest": "2.0.0"},
                    "versions": {"2.0.0": {"dependencies": {"leaf-package": "1.x"}}},
                    "maintainers": [],
                    "time": {},
                },
            ),
            "leaf-package": FakeResponse(
                200,
                {
                    "name": "leaf-package",
                    "dist-tags": {"latest": "1.0.0"},
                    "versions": {"1.0.0": {}},
                    "maintainers": [],
                    "time": {},
                },
            ),
            "missing-package": FakeResponse(404),
        }
        client = NpmRegistryIntelligence(session=FakeSession(responses))
        metadata = client.package_metadata("root-package")
        self.assertEqual(metadata["dependencies"]["shared-package"], "^2.0.0")
        graph_result = client.dependency_graph("root-package", max_depth=3)
        graph = graph_result["graph"]
        self.assertTrue(graph.has_edge("root-package", "shared-package"))
        self.assertTrue(graph.has_edge("shared-package", "leaf-package"))
        self.assertEqual(graph_result["unresolved_packages"], ["missing-package"])
        self.assertEqual(graph_result["critical_packages"][0]["name"], "leaf-package")

    def test_graph_limits_and_invalid_inputs(self):
        client = NpmRegistryIntelligence(session=FakeSession({}))
        with self.assertRaises(ValueError):
            client.package_metadata("")
        with self.assertRaises(ValueError):
            client.dependency_graph("root-package", max_nodes=0)


if __name__ == "__main__":
    unittest.main()
