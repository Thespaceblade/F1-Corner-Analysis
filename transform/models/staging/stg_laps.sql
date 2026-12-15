-- Cleaning rules for laps:
--   * compound spelled one way, unknowns become null
--   * green = track status "1" for the whole lap (FastF1 concatenates codes)
--   * pit_lap = in-lap or out-lap; red_flag laps are marked so pace models can skip them
select
    {{ session_id() }} as session_id,
    year::integer as year,
    round as round_id,
    session as session_code,
    driver as driver_code,
    lapNumber as lap_number,
    stint,
    {{ clean_compound('compound') }} as compound,
    tyreLife as tyre_life,
    lapTimeSeconds as lap_time_s,
    sessionTimeSeconds as session_time_s,
    sectorTimesSeconds[1] as sector1_s,
    sectorTimesSeconds[2] as sector2_s,
    sectorTimesSeconds[3] as sector3_s,
    isPersonalBest as is_personal_best,
    trackStatus as track_status,
    coalesce(isValid, false) and lapTimeSeconds is not null as is_valid,
    trackStatus = '1' as is_green,
    list_has_any(flags, ['in-lap', 'out-lap']) as is_pit_lap,
    list_contains(flags, 'red-flag') as is_red_flag,
    list_contains(flags, 'deleted') as is_deleted,
    flags
from {{ source('silver', 'laps') }}
