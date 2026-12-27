"""完整日线、实录与回算分离、时点检查、后续回撤。"""
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app.main import app
from app.services import market_store as store, market_temp, market_validation


def _days(n):
    start = date(2024, 1, 1)
    return [d.isoformat() for i in range(n * 2) if (d := start + timedelta(days=i)).weekday() < 5][:n]


def test_recorded_never_filled_from_replay_and_next_close_entry(monkeypatch):
    days = _days(68)
    last = days[61]
    closes = dict.fromkeys(days, 100)
    # 信号日价格不可作为涨幅基准。起点之后先涨到 125、再回撤 20%、最后涨 10%。
    closes.update({days[0]: 50, days[8]: 125, last: 110})
    temps = {days[0]: 85, days[1]: 24.9, last: 20, days[-1]: 99}
    snap = {"as_of": last, "_validation_daily": {"closes": closes, "temperatures": temps}}
    history = [
        {"date": days[0], "temp": 25, "updated_at": days[0] + "T21:10:00+08:00"},
        {"date": days[1], "temp": 50, "updated_at": days[2] + "T21:10:00+08:00"},
        {"date": days[2], "temp": 22, "updated_at": days[2] + "T12:10:00+08:00"},
        {"date": last, "temp": 22, "updated_at": last + "T22:10:00+08:00"},
    ]
    monkeypatch.setattr(store, "load_history", lambda: history)
    monkeypatch.setattr(store, "load_snapshot", lambda: snap)
    monkeypatch.setattr(store, "_cached_calendar", lambda: days)
    now = datetime.fromisoformat(last + "T21:15:00+08:00")
    payload = market_validation.validation_payload(60, now)
    assert payload["end"] == last and payload["excluded_records"] == 3
    assert payload["recorded"]["eligible"] == 1
    assert payload["replayed"]["eligible"] == 3 and payload["replayed"]["pending"] == 2
    actual = payload["recorded"]["rows"][1]
    assert actual["count"] == 1 and actual["median_pct"] == 10
    assert actual["positive_pct"] == 100 and actual["worst_drawdown_pct"] == -20
    assert payload["replayed"]["rows"][4]["count"] == 1
    assert payload["replayed"]["rows"][1]["median_pct"] is None
    del closes[days[40]]
    payload = market_validation.validation_payload(60, now)
    assert payload["recorded"]["missing"] == 1 and payload["replayed"]["completed"] == 0
    assert market_validation.validation_payload(240, now)["recorded"]["pending"] == 1


def test_old_charts_cannot_be_used_as_daily_data(monkeypatch):
    days = _days(255)
    snap = {"as_of": days[-1], "full_series": {"dates": days, "close": [1] * len(days)}}
    monkeypatch.setattr(store, "load_snapshot", lambda: snap)
    monkeypatch.setattr(store, "load_history", lambda: [])
    monkeypatch.setattr(store, "_cached_calendar", lambda: days)
    client = TestClient(app)
    response = client.get("/api/market/validation?horizon=240")
    assert response.status_code == 200
    assert "抽样" in response.json()["reason"]
    assert client.get("/api/market/validation?horizon=10").status_code == 422
    monkeypatch.setattr(store, "_cached_calendar", lambda: None)
    assert "日历" in client.get("/api/market/validation").json()["reason"]


def test_temperatures_do_not_depend_on_future_rows():
    days = _days(820)
    data = [{"date": d, "close": 100 + i / 100, "amount": 200 + i, "pe_ttm": i / 100 + 11}
            for i, d in enumerate(days)]
    original = market_temp.temperature_series(market_temp.prepare_context(data[:-4]))
    assert original
    data[-1]["close"] = 100_000
    extended = market_temp.temperature_series(market_temp.prepare_context(data))
    assert original == extended[:-4]


def test_later_refresh_does_not_erase_original_signal(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "MARKET_DIR", tmp_path)
    day = "2024-03-18"
    for stamp, temperature in [(day + "T10:30", 33), (day + "T17:30", 0),
                               (day + "T21:00", 43), ("2024-03-19T07:45", 88)]:
        store.append_history({"as_of": day, "updated_at": stamp + ":00+08:00", "temp": temperature})
    hist = store.load_history()
    assert len(hist) == 1 and hist[0]["temp"] == 88
    now = datetime.fromisoformat("2024-03-19T08:00:00+08:00")
    assert market_validation._recorded(hist, now) == {day: 0}
