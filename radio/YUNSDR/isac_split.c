/* SPDX-License-Identifier: LicenseRef-CSSL-1.0 */
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include "isac_split.h"

enum { ROWS = 200, WIDTH = 4096, BANKS = 16, EPOCH_STEPS = ROWS, FS = 122880000, STEP = FS / 4000 };
struct row {
  _Atomic uint64_t tag;
  int32_t iq[WIDTH];
};
// A separate single-writer journal retains every DMA read / SDK write, including idle CPIs.
enum { RECORDS = 262144 };
struct timing_record {
  _Atomic uint64_t sequence;
  uint64_t hardware, requested;
  uint32_t samples, burst;
};
struct ring {
  uint64_t meta[8];
  struct row data[BANKS][ROWS];
  struct timing_record timing[RECORDS];
  _Atomic uint64_t completed;
};
struct partial_row {
  uint64_t start;
  unsigned used;
  int32_t data[WIDTH];
};
struct isac_split {
  struct partial_row txpart, tx2part, rxpart, rx2part, ulpart;
  YUNSDR_DESCRIPTOR *rx;
  struct ring *txring, *tx2ring, *rxring, *rx2ring, *ulring;
  pthread_t thread;
  atomic_bool stop;
  int started;
  uint64_t packets, gaps, last_end;
  void *buffer, *buffer2;
};

