/*
 * SPDX-License-Identifier: LicenseRef-CSSL-1.0
 *
 * yunsdr_lib.c
 *
 * Author: Eric Gao <gaocc@v3best.com>
 */

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdbool.h>
#include <unistd.h>
#include <string.h>
#include <inttypes.h>
#include <math.h>
#include "isac_split.h"
#include "common_lib.h"
#include "common/utils/LOG/log.h"

#include "openair1/PHY/sse_intrin.h"
#if defined(__AVX512BW__)
#include <simde/x86/avx512.h>
#endif

typedef enum {
  Y230 = 230,
  Y240 = 240,
  Y380 = 380,
  Y390 = 390,
  Y550 = 550,
  Y590 = 590,
  Y750 = 750,
  Y790 = 790,
  IQX6000 = 6000,
  IQX7000 = 7000,
  IQX7100 = 7100,
  IQX7200 = 7200,
  IQX7400 = 7400,
  IQX7402 = 7402, // split
  IQX7600 = 7600,
  IQX8400 = 8400,
  IQX8402 = 8402, // split
  IQX8800 = 8800,
  UNKNOWN = -1,
} YUNSDRBoardType;

typedef struct {
  uint64_t sample_rate;
  uint64_t bandwidth;
  int32_t tx_adv;
} yunsdr_cfg_item_t;

#define YUNSDR_CFG_END \
  {                    \
    0, 0, -1           \
  }

typedef struct {
  YUNSDRBoardType model;
  const yunsdr_cfg_item_t *const items;
  const char *const name;
} yunsdr_cfg_table_t;

typedef struct {
  uint64_t bandwidth;
  int32_t tx_adv;
  bool success;
} yunsdr_cfg_result_t;

// Y230
static const yunsdr_cfg_item_t cfg_y230[] = {{30720000, 20000000, 80},
                                             {23040000, 20000000, 80},
                                             {15360000, 10000000, 52},
                                             {7680000, 5000000, 34},
                                             {5760000, 3000000, 22},
                                             {3840000, 3000000, 18},
                                             {1920000, 1400000, 9},
                                             YUNSDR_CFG_END};

// Y240
static const yunsdr_cfg_item_t cfg_y240[] = {{61440000, 50000000, 80},
                                             {46080000, 40000000, 80},
                                             {30720000, 20000000, 80},
                                             {23040000, 20000000, 80},
                                             {15360000, 10000000, 52},
                                             {7680000, 5000000, 34},
                                             {5760000, 3000000, 22},
                                             {3840000, 3000000, 18},
                                             {1920000, 1400000, 9},
                                             YUNSDR_CFG_END};

// IQX8200 & IQX8400 & IQX8800 & IQX8402
static const yunsdr_cfg_item_t cfg_iqx8x00[] = {{491520000, 400000000, 151},
                                                {245760000, 200000000, 126},
                                                {122880000, 100000000, 111},
                                                {61440000, 40000000, 172},
                                                {30720000, 20000000, 169},
                                                {15360000, 10000000, 110},
                                                {7680000, 5000000, 110},
                                                {3840000, 3000000, 110},
                                                {1920000, 1400000, 110},
                                                YUNSDR_CFG_END};

// IQX7100/IQX7400/IQX7402
static const yunsdr_cfg_item_t cfg_iqx7x00[] = {{122880000, 100000000, 276},
                                                {61440000, 40000000, 218},
                                                {30720000, 20000000, 187},
                                                {15360000, 10000000, 73},
                                                {7680000, 5000000, 36},
                                                {3840000, 3000000, 17},
                                                {1920000, 1400000, 9},
                                                YUNSDR_CFG_END};

// IQX72000
static const yunsdr_cfg_item_t cfg_iqx7200[] = {{245760000, 200000000, 612},
                                                {122880000, 100000000, 306},
                                                {61440000, 40000000, 152},
                                                {30720000, 20000000, 76},
                                                {15360000, 10000000, 38},
                                                {7680000, 5000000, 19},
                                                {3840000, 3000000, 10},
                                                {1920000, 1400000, 5},
                                                YUNSDR_CFG_END};

// Y590Neo
static const yunsdr_cfg_item_t cfg_y590[] = {{245760000, 200000000, 502},
                                             {122880000, 100000000, 251},
                                             {61440000, 40000000, 125},
                                             {30720000, 20000000, 63},
                                             {15360000, 10000000, 32},
                                             {7680000, 5000000, 16},
                                             {3840000, 3000000, 8},
                                             {1920000, 1400000, 4},
                                             YUNSDR_CFG_END};

// Y790/Y750
static const yunsdr_cfg_item_t cfg_y790[] = {{491520000, 400000000, 149},
                                             {245760000, 200000000, 143},
                                             {122880000, 100000000, 130},
                                             {61440000, 40000000, 105},
                                             {30720000, 20000000, 102},
                                             YUNSDR_CFG_END};

