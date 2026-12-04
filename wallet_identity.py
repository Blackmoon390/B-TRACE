"""JSON-backed registry for documented EVM wallet identity associations."""
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional
from urllib.parse import urlparse

from web3 import Web3

from storage import Storage


VERIFICATION_STATUSES = ("verified", "unverified", "inferred")
DEFAULT_REGISTRY_FILE = "wallet_identities.json"


class WalletIdentityRegistry:
    def __init__(
        self,
        storage: Optional[Storage] = None,
        registry_file: str = DEFAULT_REGISTRY_FILE,
    ) -> None:
        self.storage = storage or Storage()
        self.registry_file = registry_file

    def register_wallet(
        self,
        address: str,
        organization: Optional[str] = None,
        project: Optional[str] = None,
        label: Optional[str] = None,
        evidence_urls: Optional[Iterable[str]] = None,
        verification_status: Optional[str] = None,
    ) -> Dict[str, object]:
        checksum_address = self._normalize_address(address)
        key = checksum_address.lower()
        existing = self._find_by_key(key)

        status = verification_status if verification_status is not None else (
            existing["verification_status"] if existing else "unverified"
        )
        if status not in VERIFICATION_STATUSES:
            raise ValueError(
                "verification_status must be one of: %s"
                % ", ".join(VERIFICATION_STATUSES)
            )

        evidence = list(existing["evidence_urls"]) if existing else []
        for url in evidence_urls or []:
            normalized_url = self._normalize_evidence_url(url)
            if normalized_url not in evidence:
                evidence.append(normalized_url)
        if status == "verified" and not evidence:
            raise ValueError("Verified wallet records must include at least one evidence URL.")

        now = datetime.now(timezone.utc).isoformat()
        record = {
            "address": checksum_address,
            "address_key": key,
            "organization": self._optional_text(organization, "organization")
            if organization is not None
            else (existing.get("organization") if existing else None),
            "project": self._optional_text(project, "project")
            if project is not None
            else (existing.get("project") if existing else None),
            "label": self._optional_text(label, "label")
            if label is not None
            else (existing.get("label") if existing else None),
            "evidence_urls": evidence,
            "verification_status": status,
            "created_at": existing.get("created_at", now) if existing else now,
            "updated_at": now,
        }
        self.storage.upsert_record(self.registry_file, record, "address_key")
        return record

    def get_wallet(self, address: str) -> Optional[Dict[str, object]]:
        key = self._normalize_address(address).lower()
        return self._find_by_key(key)

    def list_wallets(self) -> List[Dict[str, object]]:
        return self.storage.read_records(self.registry_file)

    def _find_by_key(self, key: str) -> Optional[Dict[str, object]]:
        for record in self.storage.read_records(self.registry_file):
            if record.get("address_key") == key:
                return record
            address = record.get("address")
            if isinstance(address, str) and address.lower() == key:
                return record
        return None

    @staticmethod
    def _normalize_address(address: str) -> str:
        if not isinstance(address, str) or not Web3.is_address(address):
            raise ValueError("Enter a valid EVM wallet address.")
        return Web3.to_checksum_address(address)

    @staticmethod
    def _optional_text(value: str, field: str) -> Optional[str]:
        if not isinstance(value, str):
            raise ValueError("%s must be text." % field)
        value = value.strip()
        return value or None

    @staticmethod
    def _normalize_evidence_url(url: str) -> str:
        if not isinstance(url, str):
            raise ValueError("Evidence URLs must be text.")
        normalized_url = url.strip()
        parsed = urlparse(normalized_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Evidence URLs must be absolute HTTP or HTTPS URLs.")
        return normalized_url
