# 登録コマンド一覧

`python -m backend.drivers.catalog > docs/commands.md` で `backend/drivers/catalog.py` から生成します。手で編集しないでください。

- 初回起動時（`install.sh`・`upgrade.sh` の DB 初期化）に、未登録の OS/コマンドだけが版 1 として追加されます。既存の版は書き換えません。
- running-config・コンテキストの running-config・show tech-support は機密扱いで、Admin の承認後に使えます。
- 【VRF】 は VRF 指定に対応したコマンドで、括弧内が VRF 指定時の実行文字列です（`{vrf}` に VRF 名が入ります）。
- FortiOS・ASA・PAN-OS の 【全体】 はグローバル／システムで 1 回だけ実行します。印のないコマンドは選択した VDOM・コンテキスト・vsys ごとに実行します。
  - FortiOS（VDOM 有効）：`sudo <VDOM> <コマンド>`、全体は `sudo global <コマンド>`（FortiOS 7.0 以降）。旧版は VDOM 限定の読み取り専用アカウントを機器に登録します。
  - ASA（マルチコンテキスト）：`changeto context <名前>` → 実行 → `changeto system`。
  - PAN-OS（マルチ vsys）：`set system setting target-vsys <vsys>` → 実行 → `set system setting target-vsys none`。
- 文字列はベンダー資料に基づきます。OS 版・機種・権限による差は実機で確認し、[受入試験](acceptance.md) に記録してください。

## 基本情報

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| バージョン | `show version` | `show version` | `show version` | `show version` | `get system status` 【全体】 | `show version` 【全体】 | `show system info` 【全体】 |
| running-config ※機密・要承認 | `show running-config` | `show running-config` | `show running-config` | `show running-config` | `show full-configuration` 【全体】 | `show running-config` 【全体】 | `show config running` 【全体】 |
| コンテキストの running-config ※機密・要承認 | — | — | — | — | `show full-configuration` | `show running-config` | — |
| ライセンス | — | `show license summary` | — | `show license usage` | `get system fortiguard-service status` 【全体】 | `show activation-key` 【全体】 | `request license info` 【全体】 |
| 時刻 | `show clock` | `show clock` | `show clock` | `show clock` | — | `show clock` 【全体】 | `show clock` 【全体】 |
| ログイン中の管理者 | `show users` | `show users` | `show users` | `show users` | `get system admin list` 【全体】 | `show ssh sessions` 【全体】 | `show admins` 【全体】 |

## ハードウェア・リソース

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| インベントリ | `show inventory` | `show inventory` | `show inventory` | `show inventory` | `get hardware status` 【全体】 | `show inventory` 【全体】 | — |
| 電源・ファン・温度 | `show environment all` | `show environment all` | `show environment all` | `show environment` | `execute sensor list` 【全体】 | `show environment` 【全体】 | `show system environmentals` 【全体】 |
| モジュール・プラットフォーム | — | `show platform` | `show platform` | `show module` | — | — | — |
| CPU | `show processes cpu` | `show processes cpu` | `show processes cpu` | `show system resources` | `get system performance status` 【全体】 | `show cpu usage` 【全体】 | `show system resources` 【全体】 |
| メモリ | `show processes memory sorted` | `show processes memory sorted` | `show memory summary` | `show processes memory` | `diagnose hardware sysinfo memory` 【全体】 | `show memory` 【全体】 | — |

## インターフェース

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| インターフェース詳細 | `show interfaces` | `show interfaces` | `show interfaces` | `show interface` | `get system interface` 【全体】 | `show interface` | `show interface all` |
| インターフェース一覧（IP） | `show ip interface brief` 【VRF】(`show ip vrf interfaces {vrf}`) | `show ip interface brief` 【VRF】(`show ip vrf interfaces {vrf}`) | `show ipv4 interface brief` 【VRF】(`show ipv4 vrf {vrf} interface brief`) | `show ip interface brief` 【VRF】(`show ip interface brief vrf {vrf}`) | `get system interface physical` 【全体】 | `show interface ip brief` | `show interface logical` |
| IPv6 インターフェース | `show ipv6 interface brief` | `show ipv6 interface brief` | `show ipv6 interface brief` 【VRF】(`show ipv6 vrf {vrf} interface brief`) | `show ipv6 interface brief` 【VRF】(`show ipv6 interface brief vrf {vrf}`) | — | `show ipv6 interface brief` | — |
| ポート状態 | `show interfaces status` | `show interfaces status` | — | `show interface status` | — | — | — |
| エラーカウンター | `show interfaces counters errors` | `show interfaces counters errors` | — | `show interface counters errors` | — | — | — |
| 光モジュール | `show interfaces transceiver` | `show interfaces transceiver` | `show controllers optics all` | `show interface transceiver details` | — | — | — |
| ポートチャネル・LACP | `show etherchannel summary` | `show etherchannel summary` | `show bundle` | `show port-channel summary` | — | `show port-channel summary` 【全体】 | `show lacp aggregate-ethernet all` 【全体】 |

