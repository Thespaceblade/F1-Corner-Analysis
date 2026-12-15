select
    {{ session_id() }} as session_id,
    code as driver_code,
    team as team_name,
    number::integer as driver_number
from {{ source('silver', 'drivers') }}
