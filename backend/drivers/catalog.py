"""Registered read-only commands by OS and technology.

Every entry is a fixed show/get/diagnose string. Nothing here enters a configuration mode.
Context handling differs per platform:

* Cisco IOS, IOS-XE, IOS-XR and NX-OS: contexts are VRFs. A command takes part in a VRF only
  when it has a VRF form; "{vrf}" is replaced with the validated VRF name.
* FortiOS (VDOM), ASA (security context) and PAN-OS (vsys): a command runs either inside each
  selected context ("context"), once in the global/system scope ("global"), or once exactly as
  typed at the top level ("top").

The command strings follow vendor documentation. They are not verified on every OS release;
the acceptance matrix records which ones were run on real devices.
"""

from dataclasses import dataclass

VRF_OS = ("IOS", "IOS-XE", "IOS-XR", "NX-OS")
CONTEXT_OS = ("FortiOS", "ASA", "PAN-OS")
PLATFORMS = (*VRF_OS, *CONTEXT_OS)


@dataclass(frozen=True)
class Cmd:
    cli: str
    vrf: str | None = None
    scope: str = "context"


def g(cli):
    """Global scope on FortiOS, ASA and PAN-OS."""
    return Cmd(cli, scope="global")


def top(cli):
    """Run once without any context prefix (FortiOS prints every VDOM from the top level)."""
    return Cmd(cli, scope="top")


CATEGORIES = {
    "system": ("基本情報", "System"),
    "hardware": ("ハードウェア・リソース", "Hardware and resources"),
    "interfaces": ("インターフェース", "Interfaces"),
    "l2": ("L2・近隣（VLAN・STP・MAC・ARP・CDP/LLDP）", "Layer 2 and neighbors"),
    "routing": ("ルーティング・VRF", "Routing and VRF"),
    "bgp": ("BGP", "BGP"),
    "ospf": ("OSPF", "OSPF"),
    "eigrp": ("EIGRP", "EIGRP"),
    "isis": ("IS-IS・RIP", "IS-IS and RIP"),
    "bfd": ("BFD", "BFD"),
    "redundancy": ("冗長化（HSRP・VRRP・GLBP・HA・vPC）", "Redundancy (HSRP, VRRP, GLBP, HA, vPC)"),
    "multicast": ("マルチキャスト（PIM・IGMP）", "Multicast (PIM, IGMP)"),
    "mpls": ("MPLS・EVPN・VXLAN", "MPLS, EVPN and VXLAN"),
    "vpn": ("VPN（IKE・IPsec・リモートアクセス）", "VPN (IKE, IPsec, remote access)"),
    "security": ("ACL・ポリシー・NAT・セッション", "ACL, policy, NAT and sessions"),
    "services": ("NTP・DHCP・管理", "NTP, DHCP and management"),
    "logs": ("ログ", "Logs"),
    "support": ("テクニカルサポート", "Tech support"),
}

I, X, R, N = "IOS", "IOS-XE", "IOS-XR", "NX-OS"
A, F, P = "ASA", "FortiOS", "PAN-OS"


def ios(cli, vrf=None):
    """Same command on IOS and IOS-XE."""
    return {I: Cmd(cli, vrf), X: Cmd(cli, vrf)}


ENTRIES = []


def entry(code, category, ja, en, specs, sensitive=False, approved=True, timeout=None):
    specs = {os: (s if isinstance(s, Cmd) else Cmd(s)) for os, s in specs.items()}
    assert category in CATEGORIES and set(specs) <= set(PLATFORMS), code
    ENTRIES.append(dict(code=code, category=category, ja=ja, en=en, specs=specs,
                        sensitive=sensitive, approved=approved, timeout=timeout))


# --- System -------------------------------------------------------------------------------
entry("version", "system", "バージョン", "Version", {
    **ios("show version"), R: "show version", N: "show version",
    A: g("show version"), F: g("get system status"), P: g("show system info")})
entry("config", "system", "running-config", "Running configuration", {
    **ios("show running-config"), R: "show running-config", N: "show running-config",
    A: g("show running-config"), F: top("show full-configuration"), P: g("show config running")},
    sensitive=True, approved=False)
entry("config_context", "system", "コンテキストの running-config", "Context running configuration", {
    A: "show running-config", F: "show full-configuration"}, sensitive=True, approved=False)
