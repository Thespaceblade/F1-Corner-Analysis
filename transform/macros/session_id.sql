{# One readable key per session, e.g. 2026-abu-dhabi-Q. #}
{% macro session_id(year='year', round='round', session='session') -%}
    ({{ year }}::varchar || '-' || {{ round }} || '-' || {{ session }})
{%- endmacro %}
