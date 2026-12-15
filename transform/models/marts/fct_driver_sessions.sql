-- One row per driver per session: pace and the official result side by side.
with pace as (
    select
        session_id,
        driver_code,
        count(*) as laps,
        count(*) filter (where is_valid) as valid_laps,
        min(lap_time_s) filter (where is_valid) as best_lap_s,
        median(lap_time_s) filter (where is_valid and is_green and not is_pit_lap and not is_red_flag) as median_green_lap_s
    from {{ ref('stg_laps') }}
    group by all
),
results as (
    select session_id, driver_code, position, grid_position, points, status, is_classified, is_finisher
    from {{ ref('stg_race_results') }}
    union all
    select session_id, driver_code, position, null, 0, null, true, null
    from {{ ref('stg_qualifying_results') }}
)
select
    s.session_id,
    s.year,
    s.round_number,
    s.session_code,
    s.session_type,
    d.driver_code,
    d.team_name,
    coalesce(p.laps, 0) as laps,
    coalesce(p.valid_laps, 0) as valid_laps,
    p.best_lap_s,
    p.best_lap_s - min(p.best_lap_s) over (partition by s.session_id) as gap_to_fastest_s,
    rank() over (partition by s.session_id order by p.best_lap_s nulls last) as fastest_lap_rank,
    p.median_green_lap_s,
    r.position as result_position,
    r.grid_position,
    r.grid_position - r.position as positions_gained,
    coalesce(r.points, 0) as points,
    r.status as result_status
from {{ ref('stg_drivers') }} d
join {{ ref('dim_sessions') }} s using (session_id)
left join pace p using (session_id, driver_code)
left join results r using (session_id, driver_code)