static const yunsdr_cfg_table_t g_board_tables[] = {{IQX8800, cfg_iqx8x00, "IQX8800/IQX8400"},
                                                    {IQX8400, cfg_iqx8x00, "IQX8800/IQX8400"},
                                                    {IQX8402, cfg_iqx8x00, "IQX8800/IQX8400"},
                                                    {IQX7100, cfg_iqx7x00, "IQX7100/IQX7400"},
                                                    {IQX7400, cfg_iqx7x00, "IQX7100/IQX7400"},
                                                    {IQX7402, cfg_iqx7x00, "IQX7100/IQX7400"},
                                                    {IQX7200, cfg_iqx7200, "IQX7200"},
                                                    {Y230, cfg_y230, "Y230"},
                                                    {Y240, cfg_y240, "Y240"},
                                                    {Y380, cfg_iqx7x00, "Y380"},
                                                    {Y390, cfg_y590, "Y390"}, // FDD is not supported.
                                                    {Y590, cfg_y590, "Y590neo"},
                                                    {Y790, cfg_y790, "Y790/Y750"},
                                                    {Y750, cfg_y790, "Y790/Y750"},
                                                    {UNKNOWN, NULL, "UNKNOWN"}};

/*! \brief YunSDR specific data structure */
typedef struct {
  //! opaque YunSDR device struct. An empty ("") or NULL device identifier will result in the first encountered device being opened
  //! (using the first discovered backend)
  YUNSDR_DESCRIPTOR *dev;
  int16_t *rx_buffer;
  int16_t *tx_buffer;
  //! Sample rate
  unsigned int sample_rate;

  int rx_num_channels;
  int tx_num_channels;
  uint64_t tx_lo_freq;
  uint64_t rx_lo_freq;

  // --------------------------------
  // Debug and output control
  // --------------------------------
  //! Number of underflows
  int num_underflows;
  //! Number of overflows
  int num_overflows;
  //! number of RX errors
  int num_rx_errors;
  //! Number of TX errors
  int num_tx_errors;

  //! timestamp of current TX
  uint64_t tx_current_ts;
  //! timestamp of current RX
  uint64_t rx_current_ts;
  //! number of TX samples
  uint64_t tx_nsamps;
  //! number of RX samples
  uint64_t rx_nsamps;
  //! number of TX count
  uint64_t tx_count;
  //! number of RX count
  uint64_t rx_count;
  //! timestamp of RX packet
  openair0_timestamp_t rx_timestamp;
  isac_split_t *isac;
  YUNSDRBoardType BoardType;
} yunsdr_state_t;

static bool running = false;

#define BUFFER_SIZE (122880 * 100 * sizeof(int))
#define NCHAN_PER_DEV 4
static void *cache_buf[NCHAN_PER_DEV];
static void *iq_buf[NCHAN_PER_DEV];
static uint32_t remain = 0;
static uint32_t RX_MTU = 30720;
static uint8_t shift = 2;

static inline int channel_to_mask(int nchan)
{
  assert(nchan > 0 && nchan < 8);

  return (1 << nchan) - 1;
}

static yunsdr_cfg_result_t yunsdr_get_config(YUNSDRBoardType model, uint64_t sample_rate)
{
  yunsdr_cfg_result_t result = {0, -1, false};

  if (model == UNKNOWN || sample_rate == 0) {
    return result;
  }

  const yunsdr_cfg_table_t *cfg = NULL;
  for (size_t i = 0; g_board_tables[i].model != UNKNOWN; i++) {
    if (g_board_tables[i].model == model) {
      cfg = &g_board_tables[i];
      break;
    }
  }
  if (cfg == NULL || cfg->items == NULL)
    return result;

  for (size_t i = 0;; i++) {
    const yunsdr_cfg_item_t *item = &cfg->items[i];
    if (item->sample_rate == 0 && item->bandwidth == 0 && item->tx_adv == -1)
      break;
    if (item->sample_rate == sample_rate) {
      result.bandwidth = item->bandwidth;
      result.tx_adv = item->tx_adv;
      result.success = true;
      LOG_I(HW, "[yunsdr] Device: %s, TX advance: %d\n", cfg->name, item->tx_adv);
      return result;
    }
  }

  return result;
}

static inline void rx_iq_shift(int16_t *dst, int16_t *src, ssize_t len, uint8_t shift)
{
  int16_t *iq = src;
  int16_t *iq_scale = dst;
#if defined(__x86_64__) || defined(__i386__)
#if defined(__AVX512BW__)
  simde__m512i a, *b;

  while (len >= 32) {
    if ((((uintptr_t)iq) & 0x3F) == 0) {
      a = *(simde__m512i *)&iq[0];
      b = (simde__m512i *)&iq_scale[0];
      *b = simde_mm512_srai_epi16(a, shift);
    } else {
      simde__m512i tmp = simde_mm512_loadu_si512((simde__m512i *)&iq[0]);
      tmp = simde_mm512_srai_epi16(tmp, shift);
      simde_mm512_storeu_si512((simde__m512i *)&iq_scale[0], tmp);
    }
    iq += 32;
    iq_scale += 32;
    len -= 32;
  }
#else
  simde__m256i a, *b;

  while (len >= 16) {
    if (((((uintptr_t)iq) & 0x1F) == 0) && ((((uintptr_t)iq_scale) & 0x1F) == 0)) {
      a = *(simde__m256i *)&iq[0];
      b = (simde__m256i *)&iq_scale[0];
      *b = simde_mm256_srai_epi16(a, shift);
    } else {
      simde__m256i tmp = simde_mm256_loadu_si256((simde__m256i *)&iq[0]);
      tmp = simde_mm256_srai_epi16(tmp, shift);
      simde_mm256_storeu_si256((simde__m256i *)&iq_scale[0], tmp);
    }
    iq += 16;
    iq_scale += 16;
    len -= 16;
  }
#endif
#elif defined(__arm__) || defined(__aarch64__)
  int16x8_t a, *b;

  while (len >= 8) {
    a = *(int16x8_t *)&iq[0];
    b = (int16x8_t *)&iq_scale[0];
    *b = vshrq_n_s16(a, shift);
    iq += 8;
    iq_scale += 8;
    len -= 8;
  }
#endif
  /* remaining data */
  while (len != 0) {
    iq_scale[0] = iq[0] >> shift;
    iq++;
    iq_scale++;
    len--;
  }
}

