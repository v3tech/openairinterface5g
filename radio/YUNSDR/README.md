<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Using YunSDR radios with OpenAirInterface

The `YUNSDR` radio backend supports both sides of an OpenAirInterface radio link: the eNB and UE for LTE,
and the gNB and UE for 5G NR. It uses the YunSDR SDK to tune the radio, set gains and stream timestamped
I/Q samples. At startup, the backend reads the board model and selects the RF bandwidth and transmit timing
advance for the requested sample rate.

Board profiles cover the Y230, Y240, Y380, Y390 (TDD only), Y590neo, Y750 and Y790, as well as the IQX7100,
IQX7200, IQX7400, IQX8400 and IQX8800. The backend also recognizes the IQX7402 and IQX8402 split-mode
identifiers.

This guide uses the IQX7400, a PCIe Gen2 ×8 radio with four transmit and four receive channels. It covers
300 MHz to 6 GHz with 122.88 MHz of instantaneous bandwidth. The base-station examples were tested on this
board across LTE bands 1, 7, 38 and 40 and NR bands n1 and n78. The n78 examples cover 40 and 100 MHz in
both 1×1 and 2×2 configurations. The 100 MHz examples also include a four-layer downlink profile.
[IQX7400 specifications](https://www.yunsdr.com/resource-center/iqx7400/specification)

The commands below are for an x86_64 RAN host.

## Install the card and check the PCIe link

Use Ubuntu 22.04 LTS or later. For host sizing, the reference configuration is an AMD Ryzen 9 7950X
(16 cores, 32 threads) with 32 GB of RAM.

Power down the host and install the IQX7400 in a PCIe Gen2 or newer slot wired for at least eight lanes.
Check the motherboard manual if the slot shares lanes with another device. A full-length slot can be wired as x4.

After boot, the LED beside the **TX1 RF connector** should blink yellow. Install `pciutils` if needed and check
the negotiated link for each card.

```bash
sudo apt update
sudo apt install -y pciutils git
sudo lspci -d 10ee: -vvv | grep LnkSta:
```

For each IQX7400, look for **`Speed 5GT/s` and `Width x8`** on the same line. The card operates at Gen2 x8.
If the command prints nothing, check that the board is seated and the slot is enabled. If the speed or width differs,
check the slot wiring and firmware settings. Resolve the link issue before starting OAI. On a host with other Xilinx
devices, use `lspci -nn -d 10ee:` to list their PCI addresses and inspect each board with `sudo lspci -s <address> -vvv`.

## Install the SDK and driver

Clone the YunSDR branch. Run the following commands in the same shell so the repository path stays available.

```bash
git clone --branch develop-nr-yunsdr --single-branch https://github.com/v3tech/openairinterface5g.git
cd openairinterface5g
export OPENAIR_DIR="$PWD"
cd cmake_targets
./build_oai -I -w YUNSDR
```

On Ubuntu the installer installs the SDK runtime dependencies, DKMS and matching distribution kernel headers as needed.
For a custom kernel, provide its configured build tree at `/lib/modules/$(uname -r)/build`. The installer places `libyunsdr_ss.so` in `/usr/local/lib`, installs `yunsdr_api_ss.h` in `/usr/local/include`,
and uses DKMS to build XDMA for the running kernel. Load the module and check the driver binding.

```bash
dkms status -m xdma -k "$(uname -r)"
sudo modprobe xdma
lspci -nnk -d 10ee:
```

Look for `installed` in the DKMS output and `Kernel driver in use: xdma` on the board's PCI entry.
If Secure Boot rejects the module signature, follow the [XDMA driver guide][xdma].

## Identify boards in a multi-card host

Get `yunsdr_ss_util` from the driver repository and list the device numbers before starting a softmodem.

```bash
cd "$OPENAIR_DIR/.."
git clone --depth 1 https://github.com/v3tech/YunSDR-Driver.git
cd YunSDR-Driver/SDK/x86_64
util=../tools/yunsdr_ss_util
sudo "$util" -l
```

Select one of the listed device numbers and run `led`. The following command identifies device 0.

```bash
sudo "$util" -s 0 -c led
```

On the selected IQX7400, the LED beside TX1 turns **solid green for five seconds**, then resumes blinking yellow.
Repeat the command for each remaining number, for example `sudo "$util" -s 1 -c led` for device 1.
In the OAI configuration, set the `dev=` part of `RUs.sdr_addrs` to match that number.
Use `dev=pcies:0` for device 0 or `dev=pcies:1` for device 1. Keep the other options in that string.
See the [YunSDR utility guide][util] for the full command list.

## Build the LTE and NR base stations and UEs

```bash
cd "$OPENAIR_DIR/cmake_targets"
./build_oai -w YUNSDR --eNB --UE --gNB --nrUE --ninja
```

The executables and the YunSDR radio module are in `cmake_targets/ran_build/build`.
For other build targets, see the [OAI build guide][build].

## Choose a cell configuration

The LTE examples are in `targets/PROJECTS/GENERIC-LTE-EPC/CONF`. The NR standalone (SA) examples are in
`targets/PROJECTS/GENERIC-NR-5GC/CONF`.

| Cell | Bandwidth (MHz) | RF chains | Center frequency (MHz, DL / UL) | Configuration file |
| --- | ---: | --- | --- | --- |
| LTE B1 FDD | 20 | 1×1 | 2140 / 1950 | [enb.band1.tm1.100PRB.yunsdr.conf][enb.band1.tm1.100PRB] |
| LTE B7 FDD | 20 | 1×1 | 2680 / 2560 | [enb.band7.tm1.100PRB.yunsdr.conf][enb.band7.tm1.100PRB] |
| LTE B38 TDD | 20 | 1×1 | 2600 | [enb.band38.tm1.100PRB.yunsdr.conf][enb.band38.tm1.100PRB] |
| LTE B40 TDD | 20 | 1×1 | 2350 | [enb.band40.tm1.100PRB.yunsdr.conf][enb.band40.tm1.100PRB] |
| NR SA n1 FDD | 40 | 1×1 | 2140 / 1950 | [gnb.sa.band1.u0.216PRB.ta25600.yunsdr.conf][gnb.sa.band1.u0.216PRB.ta25600] |
| NR SA n78 TDD | 40 | 1×1 | 3649.38 | [gnb.sa.band78.fr1.106PRB.yunsdr.conf][gnb.sa.band78.fr1.106PRB] |
| NR SA n78 TDD | 40 | 2×2 | 3649.38 | [gnb.sa.band78.fr1.106PRB.2x2.yunsdr.conf][gnb.sa.band78.fr1.106PRB.2x2] |
| NR SA n78 TDD | 100 | 1×1 | 3649.38 | [gnb.sa.band78.fr1.273PRB.yunsdr.conf][gnb.sa.band78.fr1.273PRB] |
| NR SA n78 TDD | 100 | 2×2 | 3649.38 | [gnb.sa.band78.fr1.273PRB.2x2.yunsdr.conf][gnb.sa.band78.fr1.273PRB.2x2] |
| NR SA n78 TDD | 100 | 4 TX / 2 RX | 3649.38 | [gnb.sa.band78.fr1.273PRB.4x4.yunsdr.conf][gnb.sa.band78.fr1.273PRB.4x4] |

The LTE profiles use TM1 with `att_tx = 0` and `max_rxgain = 60`. B1 uses `att_rx = 55`.
B7, B38 and B40 use `att_rx = 40`. With this board the configured RX gain is `max_rxgain - att_rx`.
The n1 profile uses `att_rx = 36`, 216 PRBs, 15 kHz subcarrier spacing and
the `n25600` timing advance offset (`n_TimingAdvanceOffset = 1`).
All n78 SA profiles use 30 kHz subcarrier spacing and an SSB at 3648 MHz (NR-ARFCN 643200).
The 100 MHz 1×1 and 2×2 profiles allow uplink allocations across the full 273 PRBs.

For four downlink layers, use the 100 MHz `4x4` profile with a handset that supports four layers on n78.
Connect all four transmit paths and both configured receive paths on the IQX7400. Each 2.5 ms TDD period has three
full downlink slots, one mixed slot and one full uplink slot. The mixed slot has 10 downlink symbols, two guard
symbols and two uplink symbols.

Choose the profile for your band, bandwidth and RF connections. For a 2×2 profile, connect both RF chains.
Copy the profile you will use before editing it. The examples below prepare one LTE cell and one NR cell.

```bash
profiles="$OPENAIR_DIR/targets/PROJECTS"
cells="$HOME/yunsdr-configs"
mkdir -p "$cells"
cp "$profiles/GENERIC-LTE-EPC/CONF/enb.band1.tm1.100PRB.yunsdr.conf" "$cells/"
cp "$profiles/GENERIC-NR-5GC/CONF/gnb.sa.band78.fr1.106PRB.yunsdr.conf" "$cells/"
```

Start the core network and provision the SIM. Set the PLMN and tracking area in your copy of the cell configuration
to match the core. Use the APN (LTE) or DNN and slice (NR) from the subscriber profile.

- **LTE with Open5GS EPC.** Set `mme_ip_address` to the MME address. Set `ENB_IPV4_ADDRESS_FOR_S1_MME` and
  `ENB_IPV4_ADDRESS_FOR_S1U` to the eNB's local control-plane and user-plane addresses. [Open5GS Quickstart][open5gs]
- **5G SA with OAI CN5G.** Set `amf_ip_address` to the AMF address. Set `GNB_IPV4_ADDRESS_FOR_NG_AMF` and
  `GNB_IPV4_ADDRESS_FOR_NGU` to the gNB's local N2 and N3 addresses. [OAI CN5G setup][cn5g]

## NR SA test setup with a COTS UE

The OAI gNB and OAI CN5G ran on the same Ubuntu 22.04.5 LTS server (Ryzen 9 7950X, 32 GB RAM).
The gNB used one IQX7400 in a PCIe Gen2 ×8 slot. The AMF handled registration over N2. The UPF carried
user traffic over N3 to the iperf host in the core data network. For core setup, see the
[OAI CN5G guide][cn5g] and the [OAI COTS UE scenario][cots-scenario].

Use a commercial off-the-shelf UE (COTS UE) that supports SA on the selected band and bandwidth, with a test SIM
provisioned in the 5GC. The tests used smartphones, including the vivo V2145A. The supplied profiles use
test PLMN `001-01` (two-digit MNC), TAC 1, PCI 0 and slice SST 1. Set the handset APN to the subscriber's
DNN (`internet` in this setup). Enable 5G SA and mobile data, then check that the handset gets a cellular
IP address and can reach the data network.

| SA cell | gNB RF paths | Carrier center (MHz) | Subcarrier spacing | Time allocation |
| --- | --- | --- | --- | --- |
| n1, 40 MHz, 216 PRBs | 1 TX / 1 RX | DL 2140, UL 1950 | 15 kHz | FDD |
| n78, 40 MHz, 106 PRBs | 1 TX / 1 RX or 2 TX / 2 RX | 3649.38 | 30 kHz | 5 ms, 7 DL slots, 1 mixed (6 DL / 4 UL symbols), 2 UL slots |
| n78, 100 MHz, 273 PRBs | 1 TX / 1 RX or 2 TX / 2 RX | 3649.38 | 30 kHz | Same 5 ms pattern |
| n78, 100 MHz, 273 PRBs | 4 TX / 2 RX | 3649.38 | 30 kHz | 2.5 ms, 3 DL slots, 1 mixed (10 DL / 2 UL symbols), 1 UL slot |

Connect antennas for every configured RF path. The four-layer downlink also requires a handset that
supports four downlink layers on n78. Each measurement used one handset over the air, outside a Faraday
cage. Run the downlink sender on the core data network and the uplink sender on the handset. Bind the
handset endpoint to its cellular IP address. The [COTS UE results](#measured-udp-throughput-with-cots-ues)
give the UDP payload rate at the receiver.

## Start the cell and test the data connection

For LTE or NR SA, start one softmodem from the build directory. The following command starts an LTE B1 cell.

```bash
cd "$OPENAIR_DIR/cmake_targets/ran_build/build"
sudo ./lte-softmodem -O "$cells/enb.band1.tm1.100PRB.yunsdr.conf"
```

For either NR SA band, enable the YunSDR TX worker with `--usrp-tx-thread-config 1`.

```bash
cd "$OPENAIR_DIR/cmake_targets/ran_build/build"
sudo ./nr-softmodem -O "$cells/gnb.sa.band78.fr1.106PRB.yunsdr.conf" --usrp-tx-thread-config 1
```

Check that the eNB connects to the MME or the gNB to the AMF. Enable mobile data on the UE with the provisioned SIM and
confirm it receives a cellular IP address. For a UDP throughput check, use iperf 2 on both endpoints.
Set `UE_IP` to the UE's cellular address and `SERVER_IP` to the address of a host on the core data network.

For uplink, start the receiver on the core data network host, then run the sender on the UE.

```bash
# Core data network host
iperf -s -u -B "$SERVER_IP" -p 5001

# UE
iperf -c "$SERVER_IP" -u -B "$UE_IP" -p 5001 -b 10M -l 1200 -t 12
```

For downlink, start a receiver on the UE and send traffic from the core data network host.

```bash
# UE
iperf -s -u -B "$UE_IP" -p 5002

# Core data network host
iperf -c "$UE_IP" -u -B "$SERVER_IP" -p 5002 -b 10M -l 1200 -t 12
```

Increase `-b` in steps and read the throughput and packet loss at the receiver.

Stop the softmodem with **Ctrl+C**. To test another profile, prepare its core and board settings and pass that file to
the same LTE or NR command with `-O`. For other gNB run options, see [Running the OAI gNB][runmodem].

## Measured UDP throughput with COTS UEs

All LTE and NR measurements in this table used a single COTS UE (a smartphone) outside an RF shield box (Faraday cage).
Each test used one UDP stream and an IQX7400 running firmware `0x06260626`. Downlink and uplink
were measured separately. The table gives the highest receiver rate with at most 1% packet loss for each direction.
The peak rates can come from different handsets and radio settings.

| Cell | Bandwidth | RF chains | Downlink (Mbit/s) | Uplink (Mbit/s) |
| --- | ---: | --- | ---: | ---: |
| LTE B1 | 20 MHz | 1×1 | 70.10 | 20.07 |
| LTE B7 | 20 MHz | 1×1 | 70.10 | 19.96 |
| LTE B38 | 20 MHz | 1×1 | 24.72 | 7.93 |
| LTE B40 | 20 MHz | 1×1 | 24.71 | 7.83 |
| NR n1 | 40 MHz | 1×1 | 214.71 | 174.02 |
| NR n78 | 40 MHz | 1×1 | 128.63 | 38.93 |
| NR n78 | 40 MHz | 2×2 | 257.36 | 37.87 |
| NR n78 | 100 MHz | 1×1 | 338.79 | 101.49 |
| NR n78 | 100 MHz | 2×2 | 677.59 | 107.42 |
| NR n78 | 100 MHz | 4 TX / 2 RX | 1409.87 | 79.33 |

## Test NR SA with an OAI nrUE

The gNB and nrUE each use the internal clock on their own IQX7400. The gNB profiles set
`RUs.clock_src = "internal"`. Select the nrUE internal clock with `--clock-source 0`.

On a single server, identify both boards with the LED command. Use `pcies:0` for the gNB and `pcies:1`
for the nrUE. Run the nrUE and its traffic tools in a separate network namespace so UE traffic goes
through `oaitun_ue1`. The tests used this setup with antennas about 20 cm apart. For 2×2, connect both
TX and both RX paths on each card.

With one card in each of two hosts, use `pcies:0` and the internal clock on each host. Run the nrUE and its
traffic tools directly on the UE host.

### Start the gNB and nrUE

Start OAI CN5G and provision a subscriber for the software UE. The example commands use the n78 40 MHz 1×1
profile. Start each terminal in the OAI repository root. In the first terminal, start the gNB with its
minimum RX-to-TX interval set on the command line. The default nrUE needs at least three slots to prepare
an uplink transmission.

```bash
conf="$PWD/targets/PROJECTS/GENERIC-NR-5GC/CONF"
cd cmake_targets/ran_build/build
sudo ./nr-softmodem -O "$conf/gnb.sa.band78.fr1.106PRB.yunsdr.conf" \
  --usrp-tx-thread-config 1 '--gNBs.[0].min_rxtxtime' 3
```

Read `command line parameters for OAI UE` in the gNB log. Copy its carrier frequency (`-C`), bandwidth
(`-r`), numerology, band and `--ssb` into the nrUE command. For FDD, also copy the signed uplink offset
(`--CO`). The timing column gives `gNBs.[0].min_rxtxtime` and `--ue-capability-rx2tx`, both in slots.

| gNB profile | `-r` | `--ssb` | nrUE RX / TX antennas | Capability file | gNB / nrUE timing |
| --- | ---: | ---: | --- | --- | --- |
| [n1 FDD 40 MHz 1×1][gnb.sa.band1.u0.216PRB.ta25600] | 216 | 1166 | 1 / 1 | `uecap_n1.xml` | 3 / 3 |
| [n78 TDD 40 MHz 1×1][gnb.sa.band78.fr1.106PRB] | 106 | 470 | 1 / 1 | `uecap_ports1.xml` | 3 / 3 |
| [n78 TDD 40 MHz 2×2][gnb.sa.band78.fr1.106PRB.2x2] | 106 | 470 | 2 / 2 | `uecap_ports2.xml` | 3 / 3 |
| [n78 TDD 100 MHz 1×1][gnb.sa.band78.fr1.273PRB] | 273 | 1472 | 1 / 1 | `uecap_ports1.xml` | 3 / 3 |
| [n78 TDD 100 MHz 2×2][gnb.sa.band78.fr1.273PRB.2x2] | 273 | 1472 | 2 / 2 | `uecap_ports2.xml` | 6 / 6 |

In the second terminal, make a private copy of the UE configuration and the file it includes.

```bash
conf="$PWD/targets/PROJECTS/GENERIC-NR-5GC/CONF"
ue_dir="$HOME/yunsdr-nrue"
(
  umask 077
  mkdir -p "$ue_dir"
  cp -n "$conf"/{ue.conf,channelmod_rfsimu_LEO_satellite.conf} "$ue_dir/"
)
```

In `$ue_dir/ue.conf`, set `uicc0.imsi`, `key` and `opc` to the provisioned subscriber values. Under
`pdu_sessions`, set `dnn` and `nssai_sst` to match the subscription. The test used DNN `internet` and
SST 1. Create the namespace once, then start the nrUE in it.

```bash
sudo ip netns add oai-nrue
sudo ip -n oai-nrue link set lo up
cd cmake_targets/ran_build/build
sudo ip netns exec oai-nrue ./nr-uesoftmodem -O "$ue_dir/ue.conf" \
  -C 3649380000 -r 106 --numerology 1 --band 78 --ssb 470 \
  --usrp-args "dev=pcies:1,auxdac1=1660" --clock-source 0 --ue-fo-compensation \
  --ue-rxgain 40 --ue-txgain 15 --ue-nb-ant-rx 1 --ue-nb-ant-tx 1 \
  --uecap_file "$conf/uecap_ports1.xml" --ue-capability-rx2tx 3
```

For the 100 MHz n78 profiles with multiple antennas, use the timing shown above. On the reference Ryzen 9 7950X, the gNB ran with
`taskset -c 0-7,16-23` and the nrUE with `taskset -c 8-15,24-31`. Place `taskset` immediately before
each executable. For a different CPU, use `lscpu -e=CPU,CORE` to choose two disjoint sets of physical
cores and keep sibling threads together.

### Run n1 FDD at 40 MHz

Start the gNB with `gnb.sa.band1.u0.216PRB.ta25600.yunsdr.conf` and the same three-slot timing as the
n78 40 MHz example. This profile uses 216 PRBs at 15 kHz spacing, with downlink at 2140 MHz and uplink
at 1950 MHz. The supplied single-port capability file advertises n78. In the UE terminal, create a
test-local copy with the three changes below. They select n1 in the supported band list, band combination
and applied frequency-band filter.

```diff
--- uecap_ports1.xml
+++ uecap_n1.xml
@@ -92,3 +92,3 @@
             <BandNR>
-                <bandNR>78</bandNR>
+                <bandNR>1</bandNR>
                 <mimo-ParametersPerBand>
@@ -225,3 +225,3 @@
                         <nr>
-                            <bandNR>78</bandNR>
+                            <bandNR>1</bandNR>
                             <ca-BandwidthClassDL-NR><a/></ca-BandwidthClassDL-NR>
@@ -236,3 +236,3 @@
                 <bandInformationNR>
-                    <bandNR>78</bandNR>
+                    <bandNR>1</bandNR>
                 </bandInformationNR>
```

Run the following commands from the same build directory as the n78 example. The first command creates
the capability file in the UE test directory.

```bash
sed 's|<bandNR>78</bandNR>|<bandNR>1</bandNR>|g' "$conf/uecap_ports1.xml" > "$ue_dir/uecap_n1.xml"
sudo ip netns exec oai-nrue ./nr-uesoftmodem -O "$ue_dir/ue.conf" \
  -C 2140000000 --CO -190000000 -r 216 --numerology 0 --band 1 --ssb 1166 \
  --usrp-args "dev=pcies:1,auxdac1=1660" --clock-source 0 --ue-fo-compensation --cont-fo-comp 1 \
  --ue-rxgain 40 --ue-txgain 15 --ue-nb-ant-rx 1 --ue-nb-ant-tx 1 \
  --uecap_file "$ue_dir/uecap_n1.xml" --ue-capability-rx2tx 3
```

### Verify the data path and measure throughput

Wait for `Registration Accept` and `PDU Session Establishment Accept` in the nrUE log. In a third
terminal, set `SERVER_IP` to the IPv4 address of the iperf endpoint on the core data network. For the
OAI CN5G Compose deployment with a single-network `oai-ext-dn` container, use the following commands.

```bash
SERVER_IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' oai-ext-dn)
sudo ip -n oai-nrue -4 addr show dev oaitun_ue1
sudo ip -n oai-nrue route replace "$SERVER_IP/32" dev oaitun_ue1
sudo ip -n oai-nrue route get "$SERVER_IP"
sudo ip netns exec oai-nrue ping -I oaitun_ue1 -c 3 "$SERVER_IP"
```

The route should show `dev oaitun_ue1` and the UE's assigned source address. Use that address for `UE_IP`
in the [UDP test commands](#start-the-cell-and-test-the-data-connection). Run each UE-side iperf command
with `sudo ip netns exec oai-nrue` and each data-network command with `docker exec oai-ext-dn`. Use
`-w 4M -l 1200` on the receiver and `-t 60 -l 1200` on the sender. Increase `-b` for the selected profile. After stopping the two
softmodems and the traffic tools, remove the test namespace with `sudo ip netns del oai-nrue`.

### Measured nrUE throughput

Both IQX7400 cards ran on their own internal clocks. Each rate below is the highest UDP payload rate
measured at the receiver. At each reported load, at least two 60-second runs had packet loss of 1% or less.
Downlink and uplink were measured separately.

| NR SA profile | Best downlink (Mbit/s) | Best uplink (Mbit/s) |
| --- | ---: | ---: |
| n1 FDD 40 MHz 1×1 | 63.00 | 15.00 |
| n78 TDD 40 MHz 1×1 | 90.00 | 20.27 |
| n78 TDD 40 MHz 2×2 | 185.00 | 36.00 |
| n78 TDD 100 MHz 1×1 | 229.98 | 35.99 |
| n78 TDD 100 MHz 2×2 | 385.80 | 77.97 |

## Test NSA with an LTE B7 anchor and an NR n78 secondary cell

This EN-DC setup uses two IQX7400 cards in the same server, one for the LTE eNB and one for the NR gNB.
With both cards installed, check that each PCIe link negotiates Gen2 ×8. Use an LTE EPC and a COTS UE that
supports the B7+n78 EN-DC combination. The profiles use one TX and one RX chain per card.

| Role | OAI profile | YunSDR device | Clock source |
| --- | --- | --- | --- |
| Master, LTE B7 FDD (20 MHz) | [B7 NSA eNB][nsa-b7] | `pcies:0` | `internal` |
| Slave, NR n78 TDD (100 MHz) | [n78 NSA gNB][nsa-n78] | `pcies:1` | `external` |

### Identify the cards and connect the clock

From the `YunSDR-Driver/SDK/x86_64` directory, run the LED commands one at a time. Watch the LED beside
the TX1 RF connector. It turns solid green for five seconds on the selected card.

```bash
sudo ../tools/yunsdr_ss_util -l
sudo ../tools/yunsdr_ss_util -s 0 -c led
sudo ../tools/yunsdr_ss_util -s 1 -c led
```

Mark device 0 as the master and device 1 as the slave. Shut down the server. Using **one SATA data cable**,
connect **any one of the three SATA ports marked OUT on the master** to **the SATA port marked IN on the slave**.
Power the server back on and confirm the device numbers with the LED commands. If they differ, update
`dev=` in each profile's `RUs.sdr_addrs` so the eNB uses the card wired to OUT and the gNB uses the card
wired to IN. Keep their clock sources as shown above.

### Start the B7 anchor and add n78

Start the EPC and provision the SIM and APN as for LTE. The supplied profiles use loopback addresses for a
single-host deployment. If the EPC runs on another host, set the eNB's `mme_ip_address`, S1-MME and S1-U
addresses, and the gNB's `GNB_IPV4_ADDRESS_FOR_S1U` to suit your network. The eNB and gNB use X2 between
them. Keep the eNB's `nr_scg_ssb_freq` aligned with the gNB's `absoluteFrequencySSB` (NR-ARFCN 642016).
The n78 carrier is centered at 3649.14 MHz. Its initial downlink BWP covers 48 PRBs, and the dedicated
downlink and uplink BWPs each cover 273 PRBs.

Open two terminals in the OAI repository root. Start the LTE anchor in the first and wait for its S1
connection to the MME.

```bash
conf="$PWD/targets/PROJECTS/GENERIC-LTE-EPC/CONF"
cd cmake_targets/ran_build/build
sudo ./lte-softmodem -O "$conf/enb.band7.tm1.100PRB.nsa.yunsdr.conf"
```

Start the NR secondary cell in the second terminal. Enable mobile data on the handset and select a network
mode that allows LTE and 5G NSA.

```bash
conf="$PWD/targets/PROJECTS/GENERIC-LTE-EPC/CONF"
cd cmake_targets/ran_build/build
sudo ./nr-softmodem -O "$conf/gnb.band78.tm1.273PRB.nsa.yunsdr.conf" --nsa --usrp-tx-thread-config 1
```

Check for EN-DC X2 setup on the eNB. During a data transfer, the gNB should show an in-sync UE and traffic
on its data bearer. Run the UDP test between the handset's cellular address and the EPC data network.

### Measured NSA throughput

The NSA test used one COTS UE (a smartphone) outside an RF shield box (Faraday cage), with one UDP stream and
1,200-byte payloads. Downlink and uplink ran separately for 60 seconds each. The table gives the aggregate
receiver throughput across both cells. In this configuration the n78 bearer carried the test traffic and B7
provided the LTE anchor.

| LTE anchor | NR secondary cell | Total downlink (Mbit/s) | Total uplink (Mbit/s) | DL loss | UL loss |
| --- | --- | ---: | ---: | ---: | ---: |
| B7, 20 MHz | n78, 100 MHz | 335.00 | 63.49 | 0.00% | 0.53% |

[build]: https://github.com/v3tech/openairinterface5g/blob/develop-nr-yunsdr/doc/BUILD.md
[runmodem]: https://github.com/duranta-project/openairinterface5g/blob/develop/doc/RUNMODEM.md
[xdma]: https://github.com/v3tech/YunSDR-Driver/blob/main/XDMA-Driver/README.md#systems-with-secure-boot-enabled
[util]: https://github.com/v3tech/YunSDR-Driver/blob/main/SDK/tools/README.md
[open5gs]: https://open5gs.org/open5gs/docs/guide/01-quickstart/
[cots-scenario]: https://github.com/duranta-project/openairinterface5g/blob/develop/doc/NR_SA_Tutorial_COTS_UE.md#1-scenario
[cn5g]: https://github.com/duranta-project/openairinterface5g/blob/develop/doc/NR_SA_Tutorial_OAI_CN5G.md
[enb.band1.tm1.100PRB]: ../../targets/PROJECTS/GENERIC-LTE-EPC/CONF/enb.band1.tm1.100PRB.yunsdr.conf
[enb.band7.tm1.100PRB]: ../../targets/PROJECTS/GENERIC-LTE-EPC/CONF/enb.band7.tm1.100PRB.yunsdr.conf
[enb.band38.tm1.100PRB]: ../../targets/PROJECTS/GENERIC-LTE-EPC/CONF/enb.band38.tm1.100PRB.yunsdr.conf
[enb.band40.tm1.100PRB]: ../../targets/PROJECTS/GENERIC-LTE-EPC/CONF/enb.band40.tm1.100PRB.yunsdr.conf
[gnb.sa.band1.u0.216PRB.ta25600]: ../../targets/PROJECTS/GENERIC-NR-5GC/CONF/gnb.sa.band1.u0.216PRB.ta25600.yunsdr.conf
[gnb.sa.band78.fr1.106PRB]: ../../targets/PROJECTS/GENERIC-NR-5GC/CONF/gnb.sa.band78.fr1.106PRB.yunsdr.conf
[gnb.sa.band78.fr1.106PRB.2x2]: ../../targets/PROJECTS/GENERIC-NR-5GC/CONF/gnb.sa.band78.fr1.106PRB.2x2.yunsdr.conf
[gnb.sa.band78.fr1.273PRB]: ../../targets/PROJECTS/GENERIC-NR-5GC/CONF/gnb.sa.band78.fr1.273PRB.yunsdr.conf
[gnb.sa.band78.fr1.273PRB.2x2]: ../../targets/PROJECTS/GENERIC-NR-5GC/CONF/gnb.sa.band78.fr1.273PRB.2x2.yunsdr.conf
[gnb.sa.band78.fr1.273PRB.4x4]: ../../targets/PROJECTS/GENERIC-NR-5GC/CONF/gnb.sa.band78.fr1.273PRB.4x4.yunsdr.conf
[nsa-b7]: ../../targets/PROJECTS/GENERIC-LTE-EPC/CONF/enb.band7.tm1.100PRB.nsa.yunsdr.conf
[nsa-n78]: ../../targets/PROJECTS/GENERIC-LTE-EPC/CONF/gnb.band78.tm1.273PRB.nsa.yunsdr.conf
