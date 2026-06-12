from typing import List, Optional

from robusta.core.sinks.sink_base_params import SinkBaseParams
from robusta.core.sinks.sink_config import SinkConfigBase


class OpsGenieSinkParams(SinkBaseParams):
    api_key: str
    teams: List[str] = []
    default_team: Optional[str] = None
    tags: List[str] = []
    host: Optional[str] = None  # NOTE: If None, the default value will be used from opsgenie_sdk
    extra_details_labels: Optional[bool] = False
    extra_details_allowlist: Optional[List[str]] = []  # e.g. ["labels.team", "labels.env", "annotations.runbook"]

    @classmethod
    def _get_sink_type(cls):
        return "opsgenie"


class OpsGenieSinkConfigWrapper(SinkConfigBase):
    opsgenie_sink: OpsGenieSinkParams

    def get_params(self) -> SinkBaseParams:
        return self.opsgenie_sink
