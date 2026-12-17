/* SPDX-License-Identifier: LicenseRef-CSSL-1.0 */
#ifndef ISAC_SPLIT_H
#define ISAC_SPLIT_H
#include <stdint.h>
#include "yunsdr_api_ss.h"

typedef struct isac_split isac_split_t;
isac_split_t *isac_split_start(const char *dir, YUNSDR_DESCRIPTOR *gnb, uint32_t fs, uint64_t fc,
                               uint32_t bw, int clock_source, PPSModeEnum pps, int physical_pair, int tx_ports);
void isac_split_tx(isac_split_t *s, uint64_t stamp, uint64_t requested, const void *iq, const void *iq2, unsigned count, unsigned burst);
uint64_t isac_split_stop(isac_split_t *s);
#endif
