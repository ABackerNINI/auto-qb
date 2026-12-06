"""test_traffic_sample_events_defensive 测试计划: 事件源修正帧防御弧定向补测(覆盖债 top-up,
issue 26-12-06-0925-test-coverage-debt-99-26)。纯函数 + 份额回调替身, 不起线程不触宿主能力。

## 测试计划(每个测试函数一条)
- test_ev_process_obs_cov_missing_slot_skips_correction: 份额槽不在项面覆盖表(不可达防御面)——
  注入记录器产出无 cov 的槽键, 该份额不折修正点、台账不误入账, 其余系列点照常
- test_ev_process_obs_ledger_cap_evicts_oldest: 派发值台账超 _EV_CORRECTION_SLOT_CAP x 2
  淘汰最老 ts, 新槽照常入账, 修正点仍随点返回
- test_ev_close_run_lookback_fallback_default: 游程锚龄超 24h 且无 z 游程快照 -> 缺省单段回退
  (对跨 span + 收口覆盖, 空项面无修正落点), 游程在本槽重锚
- test_ev_fix_value_defensive_branches: 定影单点防御弧 —— delta None + broke -> None(断链不造 0),
  零覆盖 -> 0(不归因), 常规路径逐式不变
"""
import auto_qb.core.modules.traffic_sample_events as events_mod
from auto_qb.core.modules.traffic_sample_events import (
    _ev_fix_value,
    _ev_process_obs,
    _EvChain,
)


def test_ev_process_obs_cov_missing_slot_skips_correction(monkeypatch):
    chain = _EvChain()
    chain.dl.reset(100, 10.0)
    for slot in (20.0, 21.0, 22.0):
        chain.dl.push_item(slot, 1000, True)

    def _bogus_recorder(rec):
        def _add(_key, _d, share):
            rec[999.0] = [share, 0]

        return _add

    monkeypatch.setattr(events_mod, "_ev_share_recorder", _bogus_recorder)
    corrections = []
    point = _ev_process_obs(chain, "z", 30.0, 200, 0, (29.0, 100, 0), 1.0, None, corrections)

    assert point == {"t": 30.0, "dl": 5, "up": 0}
    assert corrections == []
    assert 999.0 not in chain.ledger


def test_ev_process_obs_ledger_cap_evicts_oldest():
    chain = _EvChain()
    chain.dl.reset(100, 10.0)
    chain.dl.push_item(999.0, 1000, True)
    chain.ledger = {float(i): [0, 0] for i in range(512)}

    corrections = []
    _ev_process_obs(chain, "z", 30.0, 200, 0, (29.0, 100, 0), 1.0, None, corrections)

    assert 0.0 not in chain.ledger
    assert len(chain.ledger) == 512
    assert chain.ledger[999.0] == [5, 0]
    assert len(corrections) == 1
    assert corrections[0]["t"] == 999.0


def test_ev_close_run_lookback_fallback_default():
    chain = _EvChain()
    chain.dl.reset(100, 0.0)  # 锚龄 90000s >> 24h 回看界
    corrections = []

    point = _ev_process_obs(chain, "r", 90_000.0, 200, 0, (89_999.0, 100, 0), 1.0, None, corrections)

    assert point["t"] == 90_000.0
    assert chain.dl.value == 200
    assert chain.dl.anchor_ts == 90_000.0
    assert not chain.dl.items
    assert corrections == []


def test_ev_fix_value_defensive_branches():
    assert _ev_fix_value(None, 1000, True) is None
    assert _ev_fix_value(5, 0, False) == 0
    assert _ev_fix_value(5, 1000, False) == 5
