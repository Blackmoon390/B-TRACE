"""npm Registry metadata and dependency graph analysis."""
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import networkx as nx

from api_client import ResourceNotFoundError
from api_client import JsonAPIClient


NPM_REGISTRY_URL = "https://registry.npmjs.org"


class NpmRegistryIntelligence:
    def __init__(self, session=None, timeout: int = 15) -> None:
        self.api = JsonAPIClient(
            NPM_REGISTRY_URL,
            headers={"Accept": "application/vnd.npm.install-v1+json"},
            session=session,
            timeout=timeout,
        )

    def package_metadata(self, package_name: str) -> Dict[str, Any]:
        name = self._validate_package_name(package_name)
        metadata = self.api.get_json(quote(name, safe="@"))
        versions = metadata.get("versions") or {}
        latest_version = (metadata.get("dist-tags") or {}).get("latest")
        latest = versions.get(latest_version, {}) if latest_version else {}
        times = metadata.get("time") or {}
        maintainers = metadata.get("maintainers") or []
        return {
            "name": metadata.get("name", name),
            "description": metadata.get("description"),
            "latest_version": latest_version,
            "versions": list(versions.keys()),
            "dependencies": latest.get("dependencies") or {},
            "maintainers": [
                {
                    "name": maintainer.get("name"),
                    "email": maintainer.get("email"),
                    "username": maintainer.get("username"),
                }
                for maintainer in maintainers
                if isinstance(maintainer, dict)
            ],
            "published_at": times.get(latest_version) if latest_version else None,
            "last_modified_at": times.get("modified"),
            "repository": metadata.get("repository"),
            "homepage": metadata.get("homepage"),
        }

    def dependency_graph(
        self,
        package_name: str,
        max_depth: int = 3,
        max_nodes: int = 500,
    ) -> Dict[str, Any]:
        root = self._validate_package_name(package_name)
        if max_depth < 0:
            raise ValueError("max_depth cannot be negative.")
        if max_nodes < 1:
            raise ValueError("max_nodes must be at least 1.")

        graph = nx.DiGraph()
        expanded = set()
        unresolved = []
        truncated = False

        def visit(name: str, depth: int) -> None:
            nonlocal truncated
            if name in expanded:
                return
            if name not in graph and graph.number_of_nodes() >= max_nodes:
                truncated = True
                return
            try:
                package = self.package_metadata(name)
            except ResourceNotFoundError:
                graph.add_node(name, metadata_available=False, latest_version=None)
                expanded.add(name)
                unresolved.append(name)
                return

            graph.add_node(
                name,
                metadata_available=True,
                latest_version=package["latest_version"],
                description=package["description"],
                maintainers=package["maintainers"],
            )
            expanded.add(name)
            if depth >= max_depth:
                return
            for dependency, version_spec in package["dependencies"].items():
                if dependency not in graph and graph.number_of_nodes() >= max_nodes:
                    truncated = True
                    continue
                graph.add_edge(
                    name,
                    dependency,
                    relationship="DEPENDS_ON",
                    requested_version=version_spec,
                )
                visit(dependency, depth + 1)

        visit(root, 0)
        critical_packages = []
        for name in graph.nodes:
            if name != root:
                critical_packages.append(
                    {
                        "name": name,
                        "dependent_package_count": len(nx.ancestors(graph, name)),
                        "metadata_available": graph.nodes[name].get("metadata_available", False),
                    }
                )
        critical_packages.sort(
            key=lambda item: (-item["dependent_package_count"], item["name"])
        )
        return {
            "root_package": root,
            "graph": graph,
            "critical_packages": critical_packages,
            "unresolved_packages": unresolved,
            "truncated": truncated,
            "max_depth": max_depth,
            "max_nodes": max_nodes,
        }

    @staticmethod
    def _validate_package_name(package_name: str) -> str:
        if not isinstance(package_name, str) or not package_name.strip():
            raise ValueError("A non-empty npm package name is required.")
        name = package_name.strip()
        if name.startswith("/") or name.endswith("/") or name.count("/") > 1:
            raise ValueError("Enter a valid npm package name.")
        segments = name.split("/")
        if any(seg in (".", "..") or any(ch.isspace() for ch in seg) for seg in segments):
            raise ValueError("Enter a valid npm package name.")
        return name
