-- One row per session. Keys get readable names; the event struct is flattened.
select
    {{ session_id() }} as session_id,
    year::integer as year,
    round as round_id,
    session as session_code,
    event.name as event_name,
    event.country as country,
    status,
    totalLapCount as total_laps,
    validLapCount as valid_laps,
    outlierLapCount as outlier_laps,
    try_cast(generatedAt as timestamptz) as generated_at
from {{ source('silver', 'sessions') }}