## L2・近隣（VLAN・STP・MAC・ARP・CDP/LLDP）

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| VLAN | `show vlan brief` | `show vlan brief` | — | `show vlan brief` | — | — | — |
| トランク | `show interfaces trunk` | `show interfaces trunk` | — | `show interface trunk` | — | — | — |
| スパニングツリー | `show spanning-tree` | `show spanning-tree` | — | `show spanning-tree` | — | — | — |
| MAC アドレステーブル | `show mac address-table` | `show mac address-table` | — | `show mac address-table` | — | — | `show mac all` 【全体】 |
| ARP | `show ip arp` 【VRF】(`show ip arp vrf {vrf}`) | `show ip arp` 【VRF】(`show ip arp vrf {vrf}`) | `show arp` 【VRF】(`show arp vrf {vrf}`) | `show ip arp` 【VRF】(`show ip arp vrf {vrf}`) | `get system arp` | `show arp` | `show arp all` 【全体】 |
| IPv6 近隣 | `show ipv6 neighbors` 【VRF】(`show ipv6 neighbors vrf {vrf}`) | `show ipv6 neighbors` 【VRF】(`show ipv6 neighbors vrf {vrf}`) | `show ipv6 neighbors` 【VRF】(`show ipv6 neighbors vrf {vrf}`) | `show ipv6 neighbor` 【VRF】(`show ipv6 neighbor vrf {vrf}`) | `diagnose ipv6 neighbor-cache list` | `show ipv6 neighbor` | — |
| CDP 近隣 | `show cdp neighbors detail` | `show cdp neighbors detail` | `show cdp neighbors detail` | `show cdp neighbors detail` | — | — | — |
| LLDP 近隣 | `show lldp neighbors detail` | `show lldp neighbors detail` | `show lldp neighbors detail` | `show lldp neighbors detail` | `diagnose lldprx neighbor summary` 【全体】 | — | `show lldp neighbors all` 【全体】 |

## ルーティング・VRF

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| IPv4 経路 | `show ip route` 【VRF】(`show ip route vrf {vrf}`) | `show ip route` 【VRF】(`show ip route vrf {vrf}`) | `show route` 【VRF】(`show route vrf {vrf}`) | `show ip route` 【VRF】(`show ip route vrf {vrf}`) | `get router info routing-table all` | `show route` | `show routing route` 【全体】 |
| 経路数の要約 | `show ip route summary` 【VRF】(`show ip route vrf {vrf} summary`) | `show ip route summary` 【VRF】(`show ip route vrf {vrf} summary`) | `show route summary` 【VRF】(`show route vrf {vrf} summary`) | `show ip route summary` 【VRF】(`show ip route summary vrf {vrf}`) | `get router info routing-table database` | `show route summary` | `show routing summary` 【全体】 |
| IPv6 経路 | `show ipv6 route` 【VRF】(`show ipv6 route vrf {vrf}`) | `show ipv6 route` 【VRF】(`show ipv6 route vrf {vrf}`) | `show route ipv6` 【VRF】(`show route vrf {vrf} ipv6`) | `show ipv6 route` 【VRF】(`show ipv6 route vrf {vrf}`) | `get router info6 routing-table` | `show ipv6 route` | — |
| スタティック経路 | `show ip route static` 【VRF】(`show ip route vrf {vrf} static`) | `show ip route static` 【VRF】(`show ip route vrf {vrf} static`) | `show route static` 【VRF】(`show route vrf {vrf} static`) | `show ip route static` 【VRF】(`show ip route static vrf {vrf}`) | `get router info routing-table static` | `show route static` | — |
| ルーティングプロトコル概要 | `show ip protocols` 【VRF】(`show ip protocols vrf {vrf}`) | `show ip protocols` 【VRF】(`show ip protocols vrf {vrf}`) | `show protocols` | — | — | — | — |
| VRF 一覧 | `show vrf` | `show vrf` | `show vrf all` | `show vrf` | — | — | — |
| VRF 詳細 | `show vrf detail` 【VRF】(`show vrf detail {vrf}`) | `show vrf detail` 【VRF】(`show vrf detail {vrf}`) | `show vrf all detail` 【VRF】(`show vrf {vrf} detail`) | `show vrf detail` 【VRF】(`show vrf {vrf} detail`) | — | — | — |
| ポリシーベースルーティング | `show ip policy` | `show ip policy` | — | `show ip policy` | `diagnose firewall proute list` | — | `show running pbf-policy` |
| ルートマップ・RPL | `show route-map` | `show route-map` | `show rpl` | `show route-map` | — | — | — |
| プレフィックスリスト | `show ip prefix-list` | `show ip prefix-list` | `show rpl prefix-set` | `show ip prefix-list` | — | — | — |

