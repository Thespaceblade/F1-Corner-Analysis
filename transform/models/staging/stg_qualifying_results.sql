select
    {{ session_id() }} as session_id,
    year::integer as year,
    round as round_id,
    session as session_code,
    driverCode as driver_code,
    teamName as team_name,
    position,
    q1Time as q1_s,
    q2Time as q2_s,
    q3Time as q3_s,
    least(q1Time, q2Time, q3Time) as best_s
from {{ source('silver', 'qualifying_results') }}
