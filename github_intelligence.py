"""GitHub REST API intelligence for public repositories."""
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from api_client import JsonAPIClient


GITHUB_API_URL = "https://api.github.com"


class GitHubIntelligence:
    def __init__(
        self,
        token: Optional[str] = None,
        session=None,
        timeout: int = 15,
    ) -> None:
        access_token = token if token is not None else os.environ.get("GITHUB_TOKEN")
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if access_token:
            headers["Authorization"] = "Bearer " + access_token
        self.api = JsonAPIClient(GITHUB_API_URL, headers=headers, session=session, timeout=timeout)

    def search_repositories(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("A non-empty GitHub repository search query is required.")
        if not isinstance(limit, int) or limit < 1 or limit > 100:
            raise ValueError("Search limit must be between 1 and 100.")
        result = self.api.get_json(
            "search/repositories",
            params={"q": query.strip(), "sort": "stars", "order": "desc", "per_page": limit},
        )
        items = result.get("items", []) if isinstance(result, dict) else []
        return [
            {
                "full_name": item.get("full_name"),
                "html_url": item.get("html_url"),
                "description": item.get("description"),
                "stars": item.get("stargazers_count"),
                "forks": item.get("forks_count"),
                "open_issues_including_pull_requests": item.get("open_issues_count"),
                "language": item.get("language"),
                "updated_at": item.get("updated_at"),
                "archived": item.get("archived"),
            }
            for item in items
        ]

    def repository_intelligence(
        self,
        full_name: str,
        inactivity_days: int = 180,
    ) -> Dict[str, Any]:
        owner, repository = self._split_repository(full_name)
        if inactivity_days < 0:
            raise ValueError("inactivity_days cannot be negative.")
        repo_path = "repos/%s/%s" % (quote(owner, safe=""), quote(repository, safe=""))
        repo = self.api.get_json(repo_path)
        contributors = self.api.get_json(repo_path + "/contributors", params={"per_page": 100}) or []
        languages = self.api.get_json(repo_path + "/languages") or {}
        issues = self.api.get_json(
            repo_path + "/issues", params={"state": "all", "per_page": 100}
        ) or []
        commits = self.api.get_json(repo_path + "/commits", params={"per_page": 100}) or []

        issues_without_pull_requests = [
            {
                "number": issue.get("number"),
                "title": issue.get("title"),
                "state": issue.get("state"),
                "created_at": issue.get("created_at"),
                "updated_at": issue.get("updated_at"),
                "closed_at": issue.get("closed_at"),
                "html_url": issue.get("html_url"),
            }
            for issue in issues
            if "pull_request" not in issue
        ]
        commit_dates = [
            commit.get("commit", {}).get("committer", {}).get("date")
            or commit.get("commit", {}).get("author", {}).get("date")
            for commit in commits
            if isinstance(commit, dict)
        ]
        commit_dates = [date for date in commit_dates if date]
        latest_commit_at = max(commit_dates) if commit_dates else None
        maintenance = self.analyze_maintenance(repo, inactivity_days)

        return {
            "repository": {
                "full_name": repo.get("full_name", full_name),
                "html_url": repo.get("html_url"),
                "description": repo.get("description"),
                "stars": repo.get("stargazers_count"),
                "forks": repo.get("forks_count"),
                "open_issues_including_pull_requests": repo.get("open_issues_count"),
                "language": repo.get("language"),
                "created_at": repo.get("created_at"),
                "updated_at": repo.get("updated_at"),
                "pushed_at": repo.get("pushed_at"),
                "archived": repo.get("archived"),
            },
            "contributors": [
                {
                    "login": contributor.get("login"),
                    "contributions": contributor.get("contributions"),
                    "profile_url": contributor.get("html_url"),
                }
                for contributor in contributors
                if isinstance(contributor, dict)
            ],
            "languages_bytes": languages,
            "issues": issues_without_pull_requests,
            "issues_sample_count": len(issues_without_pull_requests),
            "issues_sample_complete": len(issues) < 100,
            "recent_commits_sample_count": len(commits),
            "latest_commit_at": latest_commit_at,
            "commit_sample_limit": 100,
            "maintenance": maintenance,
        }

    @staticmethod
    def analyze_maintenance(
        repository: Dict[str, Any],
        inactivity_days: int = 180,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        pushed_at = repository.get("pushed_at")
        archived = repository.get("archived")
        if not pushed_at:
            age_days = None
            status = "unknown"
        else:
            try:
                pushed = datetime.fromisoformat(pushed_at.replace("Z", "+00:00"))
                if pushed.tzinfo is None:
                    pushed = pushed.replace(tzinfo=timezone.utc)
                reference = now or datetime.now(timezone.utc)
                if reference.tzinfo is None:
                    reference = reference.replace(tzinfo=timezone.utc)
                age_days = max(0, (reference - pushed).days)
            except (TypeError, ValueError):
                age_days = None
                status = "unknown"
            else:
                status = "possibly_inactive" if age_days > inactivity_days else "recent_activity_observed"
        if archived is True:
            status = "archived"
        return {
            "status": status,
            "archived": archived,
            "days_since_last_push": age_days,
            "inactivity_threshold_days": inactivity_days,
            "basis": "GitHub pushed_at timestamp; activity status is an estimate, not a maintenance guarantee.",
        }

    @staticmethod
    def _split_repository(full_name: str):
        if not isinstance(full_name, str):
            raise ValueError("Repository must be written as owner/name.")
        parts = full_name.strip().split("/")
        if len(parts) != 2 or not all(parts):
            raise ValueError("Repository must be written as owner/name.")
        if any(part in (".", "..") or any(ch.isspace() for ch in part) for part in parts):
            raise ValueError("Repository owner and name cannot contain '.', '..' or whitespace.")
        return parts