## BGP

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| BGP ネイバー要約 | `show ip bgp summary` 【VRF】(`show ip bgp vpnv4 vrf {vrf} summary`) | `show ip bgp summary` 【VRF】(`show ip bgp vpnv4 vrf {vrf} summary`) | `show bgp summary` 【VRF】(`show bgp vrf {vrf} summary`) | `show ip bgp summary` 【VRF】(`show ip bgp summary vrf {vrf}`) | `get router info bgp summary` | `show bgp summary` | `show routing protocol bgp summary` 【全体】 |
| BGP ネイバー詳細 | `show ip bgp neighbors` 【VRF】(`show ip bgp vpnv4 vrf {vrf} neighbors`) | `show ip bgp neighbors` 【VRF】(`show ip bgp vpnv4 vrf {vrf} neighbors`) | `show bgp neighbors` 【VRF】(`show bgp vrf {vrf} neighbors`) | `show ip bgp neighbors` 【VRF】(`show ip bgp neighbors vrf {vrf}`) | `get router info bgp neighbors` | `show bgp neighbors` | `show routing protocol bgp peer` 【全体】 |
| BGP テーブル | `show ip bgp` 【VRF】(`show ip bgp vpnv4 vrf {vrf}`) | `show ip bgp` 【VRF】(`show ip bgp vpnv4 vrf {vrf}`) | `show bgp` 【VRF】(`show bgp vrf {vrf}`) | `show ip bgp` 【VRF】(`show ip bgp vrf {vrf}`) | `get router info bgp network` | `show bgp` | `show routing protocol bgp loc-rib` 【全体】 |
| BGP IPv6 要約 | `show bgp ipv6 unicast summary` 【VRF】(`show bgp vpnv6 unicast vrf {vrf} summary`) | `show bgp ipv6 unicast summary` 【VRF】(`show bgp vpnv6 unicast vrf {vrf} summary`) | `show bgp ipv6 unicast summary` 【VRF】(`show bgp vrf {vrf} ipv6 unicast summary`) | `show bgp ipv6 unicast summary` 【VRF】(`show bgp ipv6 unicast summary vrf {vrf}`) | `get router info6 bgp summary` | `show bgp ipv6 unicast summary` | — |
| BGP VPNv4 要約 | `show ip bgp vpnv4 all summary` | `show ip bgp vpnv4 all summary` | `show bgp vpnv4 unicast summary` | `show bgp vpnv4 unicast summary` | — | — | — |
| BGP EVPN 要約 | — | `show bgp l2vpn evpn summary` | `show bgp l2vpn evpn summary` | `show bgp l2vpn evpn summary` | — | — | — |

## OSPF

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| OSPF プロセス | `show ip ospf` | `show ip ospf` | `show ospf` 【VRF】(`show ospf vrf {vrf}`) | `show ip ospf` 【VRF】(`show ip ospf vrf {vrf}`) | `get router info ospf status` | `show ospf` | `show routing protocol ospf summary` 【全体】 |
| OSPF ネイバー | `show ip ospf neighbor` | `show ip ospf neighbor` | `show ospf neighbor` 【VRF】(`show ospf vrf {vrf} neighbor`) | `show ip ospf neighbors` 【VRF】(`show ip ospf neighbors vrf {vrf}`) | `get router info ospf neighbor` | `show ospf neighbor` | `show routing protocol ospf neighbor` 【全体】 |
| OSPF インターフェース | `show ip ospf interface brief` | `show ip ospf interface brief` | `show ospf interface brief` 【VRF】(`show ospf vrf {vrf} interface brief`) | `show ip ospf interface brief` 【VRF】(`show ip ospf interface brief vrf {vrf}`) | `get router info ospf interface` | `show ospf interface` | `show routing protocol ospf interface` 【全体】 |
| OSPF データベース | `show ip ospf database` | `show ip ospf database` | `show ospf database` 【VRF】(`show ospf vrf {vrf} database`) | `show ip ospf database` 【VRF】(`show ip ospf database vrf {vrf}`) | `get router info ospf database brief` | `show ospf database` | `show routing protocol ospf lsdb` 【全体】 |
| OSPFv3 ネイバー | `show ospfv3 neighbor` | `show ospfv3 neighbor` | `show ospfv3 neighbor` 【VRF】(`show ospfv3 vrf {vrf} neighbor`) | `show ospfv3 neighbors` 【VRF】(`show ospfv3 neighbors vrf {vrf}`) | `get router info6 ospf neighbor` | `show ipv6 ospf neighbor` | `show routing protocol ospfv3 neighbor` 【全体】 |

