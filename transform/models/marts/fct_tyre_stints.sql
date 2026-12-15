-- Race and sprint stints with a fuel-corrected degradation rate.
-- Same method as scripts/analytics/tyre_deg.py: green, valid, non pit laps on
-- slick tyres, fuel corrected, outliers beyond 3 robust SDs (or 0.6 s) dropped,
-- then a straight line of lap time against tyre age.
with race_laps as (
    select
        l.*,
        l.lap_time_s - {{ var('fuel_effect_s_per_lap') }}
            * (max(l.lap_number) over (partition by l.session_id) - l.lap_number) as fuel_corrected_s
    from {{ ref('stg_laps') }} l
    where l.session_code in ('R', 'S')
),
eligible as (
    select *
    from race_laps
    where is_valid and is_green and not is_pit_lap
      and compound in ('SOFT', 'MEDIUM', 'HARD')
      and tyre_life between 2 and {{ var('max_tyre_age') }}
),
with_median as (
    select *, median(fuel_corrected_s) over w as stint_median_s
    from eligible
    window w as (partition by session_id, driver_code, stint)
),
with_spread as (
    select *, median(abs(fuel_corrected_s - stint_median_s)) over w as stint_mad_s
    from with_median
    window w as (partition by session_id, driver_code, stint)
),
clean as (
    select *
    from with_spread
    where abs(fuel_corrected_s - stint_median_s) <= greatest(3 * 1.4826 * stint_mad_s, 0.6)
),
stints as (
    select
        session_id,
        driver_code,
        stint,
        any_value(compound) as compound,
        count(*) as clean_laps,
        min(tyre_life) as start_age,
        max(tyre_life) as end_age,
        median(lap_time_s) as median_lap_s,
        regr_slope(fuel_corrected_s, tyre_life) as deg_s_per_lap,
        regr_r2(fuel_corrected_s, tyre_life) as fit_r2
    from clean
    group by all
)
select
    st.session_id,
    s.year,
    s.round_number,
    s.session_code,
    st.driver_code,
    d.team_name,
    st.stint,
    st.compound,
    st.clean_laps,
    st.start_age,
    st.end_age,
    st.median_lap_s,
    case when st.clean_laps >= {{ var('min_stint_laps') }} then st.deg_s_per_lap end as deg_s_per_lap,
    case when st.clean_laps >= {{ var('min_stint_laps') }} then st.fit_r2 end as fit_r2
from stints st
join {{ ref('dim_sessions') }} s using (session_id)
left join {{ ref('stg_drivers') }} d using (session_id, driver_code)