entry("license", "system", "ライセンス", "Licenses", {
    X: "show license summary", N: "show license usage", A: g("show activation-key"),
    F: g("get system fortiguard-service status"), P: g("request license info")})
entry("clock", "system", "時刻", "Clock", {
    **ios("show clock"), R: "show clock", N: "show clock", A: g("show clock"), P: g("show clock")})
entry("users", "system", "ログイン中の管理者", "Logged-in administrators", {
    **ios("show users"), R: "show users", N: "show users", A: g("show ssh sessions"),
    F: g("get system admin list"), P: g("show admins")})

# --- Hardware and resources ----------------------------------------------------------------
entry("inventory", "hardware", "インベントリ", "Inventory", {
    **ios("show inventory"), R: "show inventory", N: "show inventory", A: g("show inventory"),
    F: g("get hardware status")})
entry("environment", "hardware", "電源・ファン・温度", "Power, fans and temperature", {
    **ios("show environment all"), R: "show environment all", N: "show environment",
    A: g("show environment"), F: g("execute sensor list"), P: g("show system environmentals")})
entry("modules", "hardware", "モジュール・プラットフォーム", "Modules and platform", {
    X: "show platform", R: "show platform", N: "show module"})
entry("cpu", "hardware", "CPU", "CPU", {
    **ios("show processes cpu"), R: "show processes cpu", N: "show system resources",
    A: g("show cpu usage"), F: g("get system performance status"), P: g("show system resources")})
entry("memory", "hardware", "メモリ", "Memory", {
    **ios("show processes memory sorted"), R: "show memory summary", N: "show processes memory",
    A: g("show memory"), F: g("diagnose hardware sysinfo memory")})

# --- Interfaces ----------------------------------------------------------------------------
entry("interfaces", "interfaces", "インターフェース詳細", "Interface details", {
    **ios("show interfaces"), R: "show interfaces", N: "show interface",
    A: "show interface", F: g("get system interface"), P: "show interface all"})
entry("interfaces_brief", "interfaces", "インターフェース一覧（IP）", "Interface summary (IP)", {
    **ios("show ip interface brief", "show ip vrf interfaces {vrf}"),
    R: Cmd("show ipv4 interface brief", "show ipv4 vrf {vrf} interface brief"),
    N: Cmd("show ip interface brief", "show ip interface brief vrf {vrf}"),
    A: "show interface ip brief", F: g("get system interface physical"), P: "show interface logical"})
entry("interfaces_ipv6", "interfaces", "IPv6 インターフェース", "IPv6 interfaces", {
    **ios("show ipv6 interface brief"),
    R: Cmd("show ipv6 interface brief", "show ipv6 vrf {vrf} interface brief"),
    N: Cmd("show ipv6 interface brief", "show ipv6 interface brief vrf {vrf}"),
    A: "show ipv6 interface brief"})
entry("interface_status", "interfaces", "ポート状態", "Port status", {
    **ios("show interfaces status"), N: "show interface status"})
entry("interface_errors", "interfaces", "エラーカウンター", "Error counters", {
    **ios("show interfaces counters errors"), N: "show interface counters errors"})
entry("transceiver", "interfaces", "光モジュール", "Transceivers", {
    **ios("show interfaces transceiver"), R: "show controllers optics all",
    N: "show interface transceiver details"})
entry("port_channel", "interfaces", "ポートチャネル・LACP", "Port-channels and LACP", {
    **ios("show etherchannel summary"), R: "show bundle", N: "show port-channel summary",
    A: g("show port-channel summary"), P: g("show lacp aggregate-ethernet all")})

# --- Layer 2 and neighbors -----------------------------------------------------------------
entry("vlan", "l2", "VLAN", "VLANs", {**ios("show vlan brief"), N: "show vlan brief"})
entry("trunk", "l2", "トランク", "Trunks", {**ios("show interfaces trunk"), N: "show interface trunk"})
entry("stp", "l2", "スパニングツリー", "Spanning tree", {
    **ios("show spanning-tree"), N: "show spanning-tree"})
entry("mac", "l2", "MAC アドレステーブル", "MAC address table", {
    **ios("show mac address-table"), N: "show mac address-table", P: g("show mac all")})
