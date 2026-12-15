-- classifiedPosition is a number, or R (retired), D (disqualified), W (withdrawn / did not start).
select
    {{ session_id() }} as session_id,
    year::integer as year,
    round as round_id,
    session as session_code,
    driverCode as driver_code,
    teamName as team_name,
    position,
    gridPosition as grid_position,
    status,
    coalesce(points, 0) as points,
    classifiedPosition as classified_position,
    regexp_matches(classifiedPosition, '^[0-9]+$') as is_classified,
    status in ('Finished', 'Lapped') as is_finisher,
    lapsCompleted as laps_completed,
    time as race_time_s
from {{ source('silver', 'race_results') }}