/*! \brief Start yunsdr
 * \param device the hardware to use
 * \returns 0 on success
 */
static int trx_yunsdr_start(openair0_device_t *device)
{
  yunsdr_state_t *yunsdr = (yunsdr_state_t *)device->priv;

  yunsdr->rx_current_ts = 0;
  LOG_I(HW, "[yunsdr] Start yunsdr ...\n");
  running = true;

  return 0;
}

/*! \brief Scale and synchronously send timestamped IQ samples to the radio.
 * \param cc Number of transmit channels in buff.
 * \param flags The low four bits encode the OAI burst flag.
 * \returns Number of samples written per channel.
 */
static int trx_yunsdr_write(openair0_device_t *device, openair0_timestamp_t timestamp, void **buff, int nsamps, int cc, int flags)
{
  yunsdr_state_t *yunsdr = device->priv;
  const openair0_timestamp_t requested = timestamp;
  timestamp -= device->openair0_cfg->command_line_sample_advance + device->openair0_cfg->tx_sample_advance;
  const radio_tx_burst_flag_t burst = flags & 0xf;
  const uint32_t trx_flags = burst == TX_BURST_END || burst == TX_BURST_START_AND_END;

  for (int i = 0; i < cc; i++) {
    int len = nsamps * 2;
    int16_t *iq = buff[i];
#if defined(__x86_64) || defined(__i386__)
#if defined(__AVX512BW__)
    simde__m512i a, *b;

    while (len >= 32) {
      if ((((uintptr_t)iq) & 0x3F) == 0) {
        a = *(simde__m512i *)&iq[0];
        b = (simde__m512i *)&iq[0];
        *b = simde_mm512_slli_epi16(a, 4);
      } else {
        simde__m512i tmp = simde_mm512_loadu_si512((simde__m512i *)&iq[0]);
        tmp = simde_mm512_slli_epi16(tmp, 4);
        simde_mm512_storeu_si512((simde__m512i *)&iq[0], tmp);
      }
      iq += 32;
      len -= 32;
    }
#else
    simde__m256i a, *b;

    while (len >= 16) {
      if ((((uintptr_t)iq) & 0x1F) == 0) {
        a = *(simde__m256i *)&iq[0];
        b = (simde__m256i *)&iq[0];
        *b = simde_mm256_slli_epi16(a, 4);
      } else {
        simde__m256i tmp = simde_mm256_loadu_si256((simde__m256i *)&iq[0]);
        tmp = simde_mm256_slli_epi16(tmp, 4);
        simde_mm256_storeu_si256((simde__m256i *)&iq[0], tmp);
      }
      iq += 16;
      len -= 16;
    }
#endif
#elif defined(__arm__) || defined(__aarch64__)
    int16x8_t a, *b;

    while (len >= 8) {
      a = *(int16x8_t *)&iq[0];
      b = (int16x8_t *)&iq[0];
      *b = vshlq_n_s16(a, 4);
      iq += 8;
      len -= 8;
    }
#endif
    /* remaining data */
    while (len != 0) {
      iq[0] <<= 4;
      iq++;
      len--;
    }
  }

  if (yunsdr->isac && cc != yunsdr->tx_num_channels) {
    LOG_E(HW, "ISAC TX port mismatch: received %d, expected %d\n", cc, yunsdr->tx_num_channels);
    return -1;
  }
  int status = yunsdr_write_samples_multiport(yunsdr->dev, (const void **)buff, nsamps, channel_to_mask(cc), timestamp, trx_flags);
  if (status < 0) {
    yunsdr->num_tx_errors++;
    LOG_E(HW, "[yunsdr] Failed to TX samples\n");
    exit(-1);
  }

  isac_split_tx(yunsdr->isac, timestamp, requested, buff[0], cc == 2 ? buff[1] : NULL, nsamps, burst);
  yunsdr->tx_current_ts = timestamp;
  yunsdr->tx_nsamps += nsamps;
  yunsdr->tx_count++;

  return nsamps;
}

// OAI can call this hook even though synchronous writes need no setup.
static int trx_yunsdr_write_init(openair0_device_t *device)
{
  UNUSED(device);
  return 0;
}