entry("arp", "l2", "ARP", "ARP", {
    **ios("show ip arp", "show ip arp vrf {vrf}"),
    R: Cmd("show arp", "show arp vrf {vrf}"), N: Cmd("show ip arp", "show ip arp vrf {vrf}"),
    A: "show arp", F: "get system arp", P: g("show arp all")})
entry("ipv6_neighbors", "l2", "IPv6 近隣", "IPv6 neighbors", {
    **ios("show ipv6 neighbors", "show ipv6 neighbors vrf {vrf}"),
    R: Cmd("show ipv6 neighbors", "show ipv6 neighbors vrf {vrf}"),
    N: Cmd("show ipv6 neighbor", "show ipv6 neighbor vrf {vrf}"),
    A: "show ipv6 neighbor", F: "diagnose ipv6 neighbor-cache list"})
entry("cdp", "l2", "CDP 近隣", "CDP neighbors", {
    **ios("show cdp neighbors detail"), R: "show cdp neighbors detail", N: "show cdp neighbors detail"})
entry("lldp", "l2", "LLDP 近隣", "LLDP neighbors", {
    **ios("show lldp neighbors detail"), R: "show lldp neighbors detail",
    N: "show lldp neighbors detail", F: g("diagnose lldprx neighbor summary"),
    P: g("show lldp neighbors all")})

# --- Routing and VRF -----------------------------------------------------------------------
entry("routing", "routing", "IPv4 経路", "IPv4 routes", {
    **ios("show ip route", "show ip route vrf {vrf}"),
    R: Cmd("show route", "show route vrf {vrf}"), N: Cmd("show ip route", "show ip route vrf {vrf}"),
    A: "show route", F: "get router info routing-table all", P: g("show routing route")})
entry("route_summary", "routing", "経路数の要約", "Route summary", {
    **ios("show ip route summary", "show ip route vrf {vrf} summary"),
    R: Cmd("show route summary", "show route vrf {vrf} summary"),
    N: Cmd("show ip route summary", "show ip route summary vrf {vrf}"),
    A: "show route summary", F: "get router info routing-table database", P: g("show routing summary")})
entry("routing_ipv6", "routing", "IPv6 経路", "IPv6 routes", {
    **ios("show ipv6 route", "show ipv6 route vrf {vrf}"),
    R: Cmd("show route ipv6", "show route vrf {vrf} ipv6"),
    N: Cmd("show ipv6 route", "show ipv6 route vrf {vrf}"),
    A: "show ipv6 route", F: "get router info6 routing-table"})
entry("static_routes", "routing", "スタティック経路", "Static routes", {
    **ios("show ip route static", "show ip route vrf {vrf} static"),
    R: Cmd("show route static", "show route vrf {vrf} static"),
    N: Cmd("show ip route static", "show ip route static vrf {vrf}"),
    A: "show route static", F: "get router info routing-table static"})
entry("protocols", "routing", "ルーティングプロトコル概要", "Routing protocols", {
    **ios("show ip protocols", "show ip protocols vrf {vrf}"), R: "show protocols"})
entry("vrf", "routing", "VRF 一覧", "VRF list", {**ios("show vrf"), R: "show vrf all", N: "show vrf"})
entry("vrf_detail", "routing", "VRF 詳細", "VRF details", {
    **ios("show vrf detail", "show vrf detail {vrf}"),
    R: Cmd("show vrf all detail", "show vrf {vrf} detail"),
    N: Cmd("show vrf detail", "show vrf {vrf} detail")})
entry("pbr", "routing", "ポリシーベースルーティング", "Policy-based routing", {
    **ios("show ip policy"), N: "show ip policy", F: "diagnose firewall proute list",
    P: "show running pbf-policy"})
entry("route_map", "routing", "ルートマップ・RPL", "Route maps and RPL", {
    **ios("show route-map"), R: "show rpl", N: "show route-map"})
entry("prefix_list", "routing", "プレフィックスリスト", "Prefix lists", {
    **ios("show ip prefix-list"), R: "show rpl prefix-set", N: "show ip prefix-list"})

# --- BGP -----------------------------------------------------------------------------------
entry("bgp_summary", "bgp", "BGP ネイバー要約", "BGP summary", {
    **ios("show ip bgp summary", "show ip bgp vpnv4 vrf {vrf} summary"),
    R: Cmd("show bgp summary", "show bgp vrf {vrf} summary"),
    N: Cmd("show ip bgp summary", "show ip bgp summary vrf {vrf}"),
    A: "show bgp summary", F: "get router info bgp summary",
    P: g("show routing protocol bgp summary")})
