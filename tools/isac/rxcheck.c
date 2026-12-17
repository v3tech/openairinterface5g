/* SPDX-License-Identifier: LicenseRef-CSSL-1.0 */
/* Dual-board PPS and RX-only commissioning; never submits a TX buffer. */
#include <stdio.h>
#include <unistd.h>
#include "isac_split.h"

int main(int argc, char **argv)
{
  if (argc != 2) {
    fprintf(stderr, "usage: %s NEW_RING_DIRECTORY\n", argv[0]);
    return 2;
  }
  YUNSDR_DESCRIPTOR *master = yunsdr_open_device("pcies:0");
  if (!master)
    return 1;
  isac_split_t *s = NULL;
  if (yunsdr_set_ref_clock(master, 0, INTERNAL_REFERENCE) >= 0 &&
      yunsdr_set_rx_sampling_freq(master, 0, 122880000) >= 0)
    s = isac_split_start(argv[1], master, 122880000, 3500000000ULL, 100000000,
                         INTERNAL_REFERENCE, PPS_INTERNAL_EN, 1, 1);
  int ok = s != NULL;
  if (ok)
    sleep(7);
  ok = isac_split_stop(s) > 2 && ok;
  yunsdr_close_device(master);
  return ok ? 0 : 1;
}
