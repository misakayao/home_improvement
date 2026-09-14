from app.dashboard import daypart_forecast


def test_full_day_ranges_and_rain_peak():
    hourly = {'time': [f'2026-09-14T{h:02d}:00' for h in range(24)],
              'temperature_2m': list(range(24)), 'precipitation_probability': [h*4 for h in range(24)]}
    rows = daypart_forecast(hourly, 'Asia/Shanghai')
    assert [r['label'] for r in rows] == ['早上', '中午', '晚上']
    assert rows[0]['temperature_min'] == 6 and rows[0]['temperature_max'] == 10
    assert rows[1]['rain_max'] == 60
    assert rows[2]['hours'] == '16–21时' and rows[2]['complete']


def test_missing_is_not_zero_rain():
    rows = daypart_forecast({'time': ['2026-09-14T07:00'], 'temperature_2m': [18]}, 'Asia/Shanghai')
    assert rows[0]['rain_max'] is None and not rows[0]['complete']
    assert daypart_forecast({}, 'Asia/Shanghai') == []
