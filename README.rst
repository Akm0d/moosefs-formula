moosefs
=========

Formula to set up moosefs.

.. note::

    See the full `Salt Formulas installation and usage instructions
    <http://docs.saltstack.com/en/latest/topics/development/conventions/formulas.html>`_.

Available states
================

.. contents::
    :local:

``moosefs.master``
-------

Install mfsmaster and mfsmetalogger and configure

.. code:: yaml

    mfsmaster_config:
      MATOML_LISTEN_HOST: "*"
      MATOML_LISTEN_PORT: 9419
      MATOML_LOG_PRESERVE_SECONDS: 600
      MATOCS_LISTEN_HOST: "*"
      MATOCS_LISTEN_PORT: 9420
      MATOCL_LISTEN_HOST: "*"
      MATOCL_LISTEN_PORT: 9421
      WORKING_USER: "mfs"
      WORKING_GROUP: "mfs"
      SYSLOG_IDENT: "mfsmaster"
      DATA_PATH: "/var/lib/mfs"
    mfsmetalogger_config:
      MASTER_HOST: "mfsmaster"
      MASTER_PORT: 9419
      MASTER_TIMEOUT: 60
      WORKING_USER: "mfs"
      WORKING_GROUP: "mfs"
      SYSLOG_IDENT: "mfsmetalogger"
    mfstopology_config: |
      192.168.1.0/24                1
    mfsexports_config: |
      *                       /       rw,alldirs,maproot=0
      *                       .       rw


``moosefs.metalogger``
-------

Install mfsmetalogger and config.

.. code:: yaml

    mfsmetalogger_config:
      MASTER_HOST: "mfsmaster"
      MASTER_PORT: 9419
      MASTER_TIMEOUT: 60
      WORKING_USER: "mfs"
      WORKING_GROUP: "mfs"
      SYSLOG_IDENT: "mfsmetalogger"
      LOCK_MEMORY: 0
      NICE_LEVEL: -19
      DATA_PATH: "/var/lib/mfs"
      BACK_LOGS: 50
      BACK_META_KEEP_PREVIOUS: 3
      META_DOWNLOAD_FREQ: 24
      MASTER_RECONNECTION_DELAY: 5


``moosefs.chunk``
-------

Install mfschunkserver and config.

.. code:: yaml

    mfschunkserver_config:
      MASTER_HOST: "mfsmaster"
      MASTER_PORT: 9420
      MASTER_TIMEOUT: 60
      HDD_CONF_FILENAME: "/etc/moosefs/mfs/mfshdd.cfg"
      WORKING_USER: "mfs"
      WORKING_GROUP: "mfs"
      BIND_HOST: "*"
      DATA_PATH: "/var/lib/mfs"
    mfshdd_config:
      - '/mnt/mfschunks1'
      - '/mnt/mfschunks2'

``moosefs.client``
-------

Install mfsmount and config

mfssugidclearmode have the following option ( "NEVER" , "ALWAYS" , "OSX" , "BSD" , "EXT" , "XFS" )

mfscachemode have the following option ( True / "YES" / "ALWAYS" , False / "NO" / "NONE" / "NEVER" , "AUTO" )

.. code:: yaml

    mfsmount_config:
      mfsmaster: "HOST"
      mfsport: 9420
      mfsbind: "*"
      mfssubfolder: "/some/folder"
      mfspassword: ""
      mfsmd5pass: "MD5"
      mfsdelayedinit: True
      mfsdebug: True
      mfsmeta: True
      mfsdonotrememberpassword: True
      mfsmkdircopysgid: 1
      mfssugidclearmode: "ALWAYS"
      mfscachemode: True
      mfsattrcacheto: 300
      mfsentrycacheto: 300
      mfsdirentrycacheto: 300
      mfsrlimitnofile: 1
      mfsnice: -19
      mfswritecachesize: 1
      mfsioretries: 2
      mount_point: [ '/mnt/moose' , '/media/test' ]
Safety state module
===================

The formula ships a ``moosefs`` custom state module for consumers that need
fail-closed operational checks around package and service states.  Invoking a
custom state is the opt-in boundary; none of these operations run merely by
installing or including the legacy formula states.

``moosefs.master_recovered`` performs offline recovery only when the master is
inactive and usable live metadata is absent.  It requires the canonical
``metadata.mfs.back``, validates it with ``mfsmetadump -s HEAD``, snapshots it
and available changelogs plus a nonempty ``metadata.crc`` when present, then
runs ``mfsmaster -a restore``.  ``data_path`` must match ``DATA_PATH`` in the
effective mfsmaster configuration: the state examines files at ``data_path``,
but the restore command follows mfsmaster's own configuration.  Alternate
``metadata_ml.mfs.back*`` files are manual disaster-recovery inputs and are
never promoted automatically.  The state never initializes an empty namespace
and never uses ``-i``.

``moosefs.chunk_storage_mounted`` validates that every active path in
``mfshdd.cfg`` is a real mountpoint.  It does not mount or format storage.

``moosefs.client_usable`` reads ``/proc/self/mountinfo`` without touching the
target, requires a MooseFS FUSE mount, and performs its responsiveness probe
under a strict timeout.

The optional ``moosefs.hardening.master``, ``moosefs.hardening.chunkserver``,
and ``moosefs.hardening.client`` states provide pillar-backed wrappers.  They
are not included by the legacy formula states, so including one is explicit
opt-in.  Arguments and conservative defaults are shown in ``pillar.example``.
Consumers remain responsible for role selection and for placing explicit
requisites between these states and package, config, mount, and service states.

The legacy master state no longer installs a bundled ``metadata.mfs`` seed.
Namespace creation and alternate-backup promotion are intentionally manual.
