-- Qualifying head to head: each driver against their teammate in the same session.
with best as (
    select session_id, driver_code, team_name, best_s, position
    from {{ ref('stg_qualifying_results') }}
    where best_s is not null
)
select
    a.session_id,
    s.year,
    s.round_number,
    s.session_code,
    a.team_name,
    a.driver_code,
    b.driver_code as teammate_code,
    a.position,
    b.position as teammate_position,
    a.best_s,
    b.best_s as teammate_best_s,
    round(a.best_s - b.best_s, 3) as gap_to_teammate_s,
    a.position < b.position as beat_teammate
from best a
join best b
    on a.session_id = b.session_id and a.team_name = b.team_name and a.driver_code <> b.driver_code
join {{ ref('dim_sessions') }} s on s.session_id = a.session_id
