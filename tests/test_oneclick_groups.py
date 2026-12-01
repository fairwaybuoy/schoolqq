from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from windows.oneclick import workflow
from windows.oneclick.napcat import BridgeError


def logged_in(monkeypatch, replies):
    clock = [100.0]
    monkeypatch.setattr(workflow.time, 'monotonic', lambda: clock[0])
    bridge = Mock()
    bridge.exited.return_value = False
    bridge.status.return_value = {'isLogin': True}
    bridge.action.side_effect = replies
    return workflow.Workflow(bridge), clock


GROUP = {'group_id': 12345, 'group_name': '测试群'}


def test_delayed_group_list_appears_without_another_login(monkeypatch):
    flow, clock = logged_in(monkeypatch, [[], [GROUP]])
    flow.tick()
    assert flow.stage == 'groups'
    assert flow.status()['group_list_state'] == 'loading'
    assert not flow.groups
    flow.tick()
    assert flow.bridge.action.call_count == 1
    clock[0] += 10
    flow.tick()
    assert flow.status()['groups'] == [{'id': '12345', 'name': '测试群'}]
    assert flow.status()['group_list_state'] == 'ready'
    clock[0] += 70
    flow.tick()
    assert flow.bridge.login.call_count == 1
    assert flow.bridge.action.call_count == 2
    for call in flow.bridge.action.call_args_list:
        assert call.args[1:] == ('get_group_list',)
        assert call.kwargs == {'no_cache': True}


def test_empty_list_keeps_retrying_and_manual_refresh_is_immediate(monkeypatch):
    flow, clock = logged_in(monkeypatch, [[], [], [], [], [GROUP]])
    for _ in range(4):
        clock[0] += 60
        flow.tick()
    assert flow.status()['group_list_state'] == 'empty'
    with pytest.raises(HTTPException):
        flow.select(['12345'])
    assert flow.bridge.action.call_count == 4
    flow.refresh_groups()
    flow.tick()
    assert flow.status()['group_list_state'] == 'ready'
    assert list(flow.groups) == ['12345']


@pytest.mark.parametrize('broken', [None, [{}], BridgeError('暂未就绪')])
def test_group_service_error_recovers_without_treating_account_as_empty(monkeypatch, broken):
    flow, clock = logged_in(monkeypatch, [broken, [GROUP]])
    flow.tick()
    assert flow.stage == 'groups'
    assert flow.status()['group_list_state'] == 'error'
    clock[0] += 60
    flow.tick()
    assert flow.status()['group_list_state'] == 'ready'
    assert list(flow.groups) == ['12345']
