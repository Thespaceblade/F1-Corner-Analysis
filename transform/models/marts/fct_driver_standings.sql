-- Championship standings after every round, from official race and sprint points.
with per_round as (
    select
        r.year,
        s.round_number,
        any_value(s.round_id) as round_id,
        r.driver_code,
        arg_max(r.team_name, s.session_code = 'R') as team_name,
        sum(r.points) as round_points,
        count(*) filter (where r.session_code = 'R' and r.position = 1) as wins,
        count(*) filter (where r.session_code = 'R' and r.position <= 3) as podiums
    from {{ ref('stg_race_results') }} r
    join {{ ref('dim_sessions') }} s using (session_id)
    group by all
),
running as (
    select
        *,
        sum(round_points) over w as points,
        sum(wins) over w as season_wins,
        sum(podiums) over w as season_podiums
    from per_round
    window w as (partition by year, driver_code order by round_number rows unbounded preceding)
)
select
    year,
    round_number,
    round_id,
    driver_code,
    team_name,
    round_points,
    points,
    season_wins::integer as wins,
    season_podiums::integer as podiums,
    rank() over (partition by year, round_number order by points desc, season_wins desc) as championship_position
from running
