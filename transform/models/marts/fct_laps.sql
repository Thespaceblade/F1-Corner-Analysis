-- Valid laps with the gaps an analyst usually wants next to them.
with laps as (
    select l.*, d.team_name
    from {{ ref('stg_laps') }} l
    left join {{ ref('stg_drivers') }} d using (session_id, driver_code)
    where l.is_valid
)
select
    session_id,
    year,
    round_id,
    session_code,
    driver_code,
    team_name,
    lap_number,
    stint,
    compound,
    tyre_life,
    lap_time_s,
    sector1_s,
    sector2_s,
    sector3_s,
    is_green,
    is_pit_lap,
    lap_time_s - min(lap_time_s) over (partition by session_id) as gap_to_session_best_s,
    lap_time_s - min(lap_time_s) over (partition by session_id, driver_code) as gap_to_own_best_s,
    round(100 * lap_time_s / min(lap_time_s) over (partition by session_id), 3) as pct_of_session_best
from laps
