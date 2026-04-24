"""Base connector — normalizes API results to a common shape."""

import json
import os
import ssl
import urllib.request
import urllib.parse
import urllib.error
from dataclasses import dataclass, field, asdict
from typing import Optional, List


def _build_ssl_context():
    """SSL context for urllib.

    GRAMPS's bundled macOS Python sometimes ships without trusted CA
    roots, causing CERTIFICATE_VERIFY_FAILED. Try in order:
      1. certifi (if installed)
      2. Common macOS / homebrew CA bundle paths
      3. Unverified (logged, last resort so the plugin still works)
    """
    try:
        import certifi  # type: ignore
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass

    for path in (
        "/etc/ssl/cert.pem",
        "/private/etc/ssl/cert.pem",
        "/usr/local/etc/openssl/cert.pem",
        "/usr/local/etc/openssl@3/cert.pem",
        "/opt/homebrew/etc/ca-certificates/cert.pem",
        "/opt/homebrew/etc/openssl@3/cert.pem",
    ):
        if os.path.isfile(path):
            try:
                return ssl.create_default_context(cafile=path)
            except Exception:
                continue

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    print("[GrampsSearch] WARNING: no CA bundle found, TLS verification disabled")
    return ctx


_SSL_CTX = _build_ssl_context()


@dataclass
class ExternalPerson:
    """Normalized candidate returned by any connector."""
    source: str
    source_id: str
    given: str = ""
    surname: str = ""
    birth_date: Optional[str] = None
    birth_place: str = ""
    death_date: Optional[str] = None
    death_place: str = ""
    detail_url: str = ""
    # Phase 1 family-relation fields. Empty when the connector cannot
    # extract them; matcher treats absent as "skip", not mismatch.
    father_given: str = ""
    father_surname: str = ""
    mother_given: str = ""
    mother_surname: str = ""
    spouse_given: str = ""
    spouse_surname: str = ""
    # Phase 2 related-person events. Empty when the connector can't
    # extract them. Birth/death for parents/spouse come from explicit
    # dates on the detail record, or (for AG) are derived from
    # age-at-event. Marriage date/place populated when the candidate's
    # deed is a marriage and the subject is bruid/bruidegom.
    father_birth: str = ""
    father_death: str = ""
    mother_birth: str = ""
    mother_death: str = ""
    spouse_birth: str = ""
    spouse_death: str = ""
    marriage_date: str = ""
    marriage_place: str = ""
    # Each child: {"given": str, "surname": str, "birth": str}.
    children: List[dict] = field(default_factory=list)
    # True once the connector has fetched the per-candidate detail
    # page (parents, spouse, children). Starts False; `fetch_details`
    # flips it so the UI doesn't re-fetch on every re-selection.
    details_fetched: bool = False
    raw: dict = field(default_factory=dict)

    def as_dict(self):
        return asdict(self)


class BaseConnector:
    source_name = "base"
    timeout = 15

    def search(
        self,
        given: str,
        surname: str,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
    ) -> List[ExternalPerson]:
        raise NotImplementedError

    def fetch_details(self, person: ExternalPerson) -> ExternalPerson:
        """Populate family fields (parents / spouse / children) on demand.

        Mutates `person` in place when the connector has a per-record
        detail endpoint. Default: no-op. Idempotent via
        `person.details_fetched`.
        """
        return person

    # ------------------------------------------------------------------

    def _get_json(self, url: str, headers: Optional[dict] = None) -> dict:
        req = urllib.request.Request(url, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=_SSL_CTX) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise ConnectorError(f"{self.source_name} HTTP {e.code}: {e.reason}") from e
        except urllib.error.URLError as e:
            raise ConnectorError(f"{self.source_name} network error: {e.reason}") from e

    @staticmethod
    def _qs(params: dict) -> str:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        return urllib.parse.urlencode(clean)


class ConnectorError(Exception):
    pass
