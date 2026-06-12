import logging
import time
from typing import List

import requests
from requests.exceptions import RequestException

from robusta.core.model.env_vars import PORT
from robusta.core.model.helm_release import HelmRelease


class WebApi:

    @staticmethod
    def __post(url: str, data: dict, retries=1, timeout_delay=1) -> int:
        """
        POST with retry on connection errors and 5xx responses.
        Returns HTTP status code on success, or -1 if no response was received.
        4xx responses are returned immediately without retrying.
        """
        response = None

        for attempt in range(retries):
            try:
                response = requests.post(url, json=data, timeout=timeout_delay)
                status_code = response.status_code
                if status_code == 200:
                    return status_code
                if status_code >= 500:
                    # Server error: retry
                    logging.warning(
                        f"Request to {url} returned {status_code} (attempt {attempt + 1}/{retries})"
                    )
                else:
                    # Client error (4xx): don't retry
                    return status_code
            except RequestException as e:
                logging.warning(
                    f"Request to {url} failed: {e} (attempt {attempt + 1}/{retries})"
                )

            time.sleep(timeout_delay)

        return response.status_code if response is not None else -1

    @staticmethod
    def run_manual_action(action_name: str, action_params=None, sinks=None, retries=1, timeout_delay=1) -> int:
        if sinks is None:
            sinks = []
        if action_params is None:
            action_params = {"annotation": None}

        url = f"http://127.0.0.1:{PORT}/api/trigger"
        data = {
            "action_name": action_name,
            "action_params": action_params,
            "sinks": sinks,
        }

        try:
            return WebApi.__post(url=url, data=data, retries=retries, timeout_delay=timeout_delay)
        except Exception:
            logging.error("Error sending manual action request", exc_info=True)
            return -1

    @staticmethod
    def send_helm_release_events(release_data: List[HelmRelease], retries=1, timeout_delay=1) -> int:
        url = f"http://127.0.0.1:{PORT}/api/helm-releases"
        data = {
            "data": HelmRelease.list_to_dict(release_data),
        }

        try:
            return WebApi.__post(url=url, data=data, retries=retries, timeout_delay=timeout_delay)
        except Exception:
            logging.error("Error sending helm release events request", exc_info=True)
            return -1
