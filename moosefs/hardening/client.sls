{% set healthcheck = salt['pillar.get']('moosefs:client:healthcheck', {}) %}

moosefs_client_healthcheck:
  moosefs.client_usable:
    - name: {{ healthcheck.get('path', '/mnt/mfs') }}
    - timeout: {{ healthcheck.get('timeout', 15) }}
