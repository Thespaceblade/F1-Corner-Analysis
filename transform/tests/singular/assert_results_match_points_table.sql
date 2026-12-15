-- A race winner scores 25 points (26 in 2024 with the fastest lap point),
-- a sprint winner 8. Catches a results feed that shifted columns.
select session_id, session_code, points
from {{ ref('stg_race_results') }}
where position = 1
  and not (
      (session_code = 'R' and points in (25, 26))
      or (session_code = 'S' and points = 8)
  )