/*! \brief Receive samples from hardware.
 * Read \ref nsamps samples from each channel to buffers. buff[0] is the array for
 * the first channel. *ptimestamp is the time at which the first sample
 * was received.
 * \param device the hardware to use
 * \param[out] ptimestamp the time at which the first sample was received.
 * \param[out] buff An array of pointers to buffers for received samples. The buffers must be large enough to hold the number of
 * samples \ref nsamps. \param nsamps Number of samples. One sample is 2 byte I + 2 byte Q => 4 byte. \param cc  Index of component
 * carrier \returns number of samples read
 */
static int trx_yunsdr_read(openair0_device_t *device, openair0_timestamp_t *ptimestamp, void **buff, int nsamps, int cc)
{
  int status;
  yunsdr_state_t *yunsdr = (yunsdr_state_t *)device->priv;
  uint64_t timestamp = 0UL;

  // Top up a partial cache before consuming it. A discontinuity invalidates both blocks.
  if (remain > 0 && remain < nsamps) {
    int recv = remain + RX_MTU >= nsamps ? RX_MTU : (nsamps / RX_MTU + 1) * RX_MTU;
    void *tail[NCHAN_PER_DEV];
    for (int i = 0; i < cc; i++)
      tail[i] = (char *)cache_buf[i] + remain * sizeof(int32_t);
    status = yunsdr_read_samples_multiport(yunsdr->dev, tail, recv, channel_to_mask(cc), &timestamp);
    if (status < 0) {
      LOG_E(HW, "[yunsdr] Failed to read samples %d\n", nsamps);
      yunsdr->num_rx_errors++;
      exit(-1);
    }
    if (timestamp == yunsdr->rx_current_ts + remain) {
      remain += recv;
    } else {
      LOG_W(HW, "RX timestamp discontinuity: expected %" PRIu64 ", received %" PRIu64 "\n",
            yunsdr->rx_current_ts + remain, timestamp);
      remain = 0;
    }
  }

  if (remain > 0) {
    timestamp = yunsdr->rx_current_ts;
    remain -= nsamps;
    for (int i = 0; i < cc; i++) {
      rx_iq_shift(buff[i], cache_buf[i], nsamps * 2, shift);
      if (remain > 0)
        memmove(cache_buf[i], (char *)cache_buf[i] + nsamps * sizeof(int32_t), remain * sizeof(int32_t));
    }
  } else {
    int recv = ((nsamps + RX_MTU - 1) / RX_MTU) * RX_MTU;
    void **samples = recv == nsamps ? buff : iq_buf;
    timestamp = 0;
    status = yunsdr_read_samples_multiport(yunsdr->dev, samples, recv, channel_to_mask(cc), &timestamp);
    if (status < 0) {
      LOG_E(HW, "[yunsdr] Failed to read samples %d\n", nsamps);
      yunsdr->num_rx_errors++;
      exit(-1);
    }
    remain = recv - nsamps;
    for (int i = 0; i < cc; i++) {
      rx_iq_shift(buff[i], samples[i], nsamps * 2, shift);
      if (remain > 0)
        memcpy(cache_buf[i], (char *)samples[i] + nsamps * sizeof(int32_t), remain * sizeof(int32_t));
    }
  }

  *ptimestamp = timestamp;
  yunsdr->rx_current_ts = timestamp + nsamps;
  yunsdr->rx_nsamps += nsamps;
  yunsdr->rx_count++;

  return nsamps;
}

/*! \brief Terminate operation of the yunsdr transceiver -- free all associated resources
 * \param device the hardware to use
 */
static void trx_yunsdr_end(openair0_device_t *device)
{
  yunsdr_state_t *yunsdr = (yunsdr_state_t *)device->priv;

  if (!running)
    return;
  running = false;
  isac_split_stop(yunsdr->isac);
  yunsdr->isac = NULL;

  LOG_I(HW, ">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>\n");
  for (int i = 0; i < yunsdr->tx_num_channels; i++) {
    uint32_t count = 0;
    if (yunsdr_get_channel_event(yunsdr->dev, TX_CHANNEL_TIMEOUT, i + 1, &count) < 0) {
      LOG_E(HW, "[yunsdr] Failed to read TX%d channel timeout counter\n", i + 1);
    } else {
      LOG_I(HW, "[yunsdr] TX%d Channel timeout: %u\n", i + 1, count);
    }
  }
  for (int i = 0; i < yunsdr->rx_num_channels; i++) {
    uint32_t count = 0;
    if (yunsdr_get_channel_event(yunsdr->dev, RX_CHANNEL_OVERFLOW, i + 1, &count) < 0) {
      LOG_E(HW, "[yunsdr] Failed to read RX%d channel overflow counter\n", i + 1);
    } else {
      LOG_I(HW, "[yunsdr] RX%d Channel overflow: %u\n", i + 1, count);
    }
  }
  LOG_I(HW, "<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<\n");

  uint64_t timestamp = 0xFFAABBC0;
  int status = yunsdr_read_samples_multiport(yunsdr->dev, NULL, 0, 0x1, &timestamp);
  if (status < 0) {
    LOG_E(HW, "[yunsdr] Failed to reset rx stream.\n");
    exit(-1);
  }

  yunsdr_close_device(yunsdr->dev);

  return;
}

/*! \brief print the yunsdr statistics
 * \param device the hardware to use
 * \returns  0 on success
 */
