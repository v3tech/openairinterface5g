/* SPDX-License-Identifier: LicenseRef-CSSL-1.0 */
#ifndef OAI_ISAC_SRS_H
#define OAI_ISAC_SRS_H
#include <fcntl.h>
#include <limits.h>
#include <stdatomic.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

// Single cell w47 indoor profile. Keep only occupied pilot REs (TS 38.211 6.4.1.4).
enum { ISAC_PILOTS = 1650, ISAC_DEPTH = 1024 };
struct isac_observation {
  _Atomic uint64_t tag;
  uint64_t ns;
  uint32_t frame, slot, rnti, period, offset, symbol, first, count, comb, fft_start, sequence, reserved;
  c16_t channel[ISAC_PILOTS], pilot[ISAC_PILOTS];
};
struct isac_journal {
  uint64_t version;
  _Atomic uint64_t count;
  struct isac_observation rows[ISAC_DEPTH];
};
static struct isac_journal *isac_ul;

// Set up before the real-time threads and any tracer fork. No file IO in the PHY hot path.
static void __attribute__((constructor)) init_isac_ul(void)
{
  const char *dir = getenv("OAI_ISAC_DIR");
  if (!dir || !getenv("OAI_ISAC_SRS"))
    return;
  char path[PATH_MAX];
  if (snprintf(path, sizeof(path), "%s/srs.iq", dir) >= (int)sizeof(path))
    return;
  int fd = open(path, O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC, 0600);
  if (fd < 0)
    return;
  struct stat st;
  void *p = MAP_FAILED;
  if (!stat(dir, &st) && (geteuid() || !fchown(fd, st.st_uid, st.st_gid))
      && !posix_fallocate(fd, 0, sizeof(struct isac_journal)))
    p = mmap(NULL, sizeof(struct isac_journal), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_POPULATE, fd, 0);
  close(fd);
  if (p == MAP_FAILED) {
    unlink(path);
    return;
  }
  isac_ul = p;
  atomic_init(&isac_ul->count, 0);
  isac_ul->version = 1;
}

static void export_isac_ul(int frame,
                           int slot,
                           int fft_start,
                           const nfapi_nr_srs_pdu_t *p,
                           const nr_srs_info_t *info,
                           const c16_t *ls,
                           const c16_t *pilot)
{
  if (p->subcarrier_spacing != 1 || p->num_symbols || p->num_ant_ports || !p->t_srs || p->comb_size > 1)
    return;
  unsigned comb = 2U << p->comb_size;
  unsigned first = p->bwp_start * 12 + info->k_0_p[0][0];
  unsigned count = get_m_srs(p->config_index, p->bandwidth_index) * 12 / comb;
  if (!count || count > ISAC_PILOTS || first + (count - 1) * comb >= 4096)
    return;
  uint64_t n = atomic_load_explicit(&isac_ul->count, memory_order_relaxed);
  struct isac_observation *r = &isac_ul->rows[n % ISAC_DEPTH];
  atomic_exchange_explicit(&r->tag, 0, memory_order_acq_rel);
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  r->ns = (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
  r->frame = frame;
  r->slot = slot;
  r->rnti = p->rnti;
  r->period = p->t_srs;
  r->offset = p->t_offset;
  r->symbol = p->time_start_position;
  r->first = first;
  r->count = count;
  r->comb = comb;
  r->fft_start = fft_start;
  r->sequence = p->sequence_id;
  for (unsigned k = 0; k < count; k++) {
    r->channel[k] = ls[first + k * comb];
    r->pilot[k] = pilot[first + k * comb];
  }
  atomic_store_explicit(&r->tag, n + 1, memory_order_release);
  atomic_store_explicit(&isac_ul->count, n + 1, memory_order_release);
}
#endif
