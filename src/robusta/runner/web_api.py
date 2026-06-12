import logging
import time
from typing import List

import requests
from requests.exceptions import HTTPError

from robusta.core.model.env_vars import PORT
from robusta.core.model.helm_release import HelmRelease


class WebApi:

    @staticmethod
    def __post(url: str, data: dict, retries=1, timeout_delay=1):
        response = None
        last_exception = None

        for attempt in range(retries):
            try:
                response = requests.post(url, json=data)
                if response.status_code == 200:
                    return response
                if response.status_code >= 500:
                    logging.warning(
                        f"Request to {url} returned {response.status_code}, "
                        f"attempt {attempt + 1}/{retries}"
                    )
                else:
                    return response
            except requests.exceptions.RequestException as e:
                last_exception = e
                logging.warning(
                    f"Request to {url} failed: {e}, "
                    f"attempt {attempt + 1}/{retries}"
                )

            if attempt < retries - 1:
                time.sleep(timeout_delay)

        if response is not None:
            return response
        raise last_exception

    @staticmethod
    def run_manual_action(action_name: str, action_params=None, sinks=None, retries=1, timeout_delay=1):
        if sinks is None:
            sinks = []
        if action_params is None:
            action_params = {"annotation": None}
        status_code = -1

        manual_action_url = f"http://127.0.0.1:{PORT}/api/trigger"
        data = {
            "action_name": action_name,
            "action_params": action_params,
            "sinks": sinks,
        }

        try:
            response = WebApi.__post(url=manual_action_url, data=data, retries=retries, timeout_delay=timeout_delay)
            status_code = response.status_code
        except HTTPError as e:
            status_code = e.response.status_code

            logging.error(
                f"Failed to run manual action \naction_name:{action_name}\n"
                f"Reason: {e.response.reason}\nStatus Code{status_code}"
            )
        except Exception:
            logging.error("Error sending manual action request", exc_info=True)

        return status_code

    @staticmethod
    def send_helm_release_events(release_data: List[HelmRelease], retries=1, timeout_delay=1):
        status_code = -1

        url = f"http://127.0.0.1:{PORT}/api/helm-releases"
        data = {
            "data": HelmRelease.list_to_dict(release_data),
        }

        try:
            response = WebApi.__post(url=url, data=data, retries=retries, timeout_delay=timeout_delay)
            status_code = response.status_code
        except HTTPError as e:
            status_code = e.response.status_code

            logging.error(
                f"Failed to send helm release events\n"
                f"Reason: {e.response.reason}\nStatus Code{status_code}"
            )
        except Exception:
            logging.error("Error sending helm release events request", exc_info=True)

        return status_code
