-- Season calendars from public/data/calendarYYYY.json: round number, date label, sprint flag.
with files as (
    select year, unnest(rounds) as r
    from read_json('{{ var("calendar_glob") }}', union_by_name = true)
)
select
    year::integer as year,
    r.id as round_id,
    r.round::integer as round_number,
    r.name as event_name,
    r.country as country,
    r.location as location,
    r.date as date_label,
    coalesce(r.sprint, false) as has_sprint,
    r.status as calendar_status
from files
