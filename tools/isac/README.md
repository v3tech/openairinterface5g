# YunSDR + OAI 通感融合演示

[English](#english)

手机接入 OAI 基站后，在天线前方来回走动，就能在下行热图上看到目标的距离和径向速度。
基站用下行通信波形做发射参考，另一块 YunSDR 同时接收两路回波。选择“回波 + SRS 融合”时，
程序还会用手机发出的上行探测参考信号（SRS）核对同一时段的运动。

想先熟悉界面，可以从数字回环开始。手边已有两块板卡和测试手机，可以直接看[双板实测](#双板实测)。

## 数字回环

在 Linux 桌面环境下安装 OAI 编译依赖、SIMDe 头文件、Python 3、NumPy、SciPy、PyQt5 和 Matplotlib。
在 x86 平台上，GCC 需支持 `-march=x86-64-v3`。以下命令都在仓库根目录执行。

```bash
cmake -S . -B build -GNinja -DOAI_YUNSDR=OFF -DENABLE_PHYSIM_TESTS=ON
ninja -C build nr_dlsim
bash tools/isac/build-iq.sh
bash tools/isac/make-fixture.sh
bash tools/isac/run-isac.sh --offline
```

这组命令用 OAI 生成下行波形，再用软件加入两个目标的回波，无需板卡、手机或核心网。
默认场景中，一个目标从 50 m 开始，以 15 m/s 远离天线，另一个从 250 m 开始，以 10 m/s 靠近天线。

在“数字回环场景”里取消勾选其中一个目标，观察哪一个峰消失。重新勾选它，调低其中一个目标的相对 RCS，
对比两个目标同时启用时的峰值差异。热图上的十字标出设定位置，亮峰来自回波处理结果。

## 双板实测

### 接线与编译

使用带 systemd 的 Linux 桌面，安装 PCIe 驱动和 [YunSDR SDK](../../radio/YUNSDR/README.md)。
在本机 Docker 中启动 OAI 核心网，确认测试手机的 SIM 卡已开户。

| 板卡 | 用途 | 参考时钟和 PPS |
| --- | --- | --- |
| `pcies:0` | 基站收发，提供下行参考 | 选用内部源，输出给第二块板卡 |
| `pcies:1` | 双通道接收回波 | 选用外部源，接第一块板卡的时钟和 PPS 输出 |

```bash
cmake -S . -B build -GNinja -DOAI_YUNSDR=ON -DENABLE_PHYSIM_TESTS=ON
ninja -C build nr-softmodem oai_yunsdrdevif isac-rxcheck nr_dlsim
bash tools/isac/build-iq.sh
```

如果 CMake 找不到 SDK 动态库，在配置命令末尾加上 `-Dyunsdr_ss=/path/to/libyunsdr_ss.so`，填入实际路径。

### 配置基站和手机位置

先设置 `ISAC_CONFIG`，首次运行时再复制一份 n78 双发配置。示例使用 273 PRB、30 kHz 子载波间隔和 122.88 MS/s 采样率。

```bash
export ISAC_CONFIG="$HOME/.config/isac/gnb.conf"
mkdir -p "$(dirname "$ISAC_CONFIG")"
cp -i targets/PROJECTS/GENERIC-NR-5GC/CONF/gnb.sa.band78.fr1.273PRB.2x2.yunsdr.isac.conf "$ISAC_CONFIG"
```

打开 `$ISAC_CONFIG`，把 `amf_ip_address`、`GNB_IPV4_ADDRESS_FOR_NG_AMF` 和
`GNB_IPV4_ADDRESS_FOR_NGU` 改为实际地址。核对 PLMN、切片、中心频率和发射衰减。
只有一部手机接入时，`force_dl_schedule = 1` 让基站在业务空闲时继续调度宽带下行。
界面上的“调度速率”包含填充数据，查看实际业务量请看“SDU”。

测试时固定手机位置。下面以手机距天线 4 m、位于中线右侧 15° 为例。站在天线后方面向测试区，右侧为正，左侧为负。

```bash
export UE_DISTANCE=4 UE_ANGLE=15
export ISAC_DL_TX=2 ISAC_TARGETS=2 ISAC_MODE=fusion
export REF_DELAY=279
```

移动手机后，重新设置距离和角度，运行 `bash tools/isac/run-isac.sh --refresh` 让界面读入新位置。
`REF_DELAY` 是直达峰的参考时延，单位为采样点，示例中的 279 需按实测值填写。
使用单发时，将配置中的 `pdsch_AntennaPorts_XP`、`nb_tx` 和环境变量 `ISAC_DL_TX` 都设为 1。

### 启动和检查

在同一个终端中以普通用户运行。先检查驱动、核心网和配置，这一步不会启动发射。

```bash
bash tools/isac/run-isac.sh --check
```

确认接线、发射衰减和现场允许使用的频率后，启动基站和界面。**这一步会发射射频信号。**

```bash
bash tools/isac/run-isac.sh
```

等界面显示手机“已同步”后，检查收发时隙和 SRS。

```bash
bash tools/isac/run-isac.sh --verify
```

分别查看 `rx` 和 `rx2` 的结果。`lag` 是直达峰位置，与 `REF_DELAY` 的偏差应在 2 个采样点以内。
`median` 是同槽相关中位数，
`adjacent` 是邻槽对照值。同槽相关至少应为 0.55，且比邻槽高出至少 0.25。
SRS 一行显示有效观测数和两路相干度。若时戳检查失败，先核对两块板卡的参考时钟和 PPS 接线。

### 看图和回放

在窗口顶部切换感知模式，也可以在启动前设置 `ISAC_MODE`。

| 模式 | 观察方法 |
| --- | --- |
| 仅回波 `echo` | 横轴是相对直达路径的距离，纵轴是径向速度。远离天线为正，靠近为负。 |
| 仅 SRS `srs` | 横轴是反射路径比手机直达路径多走的路程，纵轴是多普勒频率。手机位置会影响读数。 |
| 回波 + SRS 融合 `fusion` | 左右两图显示同一观测窗。看左图读距离和速度，看上方“联合”标记判断 SRS 是否也观测到这条轨迹。 |

每个观测窗长 400 ms，由 8 个连续的 50 ms 数据块组成。室内步行时，勾选“静态抑制”和“低速 ±5 m/s”。
选择“双目标”后，＋ A 和 × B 分别标出两条已确认的轨迹。勾选“显示候选峰”可以查看跟踪前的检测结果。

点击“暂停显示”，再选“保存当前 TX/RX IQ…”或“保存 SRS 信道…”。将下面的文件名换成保存的快照即可回放。

```bash
bash tools/isac/run-isac.sh --replay capture.npz
```

### 停止演示

关闭窗口后，基站仍会运行。结束测试时执行以下命令，核心网容器可以继续运行。

```bash
systemctl --user stop isac-gui isac-phone
sudo systemctl stop oai-isac-srs
```

## English

The OAI gNB provides a copy of its downlink waveform while a second YunSDR receives echoes on two channels.
Walk toward and away from the antennas to see how range and radial velocity change. In fusion mode, the viewer
also checks each track against the handset’s uplink sounding reference signal (SRS).

### Try the digital loopback

Run the commands in [数字回环](#数字回环) from the repository root on a Linux desktop.
Install the OAI build dependencies, SIMDe headers, Python 3, NumPy, SciPy, PyQt5 and Matplotlib.
On x86, use GCC with support for `-march=x86-64-v3`.

The demo generates a downlink waveform and adds two synthetic echoes. It needs no radio hardware or core network.
One target starts at 50 m and moves away at 15 m/s. The other starts at 250 m and approaches at 10 m/s.
Disable either target to see which peak disappears. The crosses mark the configured positions.
The bright peaks show the estimates from the waveform.

### Run with two radios

1. Use a Linux desktop with systemd. Install the PCIe driver and [YunSDR SDK](../../radio/YUNSDR/README.md).
   Start the local OAI core in Docker and use a provisioned SIM.
2. Set the gNB radio `pcies:0` to internal clock and PPS. Connect both outputs to the dual receiver
   `pcies:1` and select external clock and PPS there. Follow the [build commands](#接线与编译).
   If necessary, append `-Dyunsdr_ss=/path/to/libyunsdr_ss.so` to the CMake command.
3. [Copy the sample configuration](#配置基站和手机位置) and set the AMF, gNB N2 and N3 addresses.
   Check the PLMN, slice, carrier frequency and TX attenuation. The n78 example uses 273 PRBs,
   30 kHz subcarrier spacing and 122.88 MS/s. For one TX channel, set `pdsch_AntennaPorts_XP`,
   `nb_tx` and `ISAC_DL_TX` to 1.
4. Keep the handset stationary. Set `UE_DISTANCE` in metres and `UE_ANGLE` in degrees.
   Looking from behind the antennas into the test area, use positive angles to the right.
   Set `REF_DELAY` to the measured direct-path lag in samples. After moving the handset, update its
   coordinates and run `bash tools/isac/run-isac.sh --refresh`.
5. Run the [startup commands](#启动和检查) in the same terminal as a regular user.
   `--check` checks the setup without starting the transmitter. **Running the script without arguments starts RF transmission.**
   Confirm that the frequency is authorized and check the antenna connections and attenuation first.
6. Once the handset is in sync, run `--verify`. For each receiver, check that `lag` is within two samples of `REF_DELAY`.
   The same-slot correlation
   `median` should be at least 0.55 and exceed `adjacent` by at least 0.25.
   The SRS line reports the number of valid observations and the coherence on each channel.

With one connected handset, `force_dl_schedule = 1` keeps wideband downlink grants active during idle periods.
The scheduled rate includes padding. Use the SDU rate to read payload throughput.

### Read the plots and save a capture

Use the tabs or set `ISAC_MODE` before launch. In `echo` mode, positive velocity means motion away from
the antennas. In `srs` mode, the axes show excess path length relative to the direct handset path and
Doppler frequency. In `fusion` mode, both plots cover the same 400 ms window of eight 50 ms blocks.
Read range and velocity on the left. The joint label indicates support from SRS.

For walking tests, enable static suppression and the ±5 m/s view. With `ISAC_TARGETS=2`, the viewer marks
confirmed tracks with ＋ A and × B. Pause the display and save an IQ or SRS snapshot.
Run `bash tools/isac/run-isac.sh --replay capture.npz` with the saved file.

Closing the window leaves the gNB running. Use the [stop commands](#停止演示) to stop the viewer,
the phone monitor and the gNB while leaving the core network running.
