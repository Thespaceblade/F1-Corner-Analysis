-- Every session in the dataset with its place in the season.
select
    s.session_id,
    s.year,
    s.round_id,
    c.round_number,
    s.session_code,
    case s.session_code
        when 'R' then 'race'
        when 'S' then 'sprint'
        when 'Q' then 'qualifying'
        when 'SQ' then 'sprint_qualifying'
        when 'SS' then 'sprint_qualifying'
        else 'practice'
    end as session_type,
    coalesce(c.event_name, s.event_name) as event_name,
    coalesce(c.country, s.country) as country,
    c.location,
    c.date_label,
    c.has_sprint,
    s.status,
    s.total_laps,
    s.valid_laps,
    s.outlier_laps,
    (select count(*) from {{ ref('stg_drivers') }} d where d.session_id = s.session_id) as drivers,
    s.generated_at
from {{ ref('stg_sessions') }} s
left join {{ ref('stg_calendar') }} c
    on c.year = s.year and c.round_id = s.round_id