entry("bgp_neighbors", "bgp", "BGP ネイバー詳細", "BGP neighbor details", {
    **ios("show ip bgp neighbors", "show ip bgp vpnv4 vrf {vrf} neighbors"),
    R: Cmd("show bgp neighbors", "show bgp vrf {vrf} neighbors"),
    N: Cmd("show ip bgp neighbors", "show ip bgp neighbors vrf {vrf}"),
    A: "show bgp neighbors", F: "get router info bgp neighbors",
    P: g("show routing protocol bgp peer")})
entry("bgp_table", "bgp", "BGP テーブル", "BGP table", {
    **ios("show ip bgp", "show ip bgp vpnv4 vrf {vrf}"),
    R: Cmd("show bgp", "show bgp vrf {vrf}"), N: Cmd("show ip bgp", "show ip bgp vrf {vrf}"),
    A: "show bgp", F: "get router info bgp network",
    P: g("show routing protocol bgp loc-rib")}, timeout=300)
entry("bgp_ipv6", "bgp", "BGP IPv6 要約", "BGP IPv6 summary", {
    **ios("show bgp ipv6 unicast summary", "show bgp vpnv6 unicast vrf {vrf} summary"),
    R: Cmd("show bgp ipv6 unicast summary", "show bgp vrf {vrf} ipv6 unicast summary"),
    N: Cmd("show bgp ipv6 unicast summary", "show bgp ipv6 unicast summary vrf {vrf}"),
    A: "show bgp ipv6 unicast summary", F: "get router info6 bgp summary"})
entry("bgp_vpnv4", "bgp", "BGP VPNv4 要約", "BGP VPNv4 summary", {
    **ios("show ip bgp vpnv4 all summary"), R: "show bgp vpnv4 unicast summary",
    N: "show bgp vpnv4 unicast summary"})
entry("bgp_evpn", "bgp", "BGP EVPN 要約", "BGP EVPN summary", {
    X: "show bgp l2vpn evpn summary", R: "show bgp l2vpn evpn summary", N: "show bgp l2vpn evpn summary"})

# --- OSPF ----------------------------------------------------------------------------------
# IOS lists every OSPF process (including VRF processes) without a VRF keyword.
entry("ospf", "ospf", "OSPF プロセス", "OSPF process", {
    **ios("show ip ospf"), R: Cmd("show ospf", "show ospf vrf {vrf}"),
    N: Cmd("show ip ospf", "show ip ospf vrf {vrf}"), A: "show ospf",
    F: "get router info ospf status", P: g("show routing protocol ospf summary")})
entry("ospf_neighbors", "ospf", "OSPF ネイバー", "OSPF neighbors", {
    **ios("show ip ospf neighbor"), R: Cmd("show ospf neighbor", "show ospf vrf {vrf} neighbor"),
    N: Cmd("show ip ospf neighbors", "show ip ospf neighbors vrf {vrf}"), A: "show ospf neighbor",
    F: "get router info ospf neighbor", P: g("show routing protocol ospf neighbor")})
entry("ospf_interfaces", "ospf", "OSPF インターフェース", "OSPF interfaces", {
    **ios("show ip ospf interface brief"),
    R: Cmd("show ospf interface brief", "show ospf vrf {vrf} interface brief"),
    N: Cmd("show ip ospf interface brief", "show ip ospf interface brief vrf {vrf}"),
    A: "show ospf interface", F: "get router info ospf interface",
    P: g("show routing protocol ospf interface")})
entry("ospf_database", "ospf", "OSPF データベース", "OSPF database", {
    **ios("show ip ospf database"), R: Cmd("show ospf database", "show ospf vrf {vrf} database"),
    N: Cmd("show ip ospf database", "show ip ospf database vrf {vrf}"), A: "show ospf database",
    F: "get router info ospf database brief", P: g("show routing protocol ospf lsdb")})
entry("ospfv3_neighbors", "ospf", "OSPFv3 ネイバー", "OSPFv3 neighbors", {
    **ios("show ospfv3 neighbor"), R: Cmd("show ospfv3 neighbor", "show ospfv3 vrf {vrf} neighbor"),
    N: Cmd("show ospfv3 neighbors", "show ospfv3 neighbors vrf {vrf}"),
    A: "show ipv6 ospf neighbor", F: "get router info6 ospf neighbor",
    P: g("show routing protocol ospfv3 neighbor")})

