import subprocess
from functools import partial

from mininet.link import Link
from mininet.net import Mininet
from mininet.node import OVSKernelSwitch, RemoteController

from slicing import layout
from slicing.config import load_config
from slicing.network import load_network

SEND_BUFFER_MAX_BYTES = 8388608


def build_network(controller_ip=None, controller_port=None, config=None, network=None):
    config = config or load_config()
    network = network or load_network(slice_names=config.slices)
    controller_ip = controller_ip or layout.CONTROLLER_REST_HOST
    controller_port = controller_port or layout.CONTROLLER_OPENFLOW_PORT

    switch_class = partial(OVSKernelSwitch, protocols="OpenFlow13", failMode="secure")
    net = Mininet(switch=switch_class, link=Link, controller=None, autoSetMacs=False, build=False)
    net.addController("c0", controller=RemoteController, ip=controller_ip, port=controller_port)

    switches = {}
    for dpid, name in layout.SWITCH_NAMES.items():
        switches[dpid] = net.addSwitch(name, dpid=layout.SWITCH_DPIDS[dpid])

    for host in network.hosts.values():
        added = net.addHost(host.name, ip=host.ip + "/24", mac=host.mac)
        net.addLink(added, switches[host.switch], port1=0, port2=host.port, cls=Link)

    net.addLink(
        switches[1],
        switches[2],
        port1=layout.TRUNK_PORT,
        port2=layout.TRUNK_PORT,
        cls=Link,
    )

    net.build()
    for name in layout.SWITCH_NAMES.values():
        subprocess.run(
            ["ip", "link", "set", "%s-eth%d" % (name, layout.TRUNK_PORT), "txqueuelen", str(config.trunk_txqueuelen)],
            check=True,
        )
    net.start()
    for host in net.hosts:
        host.cmd("sysctl -w net.core.wmem_max=%d" % SEND_BUFFER_MAX_BYTES)
    return net
