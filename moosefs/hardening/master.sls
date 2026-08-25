{% set recovery = salt['pillar.get']('moosefs:master:recovery', {}) %}

moosefs_master_recovery:
  moosefs.master_recovered:
    - service: {{ recovery.get('service', 'moosefs-master') }}
    - data_path: {{ recovery.get('data_path', '/var/lib/mfs') }}
    - backup_root: {{ recovery.get('backup_root', '/var/backups') }}
    - validate_timeout: {{ recovery.get('validate_timeout', 60) }}
    - restore_timeout: {{ recovery.get('restore_timeout', 1800) }}