static int trx_yunsdr_get_stats(openair0_device_t *device)
{
  UNUSED(device);
  return 0;
}

/*! \brief Reset the yunsdr statistics
 * \param device the hardware to use
 * \returns  0 on success
 */
static int trx_yunsdr_reset_stats(openair0_device_t *device)
{
  UNUSED(device);
  return 0;
}

/*! \brief Stop yunsdr
 * \param card the hardware to use
 * \returns 0 in success
 */
static int trx_yunsdr_stop(openair0_device_t *device)
{
  UNUSED(device);
  // yunsdr_state_t *yunsdr = (yunsdr_state_t *)device->priv;
  return 0;
}

/*! \brief Set frequencies (TX/RX)
 * \param device the hardware to use
 * \param openair0_cfg RF frontend parameters set by application
 * \param dummy dummy variable not used
 * \returns 0 in success
 */
static int trx_yunsdr_set_freq(openair0_device_t *device, openair0_config_t *openair0_cfg)
{
  int status;
  yunsdr_state_t *yunsdr = (yunsdr_state_t *)device->priv;

  if (yunsdr->tx_lo_freq != openair0_cfg->tx_freq[0]) {
    if ((status = yunsdr_set_tx_lo_freq(yunsdr->dev, 0, (uint64_t)(openair0_cfg->tx_freq[0]))) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set TX frequency\n");
    } else {
      LOG_I(HW, "[yunsdr] set TX frequency to %lu\n", (uint64_t)(openair0_cfg->tx_freq[0]));
      yunsdr->tx_lo_freq = openair0_cfg->tx_freq[0];
    }
  }

  if (yunsdr->rx_lo_freq != openair0_cfg->rx_freq[0]) {
    if ((status = yunsdr_set_rx_lo_freq(yunsdr->dev, 0, (uint64_t)(openair0_cfg->rx_freq[0]))) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set RX frequency\n");
    } else {
      LOG_I(HW, "[yunsdr] set RX frequency to %lu\n", (uint64_t)(openair0_cfg->rx_freq[0]));
      yunsdr->rx_lo_freq = openair0_cfg->rx_freq[0];
    }
  }

  return 0;
}

/*! \brief calibration table for YUNSDR */
static rx_gain_calib_table_t calib_table_y230[] = {
  {3500000000.0, 72.0},
  {2660000000.0, 72.0},
  {2300000000.0, 72.0},
  {1880000000.0, 72.0},
  {816000000.0, 72.0},
  {-1, 0}
};

/*! \brief set RX gain offset from calibration table
 * \param openair0_cfg RF frontend parameters set by application
 * \param chain_index RF chain ID
 */
static void set_rx_gain_offset(openair0_config_t *openair0_cfg, int chain_index)
{
  int i = 0;
  // loop through calibration table to find best adjustment factor for RX frequency
  double min_diff = 6e9, diff;

  while (openair0_cfg->rx_gain_calib_table[i].freq > 0) {
    diff = fabs(openair0_cfg->rx_freq[chain_index] - openair0_cfg->rx_gain_calib_table[i].freq);
    printf("cal %d: freq %f, offset %f, diff %f\n",
           i,
           openair0_cfg->rx_gain_calib_table[i].freq,
           openair0_cfg->rx_gain_calib_table[i].offset,
           diff);
    if (min_diff > diff) {
      min_diff = diff;
      openair0_cfg->rx_gain_offset[chain_index] = openair0_cfg->rx_gain_calib_table[i].offset;
    }
    i++;
  }
}

/*! \brief Set Gains (TX/RX)
 * \param device the hardware to use
 * \param openair0_cfg openair0 Config structure
 * \returns 0 in success
 */
static int trx_yunsdr_set_gains(openair0_device_t *device, openair0_config_t *openair0_cfg)
{
  int ret = 0;
  yunsdr_state_t *yunsdr = (yunsdr_state_t *)device->priv;

  if (openair0_cfg->rx_gain[0] > 65 + openair0_cfg->rx_gain_offset[0]) {
    LOG_E(HW, "[yunsdr] Reduce RX Gain 0 by %f dB\n", openair0_cfg->rx_gain[0] - openair0_cfg->rx_gain_offset[0] - 65);
    return -1;
  }

  if ((ret = yunsdr_set_rx1_rf_gain(yunsdr->dev, 0, (uint32_t)(openair0_cfg->rx_gain[0] - openair0_cfg->rx_gain_offset[0]))) < 0) {
    LOG_I(HW, "[yunsdr] Failed to set RX1 gain\n");
  } else
    LOG_I(HW, "[yunsdr] set RX1 gain to %u\n", (uint32_t)(openair0_cfg->rx_gain[0]));

  if (yunsdr->rx_num_channels > 1) {
    if ((ret = yunsdr_set_rx2_rf_gain(yunsdr->dev, 0, (uint32_t)(openair0_cfg->rx_gain[1] - openair0_cfg->rx_gain_offset[0])))
        < 0) {
      LOG_E(HW, "[yunsdr] Failed to set RX2 gain\n");
    } else
      LOG_I(HW, "[yunsdr] set RX gain to %u\n", (uint32_t)(openair0_cfg->rx_gain[1]));
  }

  if ((ret = yunsdr_set_tx1_attenuation(yunsdr->dev, 0, openair0_cfg->tx_gain[0] * 1000)) < 0) {
    LOG_E(HW, "[yunsdr] Failed to set TX1 gain\n");
  } else
    LOG_I(HW, "[yunsdr] set the TX1 gain to %d\n", 90 - (uint32_t)openair0_cfg->tx_gain[0]);

  if (yunsdr->tx_num_channels > 1) {
    if ((ret = yunsdr_set_tx2_attenuation(yunsdr->dev, 0, openair0_cfg->tx_gain[1] * 1000)) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set TX2 gain\n");
    } else
      LOG_I(HW, "[yunsdr] set the TX2 gain to %d\n", 90 - (uint32_t)openair0_cfg->tx_gain[1]);
  }

  return ret;
}

