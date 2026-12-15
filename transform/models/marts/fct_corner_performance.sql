-- Per session, driver and corner: how fast and how consistent.
-- Medians, because the corner detector still splits some braking zones into
-- several passes (see the xfail test in tests/python).
with passes as (
    select * from {{ ref('stg_corners') }}
),
agg as (
    select
        session_id,
        year,
        round_id,
        session_code,
        driver_code,
        corner_number,
        any_value(corner_type) as corner_type,
        count(*) as passes,
        median(apex_speed_kph) as median_apex_speed_kph,
        max(min_speed_kph) as best_min_speed_kph,
        median(entry_speed_kph) as median_entry_speed_kph,
        median(exit_speed_kph) as median_exit_speed_kph,
        median(corner_time_s) as median_corner_time_s,
        median(braking_distance_m) as median_braking_distance_m,
        stddev_samp(apex_speed_kph) as apex_speed_stddev_kph
    from passes
    group by all
)
select
    *,
    median_apex_speed_kph - max(median_apex_speed_kph) over (partition by session_id, corner_number) as apex_delta_to_best_kph,
    rank() over (partition by session_id, corner_number order by median_apex_speed_kph desc) as apex_speed_rank
from agg
