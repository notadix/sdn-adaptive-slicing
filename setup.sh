#!/bin/bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
VENV="${RYU_ENV:-$HOME/ryu-env}"
PYTHON_VERSION="3.9"
PASS_COUNT=0
FAIL_COUNT=0
RESULTS=()

if [ "$(id -u)" -ne 0 ]; then
    echo "setup.sh must run as root. Use: sudo ./setup.sh"
    exit 1
fi

record() {
    local name="$1"
    local status="$2"
    local detail="$3"
    if [ "$status" = "PASS" ]; then
        PASS_COUNT=$((PASS_COUNT + 1))
    else
        FAIL_COUNT=$((FAIL_COUNT + 1))
    fi
    RESULTS+=("$(printf '%-6s %-38s %s' "$status" "$name" "$detail")")
}

export DEBIAN_FRONTEND=noninteractive

echo "== Installing system packages"
echo "wireshark-common wireshark-common/install-setuid boolean false" | debconf-set-selections
PACKAGES="mininet openvswitch-switch iperf3 tshark python3-pip python3-venv git net-tools curl iproute2 iputils-ping psmisc procps"
MISSING=""
for package in $PACKAGES; do
    dpkg -s "$package" >/dev/null 2>&1 || MISSING="$MISSING $package"
done
if [ -n "$MISSING" ]; then
    apt-get update -qq
    apt-get install -y -qq $MISSING
else
    echo "all system packages already installed"
fi

echo "== Starting Open vSwitch"
modprobe openvswitch 2>/dev/null
modprobe sch_htb 2>/dev/null
if command -v systemctl >/dev/null 2>&1 && [ "$(ps -p 1 -o comm= 2>/dev/null)" = "systemd" ]; then
    systemctl start openvswitch-switch 2>/dev/null || service openvswitch-switch start
else
    service openvswitch-switch start
fi

echo "== Python $PYTHON_VERSION environment for Ryu"
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
if [ ! -x "$VENV/bin/python" ]; then
    uv venv --python "$PYTHON_VERSION" "$VENV"
fi
. "$VENV/bin/activate"
uv pip install -q "setuptools==58.0.0" wheel pip pbr
if ! python -c "import ryu" 2>/dev/null; then
    pip install -q --no-build-isolation --no-deps "ryu==4.34"
    pip install -q "eventlet==0.30.2" "dnspython<2.0" msgpack netaddr "oslo.config" routes six tinyrpc webob ovs packaging
fi
uv pip install -q matplotlib pandas flask flask-cors pytest requests numpy
MININET_DIR="$(/usr/bin/python3 -c 'import mininet,os;print(os.path.dirname(mininet.__file__))' 2>/dev/null)"
SITE_DIR="$(python -c 'import site;print(site.getsitepackages()[0])')"
if [ -n "$MININET_DIR" ] && [ ! -e "$SITE_DIR/mininet" ]; then
    ln -sfn "$MININET_DIR" "$SITE_DIR/mininet"
fi

echo "== Verifying"
export PYTHONPATH="$HERE"

if ryu-manager --version >/tmp/ryu_version.txt 2>&1; then
    record "ryu-manager" PASS "$(cat /tmp/ryu_version.txt)"
else
    record "ryu-manager" FAIL "$(cat /tmp/ryu_version.txt)"
fi

python -c "import eventlet; assert eventlet.__version__ == '0.30.2'" 2>/dev/null \
    && record "eventlet pinned" PASS "0.30.2" || record "eventlet pinned" FAIL "expected 0.30.2"

python -c "import mininet.net, flask, pandas, matplotlib, pytest" 2>/dev/null \
    && record "python libraries" PASS "mininet flask pandas matplotlib pytest" \
    || record "python libraries" FAIL "import failed"

iperf3 --version >/dev/null 2>&1 && record "iperf3" PASS "$(iperf3 --version | head -1)" || record "iperf3" FAIL "missing"
tshark --version >/dev/null 2>&1 && record "tshark" PASS "$(tshark --version | head -1)" || record "tshark" FAIL "missing"

if ovs-vsctl show >/dev/null 2>&1; then
    record "open vswitch" PASS "$(ovs-vsctl get Open_vSwitch . ovs_version)"
else
    record "open vswitch" FAIL "ovs-vsctl show failed"
fi

if lsmod | grep -q "^openvswitch"; then
    record "kernel datapath" PASS "openvswitch module loaded"
else
    record "kernel datapath" FAIL "openvswitch kernel module missing, see README troubleshooting"
fi

PING_OUTPUT="$(mn --test pingall 2>&1)"
if echo "$PING_OUTPUT" | grep -q "0% dropped"; then
    record "mininet pingall" PASS "0% dropped"
else
    record "mininet pingall" FAIL "$(echo "$PING_OUTPUT" | grep -i dropped | head -1)"
fi
mn -c >/dev/null 2>&1

ovs-vsctl --if-exists del-br probe0 >/dev/null 2>&1
ip link delete vprobe0 >/dev/null 2>&1
ip link add vprobe0 type veth peer name vprobe1 && ip link set vprobe0 up && ip link set vprobe1 up
ovs-vsctl add-br probe0 -- add-port probe0 vprobe0 >/dev/null 2>&1
ovs-vsctl set port vprobe0 qos=@q -- --id=@q create qos type=linux-htb other-config:max-rate=10000000 \
    queues:1=@q1 queues:2=@q2 -- --id=@q1 create queue other-config:min-rate=3000000 other-config:max-rate=3000000 \
    -- --id=@q2 create queue other-config:min-rate=3000000 other-config:max-rate=3000000 >/dev/null 2>&1
if tc class show dev vprobe0 | grep -q "1:2"; then
    record "htb queues on ovs port" PASS "classes created on kernel datapath"
else
    record "htb queues on ovs port" FAIL "no htb classes found"
fi
QUEUE_UUID="$(ovs-vsctl --bare --columns=_uuid find queue other_config:max-rate=3000000 | head -1)"
ovs-vsctl set queue "$QUEUE_UUID" other-config:max-rate=5000000 >/dev/null 2>&1
if tc class show dev vprobe0 | grep -q "ceil 5Mbit"; then
    record "runtime queue rate change" PASS "ceil changed 3Mbit to 5Mbit"
else
    record "runtime queue rate change" FAIL "rate change not visible in tc"
fi
ovs-vsctl clear port vprobe0 qos >/dev/null 2>&1
ovs-vsctl del-br probe0 >/dev/null 2>&1
ip link delete vprobe0 >/dev/null 2>&1

python -c "from slicing.config import load_config; load_config()" 2>/tmp/config_check.txt \
    && record "project config valid" PASS "config/slicing.json" \
    || record "project config valid" FAIL "$(cat /tmp/config_check.txt | tail -1)"

echo
echo "================ Setup checklist ================"
for line in "${RESULTS[@]}"; do
    echo "$line"
done
echo "-------------------------------------------------"
echo "passed: $PASS_COUNT   failed: $FAIL_COUNT"
if [ "$FAIL_COUNT" -eq 0 ]; then
    echo "SETUP OK"
    exit 0
fi
echo "SETUP INCOMPLETE"
exit 1