## EIGRP

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| EIGRP ネイバー | `show ip eigrp neighbors` 【VRF】(`show ip eigrp vrf {vrf} neighbors`) | `show ip eigrp neighbors` 【VRF】(`show ip eigrp vrf {vrf} neighbors`) | `show eigrp neighbors` 【VRF】(`show eigrp vrf {vrf} neighbors`) | `show ip eigrp neighbors` 【VRF】(`show ip eigrp neighbors vrf {vrf}`) | — | `show eigrp neighbors` | — |
| EIGRP トポロジー | `show ip eigrp topology` 【VRF】(`show ip eigrp vrf {vrf} topology`) | `show ip eigrp topology` 【VRF】(`show ip eigrp vrf {vrf} topology`) | `show eigrp topology` 【VRF】(`show eigrp vrf {vrf} topology`) | `show ip eigrp topology` 【VRF】(`show ip eigrp topology vrf {vrf}`) | — | `show eigrp topology` | — |

## IS-IS・RIP

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| IS-IS 隣接 | `show isis neighbors` | `show isis neighbors` | `show isis neighbors` | `show isis adjacency` | `get router info isis neighbor` | — | — |
| IS-IS データベース | `show isis database` | `show isis database` | `show isis database` | `show isis database` | — | — | — |
| RIP データベース | `show ip rip database` | `show ip rip database` | `show rip` | `show ip rip` | `get router info rip database` | — | — |

## BFD

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| BFD セッション | `show bfd neighbors` | `show bfd neighbors` | `show bfd session` | `show bfd neighbors` 【VRF】(`show bfd neighbors vrf {vrf}`) | `get router info bfd neighbor` | `show bfd neighbors` | `show routing bfd summary` 【全体】 |
| BFD 詳細 | `show bfd neighbors details` | `show bfd neighbors details` | `show bfd session detail` | `show bfd neighbors details` 【VRF】(`show bfd neighbors vrf {vrf} details`) | — | `show bfd neighbors details` | `show routing bfd details` 【全体】 |

## 冗長化（HSRP・VRRP・GLBP・HA・vPC）

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| HSRP 要約 | `show standby brief` | `show standby brief` | `show hsrp brief` | `show hsrp brief` | — | — | — |
| HSRP 詳細 | `show standby` | `show standby` | `show hsrp detail` | `show hsrp detail` | — | — | — |
| VRRP | `show vrrp brief` | `show vrrp brief` | `show vrrp brief` | `show vrrp` | `get router info vrrp` | — | — |
| GLBP | `show glbp brief` | `show glbp brief` | — | — | — | — | — |
| HA・フェイルオーバー・冗長構成 | `show redundancy` | `show redundancy` | `show redundancy` | `show system redundancy status` | `get system ha status` 【全体】 | `show failover` 【全体】 | `show high-availability state` 【全体】 |
| スイッチスタック | — | `show switch` | — | — | — | — | — |
| vPC | — | — | — | `show vpc` | — | — | — |

## マルチキャスト（PIM・IGMP）

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| PIM ネイバー | `show ip pim neighbor` 【VRF】(`show ip pim vrf {vrf} neighbor`) | `show ip pim neighbor` 【VRF】(`show ip pim vrf {vrf} neighbor`) | `show pim neighbor` 【VRF】(`show pim vrf {vrf} neighbor`) | `show ip pim neighbor` 【VRF】(`show ip pim neighbor vrf {vrf}`) | `get router info multicast pim sparse-mode neighbour` | `show pim neighbor` | `show routing multicast pim neighbor` 【全体】 |
| マルチキャスト経路 | `show ip mroute` 【VRF】(`show ip mroute vrf {vrf}`) | `show ip mroute` 【VRF】(`show ip mroute vrf {vrf}`) | `show mrib route` 【VRF】(`show mrib vrf {vrf} route`) | `show ip mroute` 【VRF】(`show ip mroute vrf {vrf}`) | — | `show mroute` | `show routing multicast fib` 【全体】 |
| IGMP グループ | `show ip igmp groups` 【VRF】(`show ip igmp vrf {vrf} groups`) | `show ip igmp groups` 【VRF】(`show ip igmp vrf {vrf} groups`) | `show igmp groups` 【VRF】(`show igmp vrf {vrf} groups`) | `show ip igmp groups` 【VRF】(`show ip igmp groups vrf {vrf}`) | — | `show igmp group` | `show routing multicast igmp membership` 【全体】 |
| IGMP スヌーピング | `show ip igmp snooping groups` | `show ip igmp snooping groups` | — | `show ip igmp snooping groups` | — | — | — |

