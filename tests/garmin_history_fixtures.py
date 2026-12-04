"""Garmin JSON as the former Garmin Connect link received it (closed on 4 Dec. 2026): the stored history's shape,
which tests build through app.services.garmin's parsers (the nights, the day summary, a session)."""
from datetime import date, datetime, timedelta, timezone


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def night(day: date, levels: bool = True, readings: bool = True, score: int | None = 82) -> dict:
    """dailySleepData of the night ending on `day`: 23:00 → 06:30 local, the
    athlete 2 h ahead of GMT, with its raw readings every 5 min (heart rate 48
    then 50, HRV 60/64, respiration 14) from 22:30 to 07:00 (the 3 readings
    before 23:00 and the 6 after 06:30 fall outside the main window), and the
    brand fields PaceForge must never read."""
    start, end = datetime.combine(day - timedelta(days=1), datetime.min.time()) + timedelta(hours=23), \
        datetime.combine(day, datetime.min.time()) + timedelta(hours=6, minutes=30)
    gmt = timedelta(hours=2)
    dto = {"calendarDate": day.isoformat(), "sleepTimeSeconds": 25200,
           "sleepStartTimestampLocal": _ms(start), "sleepEndTimestampLocal": _ms(end),
           "sleepStartTimestampGMT": _ms(start - gmt), "sleepEndTimestampGMT": _ms(end - gmt),
           "deepSleepSeconds": 5400, "lightSleepSeconds": 13800, "remSleepSeconds": 6000,
           "awakeSleepSeconds": 1800, "averageRespirationValue": 15.0}
    if score is not None:
        dto["sleepScores"] = {"totalDuration": {"qualifierKey": "EXCELLENT"},
                              "overall": {"value": score, "qualifierKey": "GOOD" if score else None}}
    out = {"dailySleepDTO": dto, "avgOvernightHrv": 99.0, "restingHeartRate": 44, "hrvStatus": "BALANCED",
           "sleepBodyBattery": [{"value": 80}]}
    if readings:
        t0 = start - gmt - timedelta(minutes=30)
        ts = [t0 + timedelta(minutes=5 * i) for i in range(103)]  # 22:30 → 07:00 local
        out["sleepHeartRate"] = [{"value": 48 + 2 * (i % 2), "startGMT": _ms(t)} for i, t in enumerate(ts)]
        out["hrvData"] = [{"value": 60.0 + 4 * (i % 2), "startGMT": _ms(t)} for i, t in enumerate(ts)]
        out["wellnessEpochRespirationDataDTOList"] = [{"startTimeGMT": _ms(t), "respirationValue": 14.0} for t in ts]
    if levels:
        g = start - gmt
        fmt = lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.0")  # noqa: E731
        steps = [(0, 1, 90), (1, 0, 90), (2, 1, 120), (3, 3, 30), (4, 2, 120)]  # (i, level, minutes)
        t, out["sleepLevels"] = g, []
        for _, level, minutes in steps:
            out["sleepLevels"].append({"startGMT": fmt(t), "endGMT": fmt(t + timedelta(minutes=minutes)),
                                       "activityLevel": level})
            t += timedelta(minutes=minutes)
    return out


def summary(day: date, steps: int = 12000) -> dict:
    return {"calendarDate": day.isoformat(), "totalSteps": steps, "totalKilocalories": 2650.0,
            "moderateIntensityMinutes": 20, "vigorousIntensityMinutes": 35, "averageStressLevel": 28,
            "restingHeartRate": 45, "bodyBatteryHighestValue": 88, "bodyBatteryLowestValue": 21,
            "bodyBatteryAtWakeTime": 80}


def activity(gid: int, start: datetime, type_key: str = "running", km: float = 10.0) -> dict:
    return {"activityId": gid, "activityName": "Sortie du matin", "startTimeGMT": start.strftime("%Y-%m-%d %H:%M:%S"),
            "startTimeLocal": (start + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
            "activityType": {"typeKey": type_key}, "distance": km * 1000, "duration": 3000.0,
            "elapsedDuration": 3100.0, "movingDuration": 2950.0, "elevationGain": 120.0,
            "averageSpeed": 3.33, "maxSpeed": 4.8, "averageHR": 148.0, "maxHR": 171.0,
            "averageRunningCadenceInStepsPerMinute": 172.0, "calories": 690.0}
