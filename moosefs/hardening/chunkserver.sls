{% set chunkserver = salt['pillar.get']('moosefs:chunkserver', {}) %}

moosefs_chunkserver_storage_validation:
  moosefs.chunk_storage_mounted:
    - config: {{ chunkserver.get('hdd_config', '/etc/mfs/mfshdd.cfg') }}
