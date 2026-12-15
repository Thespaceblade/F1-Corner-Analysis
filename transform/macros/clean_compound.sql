{# The fetchers wrote missing compounds several ways ('nan', 'None', 'UNKNOWN', ''). #}
{% macro clean_compound(col) -%}
    case
        when upper(trim({{ col }})) in ('SOFT', 'MEDIUM', 'HARD', 'INTERMEDIATE', 'WET')
            then upper(trim({{ col }}))
    end
{%- endmacro %}
