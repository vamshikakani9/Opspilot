"""Data models for usage tracking."""
from dataclasses import asdict, dataclass
from datetime import datetime


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_creation_tokens

    def __add__(self, o: "TokenUsage") -> "TokenUsage":
        return TokenUsage(self.input_tokens + o.input_tokens, self.output_tokens + o.output_tokens,
                          self.cache_read_tokens + o.cache_read_tokens,
                          self.cache_creation_tokens + o.cache_creation_tokens)


@dataclass
class CostBreakdown:
    input_usd: float = 0.0
    output_usd: float = 0.0
    cache_read_usd: float = 0.0
    cache_creation_usd: float = 0.0
    pricing_known: bool = True

    @property
    def total_usd(self) -> float:
        return self.input_usd + self.output_usd + self.cache_read_usd + self.cache_creation_usd


@dataclass
class UsageRecord:
    feature: str
    model: str
    tokens: TokenUsage
    cost: CostBreakdown
    latency_ms: int
    status: str                      # "ok" | "error"
    error: str | None = None
    request_id: str | None = None
    created_at: datetime | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["total_tokens"] = self.tokens.total_tokens
        d["cost_usd"] = round(self.cost.total_usd, 6)
        return d


# Row-shape reference for the api_usage table (see db/migrations/002_usage.sql).
API_USAGE_COLUMNS = (
    "feature", "model", "input_tokens", "output_tokens", "cache_read_tokens",
    "cache_creation_tokens", "total_tokens", "cost_usd", "latency_ms", "status", "error", "request_id",
)
