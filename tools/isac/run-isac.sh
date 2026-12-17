#!/usr/bin/env bash
set -euo pipefail
umask 077
export OPENBLAS_NUM_THREADS=1
root=$(cd "${ISAC_ROOT:-$(dirname "$0")/../..}" && pwd -P)
tools=$root/tools/isac
work=$(realpath -m "${ISAC_WORK:-$root/build/isac-srs}")
gnb=oai-isac-srs
tx=${ISAC_DL_TX:-2}
delay=${REF_DELAY:-279}
action=${1:-run}
fail() { echo "$*" >&2; exit 1; }
running() { systemctl is-active --quiet "$gnb"; }
case "$action" in
    --offline) exec python3 "$tools/gui.py" --fixture "$root/build/isac-fixture/txdata.dat" ;;
    --replay) exec python3 "$tools/gui.py" --snapshot "${2:?指定快照}" ;;
    --help|-h) echo "run-isac.sh [--offline | --replay FILE | --check | --verify | --refresh]  无参数将启动射频"; exit ;;
    run|--verify|--refresh|--check) ;;
    *) fail "未知参数 $action" ;;
esac
[[ $# -le 1 && $EUID != 0 ]] || fail '请用普通用户运行并检查参数'
options=(--mode "${ISAC_MODE:-fusion}" --targets "${ISAC_TARGETS:-2}" --reference-delay "$delay"
         --ue-distance "${UE_DISTANCE:-4}" --ue-angle "${UE_ANGLE:-15}" --check-slots)
python3 "$tools/gui.py" --rings /dev/shm --validate "${options[@]}"
if [[ $action != --verify ]]; then
    [[ -c /dev/xdma0_control && -c /dev/xdma1_control ]] || fail "检查双板驱动"
    [[ -x $root/build/nr-softmodem && -r $root/build/liboai_yunsdrdevif.so ]] || fail '请先编译基站及驱动'
    for c in mysql oai-nrf oai-udr oai-udm oai-ausf oai-amf oai-smf oai-upf; do
        state=$(docker inspect -f '{{if .State.Running}}{{if .State.Health}}{{.State.Health.Status}}{{else}}running{{end}}{{end}}' "$c")
        [[ $state == running || $state == healthy ]] || fail "检查核心网 $c"
    done
    systemctl --user show-environment | grep -E '^(DISPLAY|WAYLAND_DISPLAY)=.+' >/dev/null || fail '请登录图形桌面'
fi

exec 9>"${XDG_RUNTIME_DIR:?请登录桌面}/yun-isac.lock"
flock -n 9 || fail '已有启动任务'
if ! running; then
    [[ $action == run || $action == --check ]] || fail '基站未运行'
    cfg=$(realpath -e "${ISAC_CONFIG:?请指定本地配置}")
    [[ $tx =~ ^[12]$ && -f $cfg && -r $cfg ]] || fail '检查发射通道及配置文件'
    if grep -Fq '192.0.2.' "$cfg"; then fail '请替换示例地址'; fi
    for field in nb_tx pdsch_AntennaPorts_XP; do
        grep -Eq "^[[:space:]]*$field[[:space:]]*=[[:space:]]*$tx[[:space:]]*;" "$cfg" || fail "检查 $field"
    done
    if [[ $action == --check ]]; then echo '启动条件已检查，未发射'; exit 0; fi
    if pgrep -x nr-softmodem >/dev/null; then fail '已有其他基站进程'; fi
    [[ $(df -Pm /dev/shm | awk 'NR==2{print $4}') -ge 400 ]] || fail '共享内存不足'
    echo '即将启动 n78 小区。请确认场地、频率和接线允许发射。'
    sudo -v
    mkdir -p "$work"
    run=$(mktemp -d "$work/p10.XXXXXX")
    ring=$(mktemp -d /dev/shm/isac-srs.XXXXXX)
    echo "$ring" > "$run/ring"
    ln -s "$root/build/liboai_yunsdrdevif.so" "$run/liboai_device.so"
    sudo -n systemd-run --unit="$gnb" --collect --working-directory="$run" --property=LimitMEMLOCK=infinity \
        --property=KillSignal=SIGINT --property=TimeoutStopSec=15s --setenv=LD_LIBRARY_PATH="$run:$root/build" \
        --setenv=OAI_ISAC_RX_CHANNELS=2 --setenv=OAI_ISAC_DIR="$ring" --setenv=OAI_ISAC_SRS=10 \
        --setenv=OAI_ISAC_TX_CHANNELS="$tx" "$root/build/nr-softmodem" -O "$cfg"
fi

run=$(systemctl show "$gnb" -p WorkingDirectory --value)
[[ $run == "$work"/p10.* ]] || fail '检查 ISAC_WORK'
ring=$(cat "$run/ring")
[[ $ring == /dev/shm/isac-srs.* && -d $ring ]] || fail '采集目录错误'
envs=$(systemctl show "$gnb" -p Environment --value)
for item in OAI_ISAC_DIR="$ring" OAI_ISAC_SRS=10 OAI_ISAC_RX_CHANNELS=2; do
    [[ " $envs " == *" $item "* ]] || fail "基站配置不匹配 $item"
done
files=(tx rx rx2 ul srs)
if [[ " $envs " == *" OAI_ISAC_TX_CHANNELS=2 "* ]]; then files+=(tx2); fi
for name in "${files[@]}"; do
    until [[ -s $ring/$name.iq ]]; do
        running && (( SECONDS < 60 )) || fail "未收到 $name"
        sleep 1
    done
done
echo "采集目录 $ring"
case "$action" in
    --check) exit 0 ;;
    --verify) exec python3 "$tools/verify-radio.py" "$ring" "$delay" ;;
esac
for svc in isac-phone isac-gui; do
    if systemctl --user is-active --quiet "$svc"; then
        cmd=$(systemctl --user show "$svc" -p ExecStart --value)
        if [[ $action != --refresh && $cmd == *"$ring"* ]]; then continue; fi
        systemctl --user stop "$svc"
    fi
    start=(systemd-run --user --unit="$svc" --collect)
    if [[ $svc == isac-phone ]]; then
        "${start[@]}" --property=Restart=on-failure /usr/bin/python3 "$tools/telemetry.py" "$run" "$ring/ue.json"
    else
        "${start[@]}" --setenv=ISAC_SIMD_MAX="${ISAC_SIMD_MAX:-v3}" --setenv=ISAC_SIMDE="${ISAC_SIMDE:-1}" \
            --setenv=OPENBLAS_NUM_THREADS=1 /usr/bin/python3 "$tools/gui.py" --rings "$ring" "${options[@]}"
    fi
done
sleep 2
running && systemctl --user is-active --quiet isac-gui
