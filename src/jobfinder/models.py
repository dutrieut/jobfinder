import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Self

from jobfinder.errors import ConfigError


@dataclass(frozen=True, slots=True)
class Target:
    """A company listed on an ATS"""

    ats: str
    name: str
    slug: str
    endpoint: str
    detail_endpoint: str | None = None
    domain: str | None = None
    dc: str | None = None
    site: str | None = None

    @property
    def url(self) -> str:
        return self.endpoint.format(
            slug=self.slug, domain=self.domain, dc=self.dc, site=self.site
        )

    def detail_url(self, job_id: str) -> str:
        if self.detail_endpoint is None:
            raise ConfigError(
                f"The ATS '{self.ats}' needs a `detail_endpoint` in config.yaml"
            )
        return self.detail_endpoint.format(
            slug=self.slug,
            domain=self.domain,
            dc=self.dc,
            site=self.site,
            job_id=job_id,
        )


@dataclass(frozen=True, slots=True)
class Job:
    ats: str
    company: str
    company_slug: str
    job_id: str
    title: str | None = None
    location: str | None = None
    url: str | None = None
    description_md: str | None = None
    published_at: datetime | None = None
    updated_at: datetime | None = None
    # what the ATS sends that the parser does not read (JSON values only)
    extra: dict[str, Any] = field(default_factory=dict, hash=False)

    @property
    def uid(self) -> str:
        return f"{self.ats}:{self.company_slug}:{self.job_id}"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        data = data.copy()
        data.pop("uid", None)

        for name in ("published_at", "updated_at"):
            value = data.get(name)
            if value is not None:
                data[name] = datetime.fromisoformat(value)

        return cls(**data)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for name in ("published_at", "updated_at"):
            if data[name] is not None:
                data[name] = data[name].isoformat()
        return {"uid": self.uid, **{k: v for k, v in data.items() if v is not None}}

    def to_json(
        self,
        ensure_ascii: bool = False,
        indent: int | None = 2,
        separators: tuple[str, str] | None = None,
        sort_keys: bool = False,
    ) -> str:
        return json.dumps(
            self.to_dict(),
            ensure_ascii=ensure_ascii,
            indent=indent,
            separators=separators,
            sort_keys=sort_keys,
        )

    def __repr__(self) -> str:
        return f"Job<{self.uid}>"

    def content_hash(self) -> str:
        canonical = json.dumps(
            self.to_dict(), ensure_ascii=False, separators=(",", ":"), sort_keys=True
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