# --- EIGRP ---------------------------------------------------------------------------------
entry("eigrp_neighbors", "eigrp", "EIGRP ネイバー", "EIGRP neighbors", {
    **ios("show ip eigrp neighbors", "show ip eigrp vrf {vrf} neighbors"),
    R: Cmd("show eigrp neighbors", "show eigrp vrf {vrf} neighbors"),
    N: Cmd("show ip eigrp neighbors", "show ip eigrp neighbors vrf {vrf}"), A: "show eigrp neighbors"})
entry("eigrp_topology", "eigrp", "EIGRP トポロジー", "EIGRP topology", {
    **ios("show ip eigrp topology", "show ip eigrp vrf {vrf} topology"),
    R: Cmd("show eigrp topology", "show eigrp vrf {vrf} topology"),
    N: Cmd("show ip eigrp topology", "show ip eigrp topology vrf {vrf}"), A: "show eigrp topology"})

# --- IS-IS and RIP -------------------------------------------------------------------------
entry("isis_neighbors", "isis", "IS-IS 隣接", "IS-IS adjacencies", {
    **ios("show isis neighbors"), R: "show isis neighbors", N: "show isis adjacency",
    F: "get router info isis neighbor"})
entry("isis_database", "isis", "IS-IS データベース", "IS-IS database", {
    **ios("show isis database"), R: "show isis database", N: "show isis database"})
entry("rip", "isis", "RIP データベース", "RIP database", {
    **ios("show ip rip database"), R: "show rip", N: "show ip rip", F: "get router info rip database"})

# --- BFD -----------------------------------------------------------------------------------
entry("bfd", "bfd", "BFD セッション", "BFD sessions", {
    **ios("show bfd neighbors"), R: "show bfd session",
    N: Cmd("show bfd neighbors", "show bfd neighbors vrf {vrf}"), A: "show bfd neighbors",
    F: "get router info bfd neighbor", P: g("show routing bfd summary")})
entry("bfd_detail", "bfd", "BFD 詳細", "BFD details", {
    **ios("show bfd neighbors details"), R: "show bfd session detail",
    N: Cmd("show bfd neighbors details", "show bfd neighbors vrf {vrf} details"),
    A: "show bfd neighbors details", P: g("show routing bfd details")})

# --- Redundancy ----------------------------------------------------------------------------
entry("hsrp", "redundancy", "HSRP 要約", "HSRP summary", {
    **ios("show standby brief"), R: "show hsrp brief", N: "show hsrp brief"})
entry("hsrp_detail", "redundancy", "HSRP 詳細", "HSRP details", {
    **ios("show standby"), R: "show hsrp detail", N: "show hsrp detail"})
entry("vrrp", "redundancy", "VRRP", "VRRP", {
    **ios("show vrrp brief"), R: "show vrrp brief", N: "show vrrp", F: "get router info vrrp"})
entry("glbp", "redundancy", "GLBP", "GLBP", ios("show glbp brief"))
entry("ha", "redundancy", "HA・フェイルオーバー・冗長構成", "HA, failover and redundancy", {
    **ios("show redundancy"), R: "show redundancy", N: "show system redundancy status",
    A: g("show failover"), F: g("get system ha status"), P: g("show high-availability state")})
entry("stack", "redundancy", "スイッチスタック", "Switch stack", {X: "show switch"})
entry("vpc", "redundancy", "vPC", "vPC", {N: "show vpc"})

# --- Multicast -----------------------------------------------------------------------------
entry("pim_neighbors", "multicast", "PIM ネイバー", "PIM neighbors", {
    **ios("show ip pim neighbor", "show ip pim vrf {vrf} neighbor"),
    R: Cmd("show pim neighbor", "show pim vrf {vrf} neighbor"),
    N: Cmd("show ip pim neighbor", "show ip pim neighbor vrf {vrf}"), A: "show pim neighbor",
    F: "get router info multicast pim sparse-mode neighbour",
    P: g("show routing multicast pim neighbor")})
