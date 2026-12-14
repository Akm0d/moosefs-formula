{% set recovery = salt['pillar.get']('moosefs:master:recovery', {}) %}
{% set validate_timeout = recovery.get('validate_timeout', 60) | int %}
{% set restore_timeout = recovery.get('restore_timeout', 1800) | int %}

moosefs_master_boot_recovery_helper:
  file.managed:
    - name: /usr/local/libexec/moosefs-master-recovery.py
    - source: salt://_states/moosefs.py
    - user: root
    - group: root
    - mode: '0644'
    - makedirs: true

moosefs_master_boot_recovery_override:
  file.managed:
    - name: /etc/systemd/system/moosefs-master.service.d/20-guarded-recovery.conf
    - user: root
    - group: root
    - mode: '0644'
    - makedirs: true
    - contents: |
        [Service]
        ExecStartPre=/usr/bin/python3 /usr/local/libexec/moosefs-master-recovery.py --service=moosefs-master --data-path={{ recovery.get('data_path', '/var/lib/mfs') | json }} --backup-root={{ recovery.get('backup_root', '/var/backups') | json }} --validate-timeout={{ validate_timeout }} --restore-timeout={{ restore_timeout }}
        TimeoutStartSec={{ validate_timeout + restore_timeout + 1860 }}
    - require:
      - file: moosefs_master_boot_recovery_helper
