# Import Test Fixtures Provenance

- `branch_ospf.pkt`: Generated offline using `packet-tracer-pkt-format` (`v3.1.1`, `pkt_core.Lab`) with two `2911` routers (`R1`, `R2`) running OSPF area 0 and two `PC-PT` hosts (`PC1`, `PC2`).
- `configs/*.cfg` (`r1.cfg`, `r2.cfg`): Authored Cisco IOS running-config fixtures matching the two-router OSPF topology for `import-config` testing and live CI deployment.
- `configs_full/*.cfg` (`r_edge.cfg`, `sw_access.cfg`): Authored Cisco IOS running-config fixtures covering subinterfaces, VLANs, access/trunk ports, static routes, standard/extended ACLs, and unsupported features (`router eigrp`, `standby` HSRP, `ip nat`, `ip dhcp pool`, `switchport port-security`) for parser and `IMPORT_REPORT.md` unit tests.
