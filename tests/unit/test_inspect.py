from slicing.inspect_tools import describe_match, parse_classes, parse_flows, parse_rate_bps

FLOWS = """OFPST_FLOW reply (OF1.3) (xid=0x2):
 cookie=0x0, duration=3.587s, table=0, n_packets=0, n_bytes=0, priority=500,dl_dst=00:00:00:00:00:03 actions=output:2
 cookie=0x0, duration=3.587s, table=0, n_packets=7, n_bytes=700, priority=250,udp,tp_dst=0x2800/0xffc0 actions=set_queue:1,output:32
 cookie=0x0, duration=3.587s, table=0, n_packets=0, n_bytes=0, priority=250,tcp,tp_dst=0x28c0/0xffc0 actions=set_queue:2,output:32
 cookie=0x0, duration=3.587s, table=0, n_packets=3, n_bytes=294, priority=100,ip,nw_src=10.0.0.1 actions=set_queue:1,output:32
 cookie=0x0, duration=3.586s, table=0, n_packets=35, n_bytes=3102, priority=1 actions=set_queue:2,output:32
"""

CLASSES = """class htb 1:1 parent 1:fffe prio 0 rate 12Kbit ceil 10Mbit burst 1563b cburst 1564b
 Sent 426 bytes 5 pkt (dropped 0, overlimits 0 requeues 0)
 backlog 0b 0p requeues 0
 lended: 5 borrowed: 0 giants: 0

class htb 1:fffe root rate 10Mbit ceil 10Mbit burst 1500b cburst 1500b
 Sent 2100 bytes 24 pkt (dropped 0, overlimits 0 requeues 0)
 backlog 0b 0p requeues 0

class htb 1:2 parent 1:fffe prio 0 rate 3Mbit ceil 3Mbit burst 1563b cburst 1563b
 Sent 2745280 bytes 2229 pkt (dropped 293, overlimits 2219 requeues 0)
 backlog 85698b 69p requeues 0
 lended: 2229 borrowed: 0 giants: 0

class htb 1:4 parent 1:fffe prio 0 rate 3500Kbit ceil 3500Kbit burst 1564b cburst 1564b
 Sent 0 bytes 0 pkt (dropped 0, overlimits 0 requeues 0)
 backlog 0b 0p requeues 0
"""


def test_rate_parsing():
    assert parse_rate_bps("3Mbit") == 3000000
    assert parse_rate_bps("12Kbit") == 12000
    assert parse_rate_bps("3500Kbit") == 3500000
    assert parse_rate_bps("garbage") == 0


def test_flow_parsing_keeps_priority_order_and_queue():
    flows = parse_flows(FLOWS)
    assert [flow["priority"] for flow in flows] == [500, 250, 250, 100, 1]
    udp = flows[1]
    assert udp["queue"] == 1 and udp["output"] == 32 and udp["packets"] == 7 and udp["bytes"] == 700
    assert udp["match"] == "udp,tp_dst=0x2800/0xffc0"
    assert flows[0]["queue"] is None and flows[0]["output"] == 2
    assert flows[-1]["match"] == "" and flows[-1]["packets"] == 35


def test_class_parsing_skips_root_class_keeps_default_queue_and_reads_counters():
    classes = parse_classes(CLASSES)
    assert [item["queue"] for item in classes] == [0, 1, 3]
    first = classes[1]
    assert first["rate_bps"] == 3000000 and first["ceil_bps"] == 3000000
    assert first["dropped"] == 293 and first["backlog_packets"] == 69 and first["sent_packets"] == 2229
    assert classes[2]["rate_bps"] == 3500000


def test_match_descriptions_are_readable():
    assert describe_match("udp,tp_dst=0x2800/0xffc0") == "UDP to ports 10240 to 10303"
    assert describe_match("tcp,tp_dst=0x28c0/0xffc0") == "TCP to ports 10432 to 10495"
    assert describe_match("ip,nw_src=10.0.0.1") == "IP from 10.0.0.1"
    assert describe_match("arp") == "ARP"
    assert describe_match("") == "everything else"
    assert describe_match("dl_dst=00:00:00:00:00:03") == "traffic to MAC 00:00:00:00:00:03"