/*! \brief Initialize Openair yunsdr target. It returns 0 if OK
 * \param device the hardware to use
 * \param openair0_cfg RF frontend parameters set by application
 * \returns 0 on success
 */
int device_init(openair0_device_t *device, openair0_config_t *openair0_cfg)
{
  int status;

  yunsdr_state_t *yunsdr = calloc(1, sizeof(*yunsdr));
  if (!yunsdr)
    return -1;

  LOG_I(HW, "[yunsdr] openair0_cfg[0].sdr_addrs == '%s'\n", openair0_cfg->sdr_addrs ? openair0_cfg->sdr_addrs : "dev=pcies:0");
  LOG_I(HW, "[yunsdr] openair0_cfg[0].rx_num_channels == '%d'\n", openair0_cfg[0].rx_num_channels);
  LOG_I(HW, "[yunsdr] openair0_cfg[0].tx_num_channels == '%d'\n", openair0_cfg[0].tx_num_channels);

  yunsdr->sample_rate = (unsigned int)openair0_cfg->sample_rate;
  LOG_I(HW, "[yunsdr] sampling_rate %d\n", yunsdr->sample_rate);
  yunsdr->rx_num_channels = openair0_cfg[0].rx_num_channels;
  yunsdr->tx_num_channels = openair0_cfg[0].tx_num_channels;

  RX_MTU = openair0_cfg[0].sample_rate / 1000 / 2;
  if (RX_MTU >= 61440)
    RX_MTU = 61440;
  else if (!(RX_MTU % 5760))
    RX_MTU = 5760;
  else
    RX_MTU = 30720;

  bool rx_ant = true;
  bool pa_status = false;
  int auxdac1 = 0;
  const char *address = "pcies:0";
  char *options = strdup(openair0_cfg->sdr_addrs ? openair0_cfg->sdr_addrs : "");
  if (!options) {
    free(yunsdr);
    return -1;
  }

  char *next = NULL;
  for (char *opt = strtok_r(options, ",", &next); opt; opt = strtok_r(NULL, ",", &next)) {
    opt += strspn(opt, " \t");
    if (strncmp(opt, "dev=", 4) == 0 && opt[4] != '\0')
      address = opt + 4;
    else if (strncmp(opt, "auxdac1=", 8) == 0)
      auxdac1 = atoi(opt + 8);
    else if (strncmp(opt, "pa=", 3) == 0)
      pa_status = strcmp(opt + 3, "enabled") == 0;
    else if (strncmp(opt, "rx_ant=", 7) == 0)
      rx_ant = strcmp(opt + 7, "trx") != 0;
  }

  char dev_str[128];
  int len = RX_MTU < 30720 ? snprintf(dev_str, sizeof(dev_str), "%s,nsamples_recv_frame:%u", address, RX_MTU)
                           : snprintf(dev_str, sizeof(dev_str), "%s", address);
  const char *isac_dir = getenv("OAI_ISAC_DIR");
  const bool physical_pair = strcmp(address, "pcies:0") == 0;
  bool isac_address = physical_pair || strcmp(address, "pcies:0.0") == 0;
  free(options);
  if (isac_dir && (!isac_address || (physical_pair && openair0_cfg->clock_source != internal) || (openair0_cfg->tx_num_channels != 1 && openair0_cfg->tx_num_channels != 2) || openair0_cfg->sample_rate != 122880000)) {
    LOG_E(HW, "ISAC requires pcies:0 (internal) or pcies:0.0, one or two TX and 122.88 MS/s\n");
    free(yunsdr);
    return -1;
  }
  if (len < 0 || (size_t)len >= sizeof(dev_str)) {
    LOG_E(HW, "[yunsdr] Invalid device address\n");
    free(yunsdr);
    return -1;
  }
  LOG_I(HW, "[yunsdr] Using %s\n", dev_str);
  if ((yunsdr->dev = yunsdr_open_device(dev_str)) == NULL) {
    LOG_E(HW, "[yunsdr] Failed to open yunsdr\n");
    free(yunsdr);
    return -1;
  }

  uint32_t model = 0;
  if (yunsdr_get_model_version(yunsdr->dev, &model) < 0) {
    LOG_E(HW, "[yunsdr] Cannot read device model\n");
    yunsdr_close_device(yunsdr->dev);
    free(yunsdr);
    return -1;
  }
  model &= 0xffff;
  yunsdr->BoardType = (YUNSDRBoardType)model;
  LOG_I(HW, "[yunsdr] Device model: %d\n", model);
  yunsdr_cfg_result_t res = yunsdr_get_config(yunsdr->BoardType, (uint64_t)openair0_cfg->sample_rate);
  if (res.success) {
    openair0_cfg[0].tx_sample_advance = res.tx_adv;
    openair0_cfg[0].tx_bw = res.bandwidth;
    openair0_cfg[0].rx_bw = res.bandwidth;
  } else {
    LOG_I(HW, "[yunsdr] Unknown device or unsupported configuration\n");
    exit(-1);
  }

  openair0_cfg->rx_gain_calib_table = yunsdr->BoardType == Y230 ? calib_table_y230 : NULL;
  for (int i = 0; i < yunsdr->rx_num_channels; i++) {
    openair0_cfg->rx_gain_offset[i] = 0.0;
    if (openair0_cfg->rx_gain_calib_table)
      set_rx_gain_offset(openair0_cfg, i);
  }

  LOG_I(HW, "[yunsdr] Initializing openair0_device_t\n");
  switch (openair0_cfg[0].clock_source) {
    case external:
      LOG_I(HW, "[yunsdr] clock_source: external\n");
      yunsdr_set_ref_clock(yunsdr->dev, 0, EXTERNAL_REFERENCE);
      yunsdr_set_pps_select(yunsdr->dev, 0, PPS_EXTERNAL_EN);
      break;
    case gpsdo:
      LOG_I(HW, "[yunsdr] clock_source: gpsdo\n");
      yunsdr_set_ref_clock(yunsdr->dev, 0, INTERNAL_REFERENCE);
      yunsdr_set_pps_select(yunsdr->dev, 0, PPS_GPS_EN);
      break;
    case internal:
    default:
      yunsdr_set_ref_clock(yunsdr->dev, 0, INTERNAL_REFERENCE);
      yunsdr_set_pps_select(yunsdr->dev, 0, PPS_INTERNAL_EN);
      LOG_I(HW, "[yunsdr] clock_source: internal\n");
      break;
  }
  yunsdr_set_auxdac1(yunsdr->dev, 0, auxdac1);
  if (pa_status) {
    yunsdr_set_duplex_select(yunsdr->dev, 0, RF_FDD);
    yunsdr_set_trxsw_fpga_enable(yunsdr->dev, 0, 1);
    yunsdr_set_rx_ant_enable(yunsdr->dev, 0, 0);
  } else if (openair0_cfg->duplex_mode == duplex_mode_TDD && !rx_ant) {
    yunsdr_set_duplex_select(yunsdr->dev, 0, RF_TDD);
    yunsdr_set_trxsw_fpga_enable(yunsdr->dev, 0, 1);
    yunsdr_set_rx_ant_enable(yunsdr->dev, 0, 0);
  } else {
    yunsdr_set_duplex_select(yunsdr->dev, 0, RF_FDD);
    yunsdr_set_trxsw_fpga_enable(yunsdr->dev, 0, 0);
    yunsdr_set_rx_ant_enable(yunsdr->dev, 0, 1);
  }
  LOG_I(HW, "[yunsdr] RX Ant:%s\n", rx_ant ? "Enabled" : "Disabled");
  yunsdr_set_tx_fir_en_dis(yunsdr->dev, 0, 0);
  yunsdr_set_rx_fir_en_dis(yunsdr->dev, 0, 0);

  int max_idx = ((yunsdr->rx_num_channels > 2 || yunsdr->tx_num_channels > 2) ? 1 : 0);

  for (int chip_idx = 0; chip_idx <= max_idx; chip_idx++) {
    // RX port Initialize
    if ((status = yunsdr_set_rx_lo_freq(yunsdr->dev, chip_idx, (uint64_t)(openair0_cfg->rx_freq[0]))) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set RX frequency\n");
    } else
      LOG_I(HW, "[yunsdr] set RX frequency to %lu\n", (uint64_t)(openair0_cfg->rx_freq[0]));
    if ((status = yunsdr_set_rx_sampling_freq(yunsdr->dev, chip_idx, (uint32_t)(openair0_cfg->sample_rate))) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set RX sample rate\n");
    } else
      LOG_I(HW, "[yunsdr] set RX sample rate to %u\n", (uint32_t)(openair0_cfg->sample_rate));
    if ((status = yunsdr_set_rx_rf_bandwidth(yunsdr->dev, chip_idx, (uint32_t)(openair0_cfg->rx_bw))) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set RX bandwidth\n");
    } else
      LOG_I(HW, "[yunsdr] set RX bandwidth to %u\n", (uint32_t)(openair0_cfg->rx_bw));

    if ((status = yunsdr_set_rx1_gain_control_mode(yunsdr->dev, chip_idx, 0)) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set RX1 Gain Control Mode\n");
    } else
      LOG_I(HW, "[yunsdr] set RX1 Gain Control Mode MGC\n");

    uint32_t rxgain = openair0_cfg->rx_gain[0] - openair0_cfg->rx_gain_offset[0];
    if (openair0_cfg->rx_gain_offset[0] > 0) {
      if (rxgain > 30)
        rxgain = 60;
      else
        rxgain *= 2;
    } else {
      if (rxgain > 60)
        rxgain = 60;
    }
    if ((status = yunsdr_set_rx1_rf_gain(yunsdr->dev, chip_idx, rxgain)) < 0) {
      LOG_I(HW, "[yunsdr] Failed to set RX1 gain\n");
    } else
      LOG_I(HW, "[yunsdr] set RX1 gain to %u\n", rxgain);

    if ((status = yunsdr_set_rx2_gain_control_mode(yunsdr->dev, chip_idx, 0)) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set RX2 Gain Control Mode\n");
    } else
      LOG_I(HW, "[yunsdr] set RX2 Gain Control Mode MGC\n");

    if ((status = yunsdr_set_rx2_rf_gain(yunsdr->dev, chip_idx, rxgain)) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set RX2 gain\n");
    } else
      LOG_I(HW, "[yunsdr] set RX2 gain to %u\n", rxgain);

    // TX port Initialize
    if ((status = yunsdr_set_tx_lo_freq(yunsdr->dev, chip_idx, (uint64_t)openair0_cfg->tx_freq[0])) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set TX frequency\n");
    } else
      LOG_I(HW, "[yunsdr] set TX Frequency to %lu\n", (uint64_t)openair0_cfg->tx_freq[0]);

    if ((status = yunsdr_set_tx_sampling_freq(yunsdr->dev, chip_idx, (uint32_t)openair0_cfg->sample_rate)) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set TX sample rate\n");
    } else
      LOG_I(HW, "[yunsdr] set TX sampling rate to %u\n", (uint32_t)openair0_cfg->sample_rate);

    if ((status = yunsdr_set_tx_rf_bandwidth(yunsdr->dev, chip_idx, (uint32_t)openair0_cfg->tx_bw)) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set TX bandwidth\n");
    } else
      LOG_I(HW, "[yunsdr] set TX bandwidth to %u\n", (uint32_t)openair0_cfg->tx_bw);

    if ((status = yunsdr_set_tx1_attenuation(yunsdr->dev, chip_idx, openair0_cfg->tx_gain[0] * 1000)) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set TX1 gain\n");
    } else
      LOG_I(HW, "[yunsdr] set the TX1 gain to %d\n", 90 - (uint32_t)openair0_cfg->tx_gain[0]);

    if ((status = yunsdr_set_tx2_attenuation(yunsdr->dev, chip_idx, openair0_cfg->tx_gain[1] * 1000)) < 0) {
      LOG_E(HW, "[yunsdr] Failed to set TX2 gain\n");
    } else
      LOG_I(HW, "[yunsdr] set the TX2 gain to %d\n", 90 - (uint32_t)openair0_cfg->tx_gain[1]);
  }

  uint32_t depth = yunsdr->sample_rate / 100 * sizeof(int) * yunsdr->rx_num_channels;
  yunsdr_set_hwbuf_depth(yunsdr->dev, 0, depth);

  if (isac_dir) {
    int ref = openair0_cfg->clock_source == external ? EXTERNAL_REFERENCE : INTERNAL_REFERENCE;
    PPSModeEnum pps = openair0_cfg->clock_source == gpsdo ? PPS_GPS_EN :
                      openair0_cfg->clock_source == external ? PPS_EXTERNAL_EN : PPS_INTERNAL_EN;
    yunsdr->isac = isac_split_start(isac_dir, yunsdr->dev, openair0_cfg->sample_rate, openair0_cfg->tx_freq[0],
                                   openair0_cfg->rx_bw, ref, pps, physical_pair, yunsdr->tx_num_channels);
    if (!yunsdr->isac) {
      LOG_E(HW, "ISAC split receiver initialization failed\n");
      yunsdr_close_device(yunsdr->dev);
      free(yunsdr);
      return -1;
    }
  } else {
    yunsdr_enable_timestamp(yunsdr->dev, 0, 0);
    sleep(2);
    yunsdr_enable_timestamp(yunsdr->dev, 0, 1);
    sleep(2);
  }

  for (int i = 0; i < NCHAN_PER_DEV; i++) {
    int ret = posix_memalign((void **)&cache_buf[i], 4096, BUFFER_SIZE);
    if (ret) {
      LOG_I(HW, "Failed to alloc memory\n");
      return -1;
    }
    ret = posix_memalign((void **)&iq_buf[i], 4096, BUFFER_SIZE);
    if (ret) {
      LOG_I(HW, "Failed to alloc memory\n");
      return -1;
    }
  }

  device->host_type = RAU_HOST;
  device->type = YUNSDR_DEV;
  device->trx_start_func = trx_yunsdr_start;
  device->trx_end_func = trx_yunsdr_end;
  device->trx_read_func = trx_yunsdr_read;
  device->trx_write_func = trx_yunsdr_write;
  device->trx_get_stats_func = trx_yunsdr_get_stats;
  device->trx_reset_stats_func = trx_yunsdr_reset_stats;
  device->trx_stop_func = trx_yunsdr_stop;
  device->trx_set_freq_func = trx_yunsdr_set_freq;
  device->trx_set_gains_func = trx_yunsdr_set_gains;
  device->trx_write_init = trx_yunsdr_write_init;
  device->openair0_cfg = openair0_cfg;
  device->priv = (void *)yunsdr;

  return 0;
}

/*@}*/
