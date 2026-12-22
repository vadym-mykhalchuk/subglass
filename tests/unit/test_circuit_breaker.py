import pytest

from subglass.contracts.models import PipelineHealthEvent, SentinelStyle
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider


class Fake:
    def __init__(self, provider_id: str, style: SentinelStyle) -> None:
        self.provider_id = provider_id
        self.sentinel_style: SentinelStyle = style
        self.fail = False
        self.calls: list[str] = []

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        self.calls.append(text)
        if self.fail:
            raise TimeoutError
        return self.provider_id


class Rig:
    def __init__(self, health: list[PipelineHealthEvent]) -> None:
        self.now = 0.0
        self.cloud = Fake("cloud", "xml_keep")
        self.local = Fake("local", "nmt_token")
        self.breaker = CircuitBreakerTranslationProvider(
            self.cloud, self.local, health.append, lambda: self.now
        )

    def call(self, at: float) -> str:
        self.now = at
        return self.breaker.translate('a &lt; <keep id="0">C++</keep>', "en", "uk")


@pytest.fixture
def rig(health: list[PipelineHealthEvent]) -> Rig:
    return Rig(health)


def test_three_failures_in_the_window_open_the_circuit(
    rig: Rig, health: list[PipelineHealthEvent]
) -> None:
    assert rig.call(0) == "cloud"
    rig.cloud.fail = True
    assert [rig.call(t) for t in (1, 10, 20)] == ["local"] * 3
    assert rig.breaker.is_open
    assert [e.code for e in health] == ["MT_PROVIDER_FALLBACK"]
    assert rig.breaker.provider_id == "local"
    calls = len(rig.cloud.calls)
    rig.call(79)
    assert len(rig.cloud.calls) == calls  # no cloud traffic while open


def test_local_model_gets_its_own_sentinel_style(rig: Rig) -> None:
    rig.cloud.fail = True
    rig.call(0)
    assert rig.local.calls == ["a < GLOSS00"]


def test_slow_trickle_of_failures_does_not_open(rig: Rig) -> None:
    rig.cloud.fail = True
    for at in (0, 20, 40, 60, 80):
        assert rig.call(at) == "local"
    assert not rig.breaker.is_open


def test_half_open_probe(rig: Rig, health: list[PipelineHealthEvent]) -> None:
    rig.cloud.fail = True
    for at in (0, 1, 2):
        rig.call(at)
    assert rig.call(63) == "local"  # the probe fails, so the circuit stays open
    assert rig.breaker.is_open
    rig.cloud.fail = False
    assert rig.call(100) == "local"
    assert rig.call(124) == "cloud"
    assert not rig.breaker.is_open
    assert len(health) == 1
