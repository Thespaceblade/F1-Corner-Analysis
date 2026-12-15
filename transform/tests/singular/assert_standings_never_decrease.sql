-- Championship points can only go up from one round to the next.
select *
from (
    select
        year, driver_code, round_number, points,
        lag(points) over (partition by year, driver_code order by round_number) as previous_points
    from {{ ref('fct_driver_standings') }}
)
where points < previous_points
