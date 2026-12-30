# Stack seed

`cluster.trig` is the seed of the reference compose deployment in
[Open-MBEE/flexo-mms-sysmlv2](https://github.com/Open-MBEE/flexo-mms-sysmlv2)
(`docker-compose/mount/cluster.trig` at commit `6fbd8c424a90307c3fb529c8c270c4839e48cccd`,
Apache-2.0), copied unchanged. It holds the access-control agents and policies, the
cluster's schema graphs, and the SysML metaclass hierarchy as the named graph
`urn:sysmlv2:vocabulary:sysml-metaclasses`. `scripts/flexo-up.sh` loads it into a new
Fuseki database once.
