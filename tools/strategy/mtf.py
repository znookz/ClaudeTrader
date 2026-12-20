import pandas as pd

TIME_UNIT = "ns"


def attach_closed_bars(
    base: pd.DataFrame,
    higher: pd.DataFrame,
    base_hours: float,
    higher_hours: float,
    columns: list[str],
) -> pd.DataFrame:
    """base (H4) の各 bar の終値時点で『すでに確定している』直近の higher (D1) bar の columns を付ける。
    D1 bar は time + higher_hours に確定する。形成中の日足は使わない。
    戻り値は base と同じ index。"""
    left = pd.DataFrame(
        {"decision_time": (base["time"] + pd.Timedelta(hours=base_hours)).dt.as_unit(TIME_UNIT)}
    )
    right = higher[["time", *columns]].copy()
    right["available_time"] = (right["time"] + pd.Timedelta(hours=higher_hours)).dt.as_unit(TIME_UNIT)
    right = right.drop(columns="time").sort_values("available_time")

    merged = pd.merge_asof(
        left.reset_index(), right, left_on="decision_time", right_on="available_time", direction="backward"
    ).set_index("index")
    merged.index.name = base.index.name
    return merged[columns]