static struct ring *create_ring(const char *dir, const char *name, uint64_t fc)
{
  char path[PATH_MAX];
  if (snprintf(path, sizeof(path), "%s/%s.iq", dir, name) >= (int)sizeof(path))
    return NULL;
  int fd = open(path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
  if (fd < 0)
    return NULL;
  struct ring *ring = MAP_FAILED;
  struct stat dir_info;
  if (stat(dir, &dir_info) == 0 && (!geteuid() ? fchown(fd, dir_info.st_uid, dir_info.st_gid) == 0 : 1)
      && posix_fallocate(fd, 0, sizeof(*ring)) == 0)
    ring = mmap(NULL, sizeof(*ring), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  close(fd);
  if (ring == MAP_FAILED) {
    unlink(path);
    return NULL;
  }
  uint64_t meta[] = {1, FS, fc, WIDTH, ROWS, BANKS, STEP, EPOCH_STEPS};
  atomic_init(&ring->completed, 0);
  memcpy(ring->meta, meta, sizeof(meta));
  return ring;
}

static void record_timing(struct ring *ring, uint64_t stamp, uint64_t requested, unsigned count, unsigned burst)
{
  uint64_t index = atomic_load_explicit(&ring->completed, memory_order_relaxed);
  struct timing_record *entry = &ring->timing[index % RECORDS];
  atomic_exchange_explicit(&entry->sequence, 0, memory_order_acq_rel);
  entry->hardware = stamp;
  entry->requested = requested;
  entry->samples = count;
  entry->burst = burst;
  atomic_store_explicit(&entry->sequence, index + 1, memory_order_release);
  atomic_store_explicit(&ring->completed, index + 1, memory_order_release);
}

/* Assemble a window spanning two DMA blocks only when the device timestamps are contiguous. */
static void publish(struct ring *ring, struct partial_row *part, uint64_t stamp, const int32_t *iq, unsigned count, unsigned shift)
{
  if (part->used && stamp != part->start + part->used)
    part->used = 0;
  uint64_t end = stamp + count;
  uint64_t first = part->used ? part->start : ((stamp + STEP - 1) / STEP) * STEP;
  for (uint64_t start = first; start < end; start += STEP) {
    uint64_t index = start / STEP;
    unsigned row = index % EPOCH_STEPS;
    // Shifted bank records symbol 12 only in full UL slots 8 and 9 of each 5 ms period.
    if (shift && index % 20 != 16 && index % 20 != 18)
      continue;
    uint64_t pos = start + part->used;
    unsigned needed = WIDTH - part->used;
    if (end - pos < needed) {
      memcpy(part->data + part->used, iq + (pos - stamp), (end - pos) * sizeof(*iq));
      part->start = start;
      part->used += end - pos;
      return;
    }
    struct row *out = &ring->data[(index / EPOCH_STEPS) % BANKS][row];
    atomic_exchange_explicit(&out->tag, 0, memory_order_acq_rel);
    if (part->used)
      memcpy(out->iq, part->data, part->used * sizeof(*iq));
    memcpy(out->iq + part->used, iq + (pos - stamp), needed * sizeof(*iq));
    atomic_store_explicit(&out->tag, start + shift + 1, memory_order_release);
    part->used = 0;
  }
}

void isac_split_tx(isac_split_t *s, uint64_t stamp, uint64_t requested, const void *iq, const void *iq2, unsigned count, unsigned burst)
{
  if (s) {
    if (s->tx2ring) {
      if (!iq2)
        return;
      record_timing(s->tx2ring, stamp, requested, count, burst);
      publish(s->tx2ring, &s->tx2part, stamp, iq2, count, 0);
    }
    record_timing(s->txring, stamp, requested, count, burst);
    publish(s->txring, &s->txpart, stamp, iq, count, 0);
  }
}

static void *sense(void *arg)
{
  isac_split_t *s = arg;
  while (!atomic_load(&s->stop)) {
    uint64_t stamp = 0;
    void *channels[] = {s->buffer, s->buffer2};
    if (yunsdr_read_samples_multiport(s->rx, channels, 2 * STEP, s->rx2ring ? 3 : 1, &stamp) != 2 * STEP) {
      fprintf(stderr, "ISAC: sense RX stopped on SDK read error\n");
      break;
    }
    if (s->packets && s->last_end != stamp)
      ++s->gaps;
    ++s->packets;
    s->last_end = stamp + 2 * STEP;
    record_timing(s->rxring, stamp, 0, 2 * STEP, 0);
    publish(s->rxring, &s->rxpart, stamp, s->buffer, 2 * STEP, 0);
    if (s->rx2ring) {
      // SDK returns only the first enabled port's stamp. Validate each waveform on the consumer.
      record_timing(s->rx2ring, stamp, 0, 2 * STEP, 0);
      publish(s->rx2ring, &s->rx2part, stamp, s->buffer2, 2 * STEP, 0);
    }
    // 30 kHz, normal CP, 122.88 MS/s, n78 N_TA_offset=1600. Start halfway through the CP.
    const unsigned shift = 12 * (4096 + 288) + 64 + 288 - 1600 - 144;
    if (s->ulring && stamp >= shift)
      publish(s->ulring, &s->ulpart, stamp - shift, s->buffer, 2 * STEP, shift);
  }
  return NULL;
}

uint64_t isac_split_stop(isac_split_t *s)
{
  if (!s)
    return 0;
  atomic_store(&s->stop, 1);
  if (s->started) {
    pthread_join(s->thread, NULL);
    fprintf(stderr, "ISAC: captured %"PRIu64" RX blocks, %"PRIu64" timestamp discontinuities\n", s->packets, s->gaps);
    uint64_t reset = 0xFFAABBC0;
    yunsdr_read_samples_multiport(s->rx, NULL, 0, s->rx2ring ? 3 : 1, &reset);
  }
  uint64_t received = s->packets;
  if (s->rx)
    yunsdr_close_device(s->rx);
  if (s->ulring)
    munmap(s->ulring, sizeof(*s->ulring));
  if (s->rxring)
    munmap(s->rxring, sizeof(*s->rxring));
  if (s->tx2ring)
    munmap(s->tx2ring, sizeof(*s->tx2ring));
  if (s->txring)
    munmap(s->txring, sizeof(*s->txring));
  if (s->rx2ring)
    munmap(s->rx2ring, sizeof(*s->rx2ring));
  free(s->buffer2);
  free(s->buffer);
  free(s);
  return received;
}

// Independent command latencies bound the RX-minus-TX offset. A mid-point is
// not a sample-accurate calibration; matching the captured waveforms is still required.
static int sync_counters(YUNSDR_DESCRIPTOR *gnb, YUNSDR_DESCRIPTOR *rx)
{
  for (int attempt = 1; attempt <= 3; ++attempt) {
    if (yunsdr_enable_timestamp(gnb, 0, 0) < 0 || yunsdr_enable_timestamp(rx, 0, 0) < 0)
      return -1;
    sleep(2);
    if (yunsdr_enable_timestamp(gnb, 0, 1) < 0 || yunsdr_enable_timestamp(rx, 0, 1) < 0)
      return -1;
    sleep(2);

    int64_t lower = INT64_MIN, upper = INT64_MAX;
    int good = 0;
    for (int i = 0; i < 32; ++i) {
      YUNSDR_DESCRIPTOR *outer = i % 2 ? rx : gnb;
      YUNSDR_DESCRIPTOR *inner = i % 2 ? gnb : rx;
      uint64_t a, b, c;
      if (yunsdr_read_timestamp(outer, 0, &a) < 0 || yunsdr_read_timestamp(inner, 0, &b) < 0
          || yunsdr_read_timestamp(outer, 0, &c) < 0)
        return -1;
      if (!a || !b || c <= a || c - a > FS / 100)
        continue;
      int64_t lo = i % 2 ? (int64_t)a - (int64_t)b : (int64_t)b - (int64_t)c;
      int64_t hi = i % 2 ? (int64_t)c - (int64_t)b : (int64_t)b - (int64_t)a;
      if (lo > lower)
        lower = lo;
      if (hi < upper)
        upper = hi;
      ++good;
    }
    fprintf(stderr, "ISAC: PPS attempt %d, %d brackets, RX-TX bounds [%"PRId64", %"PRId64"] samples\n",
            attempt, good, lower, upper);
    if (good >= 16 && lower <= 0 && upper >= 0 && lower > -2 * STEP && upper < 2 * STEP)
      return 0;
    // Avoid repeating an unlucky enable sequence at the same PPS phase.
    usleep(200000 * attempt);
  }
  fprintf(stderr, "ISAC: cannot establish a common PPS epoch\n");
  return -1;
}

#define CHECK(cmd) do { if ((cmd) < 0) { fprintf(stderr, "ISAC: failed %s\n", #cmd); goto fail; } } while (0)

isac_split_t *isac_split_start(const char *dir, YUNSDR_DESCRIPTOR *gnb, uint32_t fs, uint64_t fc,
                               uint32_t bw, int clock_source, PPSModeEnum pps, int physical_pair, int tx_ports)
{
  if (fs != FS || (tx_ports != 1 && tx_ports != 2))
    return NULL;
  isac_split_t *s = calloc(1, sizeof(*s));
  if (!s)
    return NULL;
  atomic_init(&s->stop, 0);
  if (tx_ports == 2) {
    s->tx2ring = create_ring(dir, "tx2", fc);
    if (!s->tx2ring)
      goto fail;
    fprintf(stderr, "ISAC: recording both DL TX ports on a common clock\n");
  }
  s->txring = create_ring(dir, "tx", fc);
  s->rxring = create_ring(dir, "rx", fc);
  if (!s->txring || !s->rxring || posix_memalign(&s->buffer, 4096, 2 * STEP * sizeof(int32_t)))
    goto fail;
  const char *ports = getenv("OAI_ISAC_RX_CHANNELS");
  if (ports && strcmp(ports, "1") && strcmp(ports, "2")) {
    fprintf(stderr, "ISAC: expected OAI_ISAC_RX_CHANNELS=1 or 2\n");
    goto fail;
  }
  if (ports && !strcmp(ports, "2")) {
    s->rx2ring = create_ring(dir, "rx2", fc);
    if (!s->rx2ring || posix_memalign(&s->buffer2, 4096, 2 * STEP * sizeof(int32_t)))
      goto fail;
  }
  if (getenv("OAI_ISAC_SRS")) {
    s->ulring = create_ring(dir, "ul", fc);
    if (!s->ulring)
      goto fail;
  }
  s->rx = yunsdr_open_device(physical_pair ? "pcies:1" : "pcies:0.1");
  if (!s->rx)
    goto fail;
  CHECK(yunsdr_set_ref_clock(s->rx, 0, physical_pair ? EXTERNAL_REFERENCE : clock_source));
  CHECK(yunsdr_set_pps_select(s->rx, 0, physical_pair ? PPS_EXTERNAL_EN : pps));
  CHECK(yunsdr_set_pps_select(gnb, 0, pps));
  CHECK(yunsdr_set_rx_ant_enable(s->rx, 0, 1));
  CHECK(yunsdr_set_rx_lo_freq(s->rx, 0, fc));
  CHECK(yunsdr_set_rx_sampling_freq(s->rx, 0, fs));
  CHECK(yunsdr_set_rx_rf_bandwidth(s->rx, 0, bw));
  CHECK(yunsdr_set_rx1_gain_control_mode(s->rx, 0, 0));
  CHECK(yunsdr_set_rx1_rf_gain(s->rx, 0, 20));
  if (s->rx2ring) {
    CHECK(yunsdr_set_rx2_gain_control_mode(s->rx, 0, 0));
    CHECK(yunsdr_set_rx2_rf_gain(s->rx, 0, 20));
    fprintf(stderr, "ISAC: sensing RX1+RX2 multiport mask 3, common SDK timestamp\n");
  }
  CHECK(yunsdr_set_hwbuf_depth(s->rx, 0, fs / 100 * sizeof(int32_t)));
  if (sync_counters(gnb, s->rx) < 0)
    goto fail;
  if (pthread_create(&s->thread, NULL, sense, s))
    goto fail;
  s->started = 1;
  return s;
fail:
  isac_split_stop(s);
  return NULL;
}
