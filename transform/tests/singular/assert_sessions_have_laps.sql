-- A session that reached gold with no valid laps means the fetch went wrong.
select s.session_id
from {{ ref('dim_sessions') }} s
left join {{ ref('fct_laps') }} l using (session_id)
where s.status = 'ok'
group by s.session_id
having count(l.session_id) = 0