entry("mroute", "multicast", "マルチキャスト経路", "Multicast routes", {
    **ios("show ip mroute", "show ip mroute vrf {vrf}"),
    R: Cmd("show mrib route", "show mrib vrf {vrf} route"),
    N: Cmd("show ip mroute", "show ip mroute vrf {vrf}"), A: "show mroute",
    P: g("show routing multicast fib")})
entry("igmp", "multicast", "IGMP グループ", "IGMP groups", {
    **ios("show ip igmp groups", "show ip igmp vrf {vrf} groups"),
    R: Cmd("show igmp groups", "show igmp vrf {vrf} groups"),
    N: Cmd("show ip igmp groups", "show ip igmp groups vrf {vrf}"), A: "show igmp group",
    P: g("show routing multicast igmp membership")})
entry("igmp_snooping", "multicast", "IGMP スヌーピング", "IGMP snooping", {
    **ios("show ip igmp snooping groups"), N: "show ip igmp snooping groups"})

# --- MPLS, EVPN and VXLAN ------------------------------------------------------------------
entry("mpls_ldp", "mpls", "LDP ネイバー", "LDP neighbors", {
    **ios("show mpls ldp neighbor"), R: "show mpls ldp neighbor", N: "show mpls ldp neighbor"})
entry("mpls_forwarding", "mpls", "MPLS 転送テーブル", "MPLS forwarding", {
    **ios("show mpls forwarding-table", "show mpls forwarding-table vrf {vrf}"),
    R: "show mpls forwarding", N: "show mpls switching"})
entry("mpls_interfaces", "mpls", "MPLS インターフェース", "MPLS interfaces", {
    **ios("show mpls interfaces"), R: "show mpls interfaces"})
entry("l2vpn", "mpls", "L2VPN", "L2VPN", {X: "show xconnect all", R: "show l2vpn xconnect"})
entry("nve_peers", "mpls", "VXLAN NVE ピア", "VXLAN NVE peers", {X: "show nve peers", N: "show nve peers"})
entry("nve_vni", "mpls", "VXLAN VNI", "VXLAN VNIs", {X: "show nve vni", N: "show nve vni"})

# --- VPN -----------------------------------------------------------------------------------
entry("vpn_summary", "vpn", "VPN 要約", "VPN summary", {
    **ios("show crypto session"), A: "show vpn-sessiondb summary",
    F: "get vpn ipsec tunnel summary", P: g("show vpn flow")})
entry("ike_sa", "vpn", "IKE SA", "IKE SAs", {
    **ios("show crypto isakmp sa"), A: "show crypto isakmp sa",
    F: "diagnose vpn ike gateway list", P: g("show vpn ike-sa")})
entry("ikev2_sa", "vpn", "IKEv2 SA", "IKEv2 SAs", {**ios("show crypto ikev2 sa"), A: "show crypto ikev2 sa"})
entry("ipsec_sa", "vpn", "IPsec SA", "IPsec SAs", {
    **ios("show crypto ipsec sa"), A: "show crypto ipsec sa", F: "diagnose vpn tunnel list",
    P: g("show vpn ipsec-sa")})
entry("remote_access", "vpn", "リモートアクセス接続", "Remote-access sessions", {
    A: "show vpn-sessiondb anyconnect", F: "get vpn ssl monitor",
    P: g("show global-protect-gateway current-user")})

# --- ACL, policy, NAT and sessions ---------------------------------------------------------
entry("acl", "security", "ACL", "Access lists", {
    **ios("show access-lists"), R: "show access-lists", N: "show ip access-lists",
    A: "show access-list"})
entry("security_policy", "security", "セキュリティポリシー", "Security policies", {
    F: "show firewall policy", P: "show running security-policy"})
entry("nat", "security", "NAT", "NAT", {
    **ios("show ip nat translations", "show ip nat translations vrf {vrf}"), A: "show xlate",
    P: "show running nat-policy"})
entry("nat_statistics", "security", "NAT 統計", "NAT statistics", {
    **ios("show ip nat statistics"), A: "show nat"})
entry("sessions", "security", "セッション数", "Session counts", {
    A: "show conn count", F: "diagnose sys session stat", P: g("show session info")})

# --- NTP, DHCP and management --------------------------------------------------------------
entry("ntp", "services", "NTP", "NTP", {
    **ios("show ntp associations"), R: "show ntp associations", N: "show ntp peer-status",
    A: g("show ntp associations"), F: g("diagnose sys ntp status"), P: g("show ntp")})
