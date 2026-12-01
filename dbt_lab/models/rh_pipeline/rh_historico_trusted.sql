-- depends_on: test.dbt_lab.rh_sem_registro

{{config(
    materialized='incremental',
    partition_by='date(ref_data)',
    schema='trusted',
    pre_hook=[
        "{% if is_incremental() %}
            DELETE FROM {{ this }}
            WHERE ref_data IN (
                SELECT DISTINCT ref_data
                FROM {{ ref('rh_trusted') }}
            )
        {% endif %}"
    ],
    tags="rh"
    )
}}

select * from {{ ref('rh_trusted')}}