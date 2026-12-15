-- Every race and sprint has exactly one winner.
select session_id, count(*) filter (where position = 1) as winners
from {{ ref('stg_race_results') }}
group by session_id
having count(*) filter (where position = 1) <> 1
