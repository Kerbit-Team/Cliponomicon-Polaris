"""The ``worker_nodes`` table and the heartbeat that writes it (B-088)."""

from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from app.shared.domain.workers import NodeBeat
from app.shared.infrastructure.workers.nodes import SqlAlchemyWorkerNodes

T0 = datetime(2026, 11, 27, 10, 0, 0)


def _beat(node="a", at=T0, **changes) -> NodeBeat:
    values = dict(node=node, hostname="host", started_at=T0, at=at, processes=2, busy=1,
                  max_processes=3, memory_percent=41.5)
    return NodeBeat(**(values | changes))


@pytest.mark.db
def test_a_heartbeat_creates_then_updates_its_row_and_old_nodes_are_forgotten(session_factory) -> None:
    from app.bootstrap.workers import worker_node_heartbeat

    beat = worker_node_heartbeat(session_factory)
    beat(_beat("old", at=T0 - timedelta(hours=25), stopped=True), T0 - timedelta(hours=24))
    beat(_beat("a"), T0 - timedelta(hours=24))
    beat(_beat("b", at=T0 + timedelta(seconds=5)), T0 - timedelta(hours=24))
    later = T0 + timedelta(hours=1)
    beat(_beat("a", at=later, processes=1, busy=0, memory_percent=None, stopped=True), later - timedelta(hours=24))

    with session_factory() as session:
        nodes = {node.node: node for node in SqlAlchemyWorkerNodes(session).list()}

    assert set(nodes) == {"a", "b"}
    a = nodes["a"]
    assert (a.last_seen_at, a.stopped, a.processes, a.busy, a.memory_percent) == (later, True, 1, 0, None)
    assert (nodes["b"].stopped, nodes["b"].memory_percent) == (False, 41.5)


@pytest.mark.db
def test_a_node_that_comes_back_is_running_again(session) -> None:
    nodes = SqlAlchemyWorkerNodes(session)
    nodes.save(_beat(stopped=True))
    nodes.save(_beat(at=T0 + timedelta(seconds=10)))

    assert [node.stopped for node in nodes.list()] == [False]


@pytest.mark.db
def test_the_heartbeat_settings_reach_the_supervisor(configure) -> None:
    from app.bootstrap.workers import SupervisorSettings, node_down_after_seconds, supervisor_config

    configure(SupervisorSettings, heartbeat_seconds=5, down_after_seconds=20, node_retention_hours=2)

    config = supervisor_config()
    assert (config.heartbeat_seconds, config.node_retention_seconds, node_down_after_seconds()) == (5, 7200, 20)
    with pytest.raises(ValidationError):
        SupervisorSettings(heartbeat_seconds=30, down_after_seconds=30)