## MPLS・EVPN・VXLAN

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| LDP ネイバー | `show mpls ldp neighbor` | `show mpls ldp neighbor` | `show mpls ldp neighbor` | `show mpls ldp neighbor` | — | — | — |
| MPLS 転送テーブル | `show mpls forwarding-table` 【VRF】(`show mpls forwarding-table vrf {vrf}`) | `show mpls forwarding-table` 【VRF】(`show mpls forwarding-table vrf {vrf}`) | `show mpls forwarding` | `show mpls switching` | — | — | — |
| MPLS インターフェース | `show mpls interfaces` | `show mpls interfaces` | `show mpls interfaces` | — | — | — | — |
| L2VPN | — | `show xconnect all` | `show l2vpn xconnect` | — | — | — | — |
| VXLAN NVE ピア | — | `show nve peers` | — | `show nve peers` | — | — | — |
| VXLAN VNI | — | `show nve vni` | — | `show nve vni` | — | — | — |

## VPN（IKE・IPsec・リモートアクセス）

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| VPN 要約 | `show crypto session` | `show crypto session` | — | — | `get vpn ipsec tunnel summary` | `show vpn-sessiondb summary` | `show vpn flow` 【全体】 |
| IKE SA | `show crypto isakmp sa` | `show crypto isakmp sa` | — | — | `diagnose vpn ike gateway list` | `show crypto isakmp sa` | `show vpn ike-sa` 【全体】 |
| IKEv2 SA | `show crypto ikev2 sa` | `show crypto ikev2 sa` | — | — | — | `show crypto ikev2 sa` | — |
| IPsec SA | `show crypto ipsec sa` | `show crypto ipsec sa` | — | — | `diagnose vpn tunnel list` | `show crypto ipsec sa` | `show vpn ipsec-sa` 【全体】 |
| リモートアクセス接続 | — | — | — | — | `get vpn ssl monitor` | `show vpn-sessiondb anyconnect` | `show global-protect-gateway current-user` 【全体】 |

## ACL・ポリシー・NAT・セッション

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| ACL | `show access-lists` | `show access-lists` | `show access-lists` | `show ip access-lists` | — | `show access-list` | — |
| セキュリティポリシー | — | — | — | — | `show firewall policy` | — | `show running security-policy` |
| NAT | `show ip nat translations` 【VRF】(`show ip nat translations vrf {vrf}`) | `show ip nat translations` 【VRF】(`show ip nat translations vrf {vrf}`) | — | — | — | `show xlate` | `show running nat-policy` |
| NAT 統計 | `show ip nat statistics` | `show ip nat statistics` | — | — | — | `show nat` | — |
| セッション数 | — | — | — | — | `diagnose sys session stat` | `show conn count` | `show session info` 【全体】 |

## NTP・DHCP・管理

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| NTP | `show ntp associations` | `show ntp associations` | `show ntp associations` | `show ntp peer-status` | `diagnose sys ntp status` 【全体】 | `show ntp associations` 【全体】 | `show ntp` 【全体】 |
| DHCP 払い出し | `show ip dhcp binding` | `show ip dhcp binding` | — | — | `execute dhcp lease-list` | `show dhcpd binding` | — |
| SNMP | `show snmp` | `show snmp` | — | `show snmp` | — | — | — |

## ログ

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| ログバッファ | `show logging` | `show logging` | `show logging` | `show logging logfile` | — | `show logging` | `show log system direction equal backward` 【全体】 |

## テクニカルサポート

| 項目 | IOS | IOS-XE | IOS-XR | NX-OS | FortiOS | ASA | PAN-OS |
|---|---|---|---|---|---|---|---|
| show tech-support ※機密・要承認 | `show tech-support` | `show tech-support` | — | `show tech-support brief` | — | `show tech-support` 【全体】 | — |

