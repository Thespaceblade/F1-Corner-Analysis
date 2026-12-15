-- Cleaning rules for corner passes:
--   * drop passes with no mapped corner number (older sessions only)
--   * drop impossible readings: an apex under 20 km/h (the slowest F1 hairpin
--     is about 45 km/h) or a corner taking longer than 20 s (telemetry gaps,
--     red flags, cars stopped on track)
select
    {{ session_id() }} as session_id,
    year::integer as year,
    round as round_id,
    session as session_code,
    driver as driver_code,
    lapNumber as lap_number,
    cornerNumber as corner_number,
    detectedCornerIndex as detected_corner_index,
    cornerType as corner_type,
    entrySpeed as entry_speed_kph,
    apexSpeed as apex_speed_kph,
    exitSpeed as exit_speed_kph,
    minSpeed as min_speed_kph,
    cornerTime as corner_time_s,
    brakingDistance as braking_distance_m,
    accelerationDistance as acceleration_distance_m,
    apexDistance as apex_distance_m
from {{ source('silver', 'corners') }}
where cornerNumber is not null
  and apexSpeed >= 20
  and cornerTime <= 20
