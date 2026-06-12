from typing import Optional

from pydantic import SecretStr, validator

from robusta.core.sinks.sink_base_params import SinkBaseParams
from robusta.core.sinks.sink_config import SinkConfigBase


class WebhookSinkParams(SinkBaseParams):
    url: str
    size_limit: int = 4096
    authorization: SecretStr = None
    format: str = "text"
    slack_webhook: bool = False
    timeout: Optional[float] = None
    retries: int = 0

    @validator("retries")
    def retries_non_negative(cls, v):
        if v < 0:
            raise ValueError("retries must be >= 0")
        return v

    @validator("timeout")
    def timeout_positive(cls, v):
        if v is not None and v <= 0:
            raise ValueError("timeout must be > 0")
        return v

    @classmethod
    def _get_sink_type(cls):
        return "webhook"


class WebhookSinkConfigWrapper(SinkConfigBase):
    webhook_sink: WebhookSinkParams

    def get_params(self) -> SinkBaseParams:
        return self.webhook_sink
