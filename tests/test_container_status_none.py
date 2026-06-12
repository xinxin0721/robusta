"""Tests for triggers handling None containerStatuses / initContainerStatuses."""
from unittest.mock import MagicMock, patch, PropertyMock

import pytest
from hikaru.model.rel_1_26 import (
    ContainerState,
    ContainerStateWaiting,
    ContainerStateRunning,
    ContainerStateTerminated,
    ContainerStatus,
    ObjectMeta,
    Pod,
    PodStatus,
)

from robusta.core.triggers.pod_crash_loop_trigger import PodCrashLoopTrigger
from robusta.core.triggers.pod_image_pull_backoff import PodImagePullBackoffTrigger
from robusta.core.triggers.pod_oom_killed_trigger import PodOOMKilledTrigger
from robusta.core.triggers.container_oom_killed_trigger import ContainerOOMKilledTrigger


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_container_status(name="app", restart_count=0, waiting_reason=None, terminated_reason=None):
    waiting = ContainerStateWaiting(reason=waiting_reason) if waiting_reason else None
    terminated = ContainerStateTerminated(reason=terminated_reason, exitCode=137) if terminated_reason else None
    running = ContainerStateRunning() if not waiting and not terminated else None
    return ContainerStatus(
        name=name,
        image="img:latest",
        imageID="sha256:abc",
        ready=False,
        restartCount=restart_count,
        state=ContainerState(waiting=waiting, terminated=terminated, running=running),
    )


def _make_pod(container_statuses=None, init_container_statuses=None, name="test-pod", namespace="default"):
    """Build a Pod with explicit control over status list presence."""
    return Pod(
        metadata=ObjectMeta(name=name, namespace=namespace),
        status=PodStatus(
            containerStatuses=container_statuses,
            initContainerStatuses=init_container_statuses,
        ),
    )


# ===================================================================
# PodOOMKilledTrigger  &  ContainerOOMKilledTrigger
# These expose get_relevant_oomkilled_container_statuses(pod) directly.
# ===================================================================

class TestPodOOMKilledTriggerNoneStatuses:
    """PodOOMKilledTrigger.get_relevant_oomkilled_container_statuses with missing lists."""

    def _trigger(self):
        return PodOOMKilledTrigger()

    def test_only_container_statuses(self):
        cs = _make_container_status("app", terminated_reason="OOMKilled")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=None)
        result = self._trigger().get_relevant_oomkilled_container_statuses(pod)
        assert result == [cs]

    def test_only_init_container_statuses(self):
        ics = _make_container_status("init", terminated_reason="OOMKilled")
        pod = _make_pod(container_statuses=None, init_container_statuses=[ics])
        result = self._trigger().get_relevant_oomkilled_container_statuses(pod)
        assert result == [ics]

    def test_both_none(self):
        pod = _make_pod(container_statuses=None, init_container_statuses=None)
        result = self._trigger().get_relevant_oomkilled_container_statuses(pod)
        assert result == []

    def test_both_present(self):
        cs = _make_container_status("app", terminated_reason="OOMKilled")
        ics = _make_container_status("init", terminated_reason="OOMKilled")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=[ics])
        result = self._trigger().get_relevant_oomkilled_container_statuses(pod)
        assert result == [cs, ics]


class TestContainerOOMKilledTriggerNoneStatuses:
    """ContainerOOMKilledTrigger with missing lists + exclude semantics."""

    def _trigger(self, exclude=None):
        return ContainerOOMKilledTrigger(exclude=exclude)

    def test_only_container_statuses(self):
        cs = _make_container_status("app")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=None)
        result = self._trigger().get_relevant_oomkilled_container_statuses(pod)
        assert result == [cs]

    def test_only_init_container_statuses(self):
        ics = _make_container_status("init")
        pod = _make_pod(container_statuses=None, init_container_statuses=[ics])
        result = self._trigger().get_relevant_oomkilled_container_statuses(pod)
        assert result == [ics]

    def test_both_none(self):
        pod = _make_pod(container_statuses=None, init_container_statuses=None)
        result = self._trigger().get_relevant_oomkilled_container_statuses(pod)
        assert result == []

    def test_exclude_filters_by_name(self):
        """Existing exclude semantics must be preserved."""
        cs = _make_container_status("sidecar")
        kept = _make_container_status("app")
        pod = _make_pod(container_statuses=[cs, kept], init_container_statuses=None)
        result = self._trigger(exclude=[{"name": "sidecar"}]).get_relevant_oomkilled_container_statuses(pod)
        assert result == [kept]

    def test_exclude_with_none_init(self):
        cs = _make_container_status("sidecar")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=None)
        result = self._trigger(exclude=[{"name": "sidecar"}]).get_relevant_oomkilled_container_statuses(pod)
        assert result == []