entry("dhcp", "services", "DHCP 払い出し", "DHCP leases", {
    **ios("show ip dhcp binding"), A: "show dhcpd binding", F: "execute dhcp lease-list"})
entry("snmp", "services", "SNMP", "SNMP", {**ios("show snmp"), N: "show snmp"})

# --- Logs ----------------------------------------------------------------------------------
entry("logs", "logs", "ログバッファ", "Log buffer", {
    **ios("show logging"), R: "show logging", N: "show logging logfile",
    A: "show logging", P: g("show log system direction equal backward")})

# --- Tech support --------------------------------------------------------------------------
entry("tech_support", "support", "show tech-support", "show tech-support", {
    **ios("show tech-support"), N: "show tech-support brief", A: g("show tech-support")},
    sensitive=True, approved=False, timeout=900)


SPECS = {os: {} for os in PLATFORMS}
INFO = {}
for _e in ENTRIES:
    assert _e["code"] not in INFO, _e["code"]
    INFO[_e["code"]] = _e
    for _os, _spec in _e["specs"].items():
        SPECS[_os][_e["code"]] = _spec


def contextual(os, code):
    spec = SPECS[os][code]
    return spec.vrf is not None if os in VRF_OS else spec.scope == "context"


def describe(os, code):
    """Labels for the UI. Unknown pairs (older catalogues) stay unlabelled."""
    e = INFO.get(code)
    if not e or code not in SPECS.get(os, {}):
        return {}
    return dict(
        category=e["category"],
        category_ja=CATEGORIES[e["category"]][0],
        category_en=CATEGORIES[e["category"]][1],
        title_ja=e["ja"],
        title_en=e["en"],
        contextual=contextual(os, code),
    )


def markdown():
    """docs/commands.md: python -m backend.drivers.catalog > docs/commands.md"""
    out = [
        "# 登録コマンド一覧",
        "",
        "`python -m backend.drivers.catalog > docs/commands.md` で `backend/drivers/catalog.py` から生成します。手で編集しないでください。",
        "",
        "- 初回起動時（`install.sh`・`upgrade.sh` の DB 初期化）に、未登録の OS/コマンドだけが版 1 として追加されます。既存の版は書き換えません。",
        "- running-config・コンテキストの running-config・show tech-support は機密扱いで、Admin の承認後に使えます。",
        "- 【VRF】 は VRF 指定に対応したコマンドで、括弧内が VRF 指定時の実行文字列です（`{vrf}` に VRF 名が入ります）。",
        "- FortiOS・ASA・PAN-OS の 【全体】 はグローバル／システムで 1 回だけ実行します。印のないコマンドは選択した VDOM・コンテキスト・vsys ごとに実行します。",
        "  - FortiOS（VDOM 有効）：`sudo <VDOM> <コマンド>`、全体は `sudo global <コマンド>`（FortiOS 7.0 以降）。旧版は VDOM 限定の読み取り専用アカウントを機器に登録します。",
        "  - ASA（マルチコンテキスト）：`changeto context <名前>` → 実行 → `changeto system`。",
        "  - PAN-OS（マルチ vsys）：`set system setting target-vsys <vsys>` → 実行 → `set system setting target-vsys none`。",
        "- 文字列はベンダー資料に基づきます。OS 版・機種・権限による差は実機で確認し、[受入試験](acceptance.md) に記録してください。",
        "",
    ]
    for category, (ja, en) in CATEGORIES.items():
        rows = [e for e in ENTRIES if e["category"] == category]
        out += ["## " + ja, "", "| 項目 | " + " | ".join(PLATFORMS) + " |", "|---|" + "---|" * len(PLATFORMS)]
        for e in rows:
            cells = []
            for os in PLATFORMS:
                spec = e["specs"].get(os)
                if not spec:
                    cells.append("—")
                    continue
                text = "`" + spec.cli + "`"
                if spec.vrf:
                    text += " 【VRF】(`" + spec.vrf + "`)"
                if os in CONTEXT_OS and spec.scope != "context":
                    text += " 【全体】"
                cells.append(text.replace("|", "\\|"))
            name = e["ja"] + (" ※機密・要承認" if e["sensitive"] else "")
            out.append("| " + name + " | " + " | ".join(cells) + " |")
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    print(markdown())