# ===================================================================
# PodCrashLoopTrigger  &  PodImagePullBackoffTrigger
# should_fire() requires event infrastructure; mock the chain to
# exercise the containerStatuses concatenation inside.
# ===================================================================

def _patch_should_fire(trigger, pod):
    """Set up mocks so trigger.should_fire() reaches the status concatenation."""
    from robusta.integrations.kubernetes.base_triggers import K8sTriggerEvent
    from robusta.integrations.kubernetes.autogenerated.triggers import PodChangeEvent

    mock_event = MagicMock(spec=K8sTriggerEvent)
    mock_change_event = MagicMock(spec=PodChangeEvent)
    mock_change_event.get_pod.return_value = pod

    with patch("robusta.integrations.kubernetes.autogenerated.triggers.PodUpdateTrigger.should_fire", return_value=True), \
         patch.object(type(trigger), "build_execution_event", return_value=mock_change_event), \
         patch("robusta.utils.rate_limiter.RateLimiter.mark_and_test", return_value=True):
        return trigger.should_fire(mock_event, "test_playbook", {})


class TestPodCrashLoopTriggerNoneStatuses:
    def _trigger(self, restart_count=1):
        return PodCrashLoopTrigger(restart_count=restart_count)

    def test_only_container_statuses(self):
        cs = _make_container_status("app", restart_count=3, waiting_reason="CrashLoopBackOff")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=None)
        assert _patch_should_fire(self._trigger(), pod) is True

    def test_only_init_container_statuses(self):
        ics = _make_container_status("init", restart_count=5, waiting_reason="CrashLoopBackOff")
        pod = _make_pod(container_statuses=None, init_container_statuses=[ics])
        assert _patch_should_fire(self._trigger(), pod) is True

    def test_both_none(self):
        pod = _make_pod(container_statuses=None, init_container_statuses=None)
        assert _patch_should_fire(self._trigger(), pod) is False

    def test_restart_count_threshold(self):
        """restart_count semantics: only fires when restartCount >= threshold."""
        cs = _make_container_status("app", restart_count=1, waiting_reason="CrashLoopBackOff")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=None)
        assert _patch_should_fire(self._trigger(restart_count=5), pod) is False

    def test_restart_count_met(self):
        cs = _make_container_status("app", restart_count=5, waiting_reason="CrashLoopBackOff")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=None)
        assert _patch_should_fire(self._trigger(restart_count=5), pod) is True


class TestPodImagePullBackoffTriggerNoneStatuses:
    def _trigger(self, fire_delay=0):
        return PodImagePullBackoffTrigger(fire_delay=fire_delay)

    def test_only_container_statuses(self):
        cs = _make_container_status("app", waiting_reason="ImagePullBackOff")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=None)
        assert _patch_should_fire(self._trigger(), pod) is True

    def test_only_init_container_statuses(self):
        ics = _make_container_status("init", waiting_reason="ImagePullBackOff")
        pod = _make_pod(container_statuses=None, init_container_statuses=[ics])
        assert _patch_should_fire(self._trigger(), pod) is True

    def test_both_none(self):
        pod = _make_pod(container_statuses=None, init_container_statuses=None)
        assert _patch_should_fire(self._trigger(), pod) is False

    def test_fire_delay_blocks_early(self):
        """fire_delay semantics preserved: should not fire if pod is too young."""
        cs = _make_container_status("app", waiting_reason="ImagePullBackOff")
        pod = _make_pod(container_statuses=[cs], init_container_statuses=None)
        # fire_delay=999999 means pod must run 999999s before firing
        assert _patch_should_fire(self._trigger(fire_delay=999999), pod) is False
