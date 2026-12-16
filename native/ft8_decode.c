/* Decoder frontend adapted from kgoba/ft8_lib demo/decode_ft8.c.
 * Copyright (c) 2018 Kārlis Goba, MIT license. See vendor/ft8_lib/LICENSE.
 * Receive-only frontend with SNR estimates, bounded cancellation and hash cache.
 */
#include "gfsk.h"
#include <common/monitor.h>
#include <ctype.h>
#include <ft8/decode.h>
#include <ft8/encode.h>
#include <ft8/message.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define LOG_LEVEL LOG_ERROR
#include <ft8/debug.h>

enum {
  kMin_score = 10,
  kMax_candidates = 140,
  kLDPC_iterations = 25,
  kMax_decoded_messages = 50
};

#define CALLSIGN_HASHTABLE_SIZE 512
static struct {
  char callsign[12];
  uint32_t hash;
  unsigned age;
} callsign_hashtable[CALLSIGN_HASHTABLE_SIZE];
static int callsign_hashtable_size;

static void hashtable_cleanup(unsigned max_age) {
  for (int i = 0; i < CALLSIGN_HASHTABLE_SIZE; i++) {
    if (!callsign_hashtable[i].callsign[0])
      continue;
    if (++callsign_hashtable[i].age > max_age) {
      callsign_hashtable[i].callsign[0] = 0;
      callsign_hashtable_size--;
    }
  }
}
static void hashtable_add(const char *call, uint32_t hash) {
  int slot = -1, oldest = 0;
  if (strlen(call) > 11 || strlen(call) < 3 || hash > 0x3fffff)
    return;
  for (const char *c = call; *c; c++)
    if (!isupper((unsigned char)*c) && !isdigit((unsigned char)*c) && *c != '/')
      return;
  for (int i = 0; i < CALLSIGN_HASHTABLE_SIZE; i++) {
    if (!strcmp(callsign_hashtable[i].callsign, call)) {
      slot = i;
      break;
    }
    if (!callsign_hashtable[i].callsign[0] && slot < 0)
      slot = i;
    if (callsign_hashtable[i].age > callsign_hashtable[oldest].age)
      oldest = i;
  }
  if (slot < 0)
    slot = oldest;
  if (!callsign_hashtable[slot].callsign[0])
    callsign_hashtable_size++;
  strcpy(callsign_hashtable[slot].callsign, call);
  callsign_hashtable[slot].hash = hash;
  callsign_hashtable[slot].age = 0;
}
static bool hashtable_lookup(ftx_callsign_hash_type_t type, uint32_t hash,
                             char *call) {
  unsigned shift = type == FTX_CALLSIGN_HASH_10_BITS   ? 12
                   : type == FTX_CALLSIGN_HASH_12_BITS ? 10
                                                       : 0;
  int best = -1;
  bool ambiguous = false;
  for (int i = 0; i < CALLSIGN_HASHTABLE_SIZE; i++) {
    if (callsign_hashtable[i].callsign[0] &&
        (callsign_hashtable[i].hash >> shift) == hash) {
      if (best < 0 ||
          callsign_hashtable[i].age < callsign_hashtable[best].age) {
        best = i;
        ambiguous = false;
      } else if (callsign_hashtable[i].age == callsign_hashtable[best].age)
        ambiguous = true;
    }
  }
  if (best < 0 || ambiguous) {
    call[0] = 0;
    return false;
  }
  strcpy(call, callsign_hashtable[best].callsign);
  return true;
}
static void cache_load(const char *path) {
  if (!path)
    return;
  FILE *f = fopen(path, "r");
  if (!f)
    return;
  char call[12];
  unsigned hash, age;
  for (int i = 0; i < CALLSIGN_HASHTABLE_SIZE &&
                  fscanf(f, "%u %u %11s", &age, &hash, call) == 3;
       i++) {
    if (age > 180)
      continue;
    hashtable_add(call, hash);
    for (int j = 0; j < CALLSIGN_HASHTABLE_SIZE; j++)
      if (!strcmp(callsign_hashtable[j].callsign, call))
        callsign_hashtable[j].age = age;
  }
  fclose(f);
}
static void cache_save(const char *path) {
  if (!path || strlen(path) > 4000)
    return;
  char temp[4096];
  snprintf(temp, sizeof(temp), "%s.XXXXXX", path);
  int fd = mkstemp(temp);
  if (fd < 0)
    return;
  FILE *f = fdopen(fd, "w");
  if (!f) {
    close(fd);
    unlink(temp);
    return;
  }
  for (int i = 0; i < CALLSIGN_HASHTABLE_SIZE; i++)
    if (callsign_hashtable[i].callsign[0])
      fprintf(f, "%u %u %s\n", callsign_hashtable[i].age,
              callsign_hashtable[i].hash, callsign_hashtable[i].callsign);
  int failed = fflush(f);
  if (!failed)
    failed = fsync(fd);
  if (fclose(f) != 0)
    failed = 1;
  if (failed || rename(temp, path) != 0)
    unlink(temp);
}

ftx_callsign_hash_interface_t hash_if = {.lookup_hash = hashtable_lookup,
                                         .save_hash = hashtable_add};

/* Approximate SNR in a 2500 Hz reference bandwidth, from spectral energy.
 * Integrate the reconstructed tone's Hann main lobe, subtract local median
 * noise (corrected for exponential-power median), and normalize by bandwidth.
 * This is independent of the Costas synchronization score. */
static int compare_float(const void *a, const void *b) {
  float x = *(const float *)a, y = *(const float *)b;
  return (x > y) - (x < y);
}
static float power_at(const ftx_waterfall_t *wf, int block, int sub, int q) {
  int bin = q / wf->freq_osr, fs = q % wf->freq_osr;
  int index =
      block * wf->block_stride + (sub * wf->freq_osr + fs) * wf->num_bins + bin;
  return powf(10.0f, WF_ELEM_MAG(wf->mag[index]) / 10.0f);
}
static int estimate_snr(const monitor_t *mon, const ftx_candidate_t *cand,
                        const ftx_message_t *msg) {
  const ftx_waterfall_t *wf = &mon->wf;
  uint8_t tones[105];
  bool ft4 = mon->wf.protocol == FTX_PROTOCOL_FT4;
  int symbols = ft4 ? 105 : 79;
  if (ft4)
    ft4_encode(msg->payload, tones);
  else
    ft8_encode(msg->payload, tones);
  double energy = 0, noise_sum = 0;
  int used = 0;
  int limit = wf->num_bins * wf->freq_osr;
  for (int k = ft4 ? 1 : 0; k < symbols - (ft4 ? 1 : 0); k++) {
    int block = cand->time_offset + k;
    if (block < 0 || block >= wf->num_blocks)
      continue;
    int base = cand->freq_offset * wf->freq_osr + cand->freq_sub;
    int center = base + tones[k] * wf->freq_osr;
    if (center < 2 || center + 2 >= limit)
      continue;
    float noise[160];
    int n = 0;
    for (int q = base - 70; q <= base + 84 && n < 160; q++)
      if (q >= 0 && q < limit && (q < base - 5 || q > base + 19))
        noise[n++] = power_at(wf, block, cand->time_sub, q);
    if (n < 20)
      continue;
    qsort(noise, n, sizeof(float), compare_float);
    float floor = noise[n / 2] / 0.69314718f;
    float total = 0;
    for (int q = center - 2; q <= center + 2; q++)
      total += power_at(wf, block, cand->time_sub, q);
    energy += total - 5 * floor;
    noise_sum += floor;
    used++;
  }
  if (!used || energy <= 0 || noise_sum <= 0)
    return -50;
  float snr =
      10 * log10f((float)(energy / noise_sum) *
                  (1.0f / (mon->symbol_period * wf->freq_osr)) / 2500.0f);
  return (int)lroundf(fmaxf(-50, fminf(49, snr)));
}

typedef struct {
  ftx_message_t message;
  ftx_candidate_t candidate;
  float frequency, time;
  int snr;
} decoded_t;

/* Fit the decoded GFSK's two quadratures in short segments. This handles
 * unknown receiver phase and small residual frequency errors without assuming
 * an ideal constant-gain channel. Only CRC-valid first-pass signals are
 * removed. Work and memory are bounded; no RF/audio output is touched. */
static double fit_signal(const float *pcm, int count, const float *x,
                         const float *y, int n, int start, int stride,
                         float *residual) {
  double removed = 0;
  const int segment = 960; /* 80 ms, narrower than one FT8 symbol */
  for (int a = 0; a < n; a += segment) {
    double xx = 0, yy = 0, xy = 0, px = 0, py = 0;
    int end = a + segment < n ? a + segment : n;
    for (int i = a; i < end; i += stride) {
      int j = start + i;
      if (j < 0 || j >= count)
        continue;
      xx += x[i] * x[i];
      yy += y[i] * y[i];
      xy += x[i] * y[i];
      px += pcm[j] * x[i];
      py += pcm[j] * y[i];
    }
    double det = xx * yy - xy * xy;
    if (det < 1e-9)
      continue;
    double u = (px * yy - py * xy) / det, v = (py * xx - px * xy) / det;
    removed += u * px + v * py;
    if (residual)
      for (int i = a; i < end; i++) {
        int j = start + i;
        if (j >= 0 && j < count)
          residual[j] -= (float)(u * x[i] + v * y[i]);
      }
  }
  return removed * stride;
}
static bool subtract_signal(float *pcm, int count, const monitor_t *mon,
                            const decoded_t *d) {
  bool ft4 = mon->wf.protocol == FTX_PROTOCOL_FT4;
  int symbols = ft4 ? 105 : 79, n = symbols * mon->block_size;
  uint8_t tones[105];
  if (ft4)
    ft4_encode(d->message.payload, tones);
  else
    ft8_encode(d->message.payload, tones);
  float *x = malloc((size_t)n * sizeof(float)),
        *y = malloc((size_t)n * sizeof(float));
  if (!x || !y) {
    free(x);
    free(y);
    return false;
  }
  synth_gfsk_iq(tones, symbols, d->frequency, ft4 ? 1.0f : 2.0f,
                mon->symbol_period, 12000, x, y);
  /* Monitor reports the end of its overlapping analysis frame. Search one
   * symbol around the coarse start and refine to 2 ms using sampled fits. */
  int coarse = (int)lroundf(d->time * 12000), best = coarse;
  double score = -1, total = 0;
  for (int i = 0; i < count; i++)
    total += pcm[i] * pcm[i];
  for (int start = coarse - mon->block_size; start <= coarse + mon->block_size;
       start += 24) {
    double e = fit_signal(pcm, count, x, y, n, start, 16, NULL);
    if (e > score) {
      score = e;
      best = start;
    }
  }
  bool removed = score > total * 0.015;
  if (removed)
    fit_signal(pcm, count, x, y, n, best, 1, pcm);
  free(x);
  free(y);
  return removed;
}
static int decode_pass(const monitor_t *mon, const monitor_t *original,
                       decoded_t *decoded, int count) {
  ftx_candidate_t candidates[kMax_candidates];
  int n =
      ftx_find_candidates(&mon->wf, kMax_candidates, candidates, kMin_score);
  for (int i = 0; i < n && count < kMax_decoded_messages; i++) {
    ftx_message_t msg;
    ftx_decode_status_t status;
    if (!ftx_decode_candidate(&mon->wf, &candidates[i], kLDPC_iterations, &msg,
                              &status))
      continue;
    bool duplicate = false;
    for (int j = 0; j < count; j++)
      if (!memcmp(decoded[j].message.payload, msg.payload, sizeof(msg.payload)))
        duplicate = true;
    if (duplicate)
      continue;
    decoded_t *d = &decoded[count++];
    d->message = msg;
    d->candidate = candidates[i];
    d->frequency = (mon->min_bin + candidates[i].freq_offset +
                    (float)candidates[i].freq_sub / mon->wf.freq_osr) /
                   mon->symbol_period;
    d->time = (candidates[i].time_offset +
               (float)candidates[i].time_sub / mon->wf.time_osr) *
              mon->symbol_period;
    d->snr = estimate_snr(original, &candidates[i], &msg);
    char text[FTX_MAX_MESSAGE_LENGTH];
    ftx_message_offsets_t offsets;
    ftx_message_decode(&msg, &hash_if, text,
                       &offsets); /* learn calls before final unpack */
  }
  return count;
}

int main(int argc, char **argv) {
  bool ft4 = false, second_pass = true;
  const char *cache = NULL;
  for (int i = 1; i < argc; i++) {
    if (!strcmp(argv[i], "FT4"))
      ft4 = true;
    else if (!strcmp(argv[i], "--single-pass"))
      second_pass = false;
    else if (!strcmp(argv[i], "--hash-cache") && i + 1 < argc)
      cache = argv[++i];
    else
      return 2;
  }
  const int capacity = ft4 ? 90000 : 180000;
  int16_t *pcm = malloc((size_t)capacity * sizeof(int16_t));
  float *signal = malloc((size_t)capacity * sizeof(float));
  if (!pcm || !signal) {
    free(pcm);
    free(signal);
    return 1;
  }
  int count = (int)fread(pcm, sizeof(int16_t), (size_t)capacity, stdin);
  if (ferror(stdin) || count < (ft4 ? 72000 : 108000)) {
    fprintf(stderr, "Expected a complete FT8 or FT4 PCM capture\n");
    free(pcm);
    free(signal);
    return 2;
  }
  for (int i = 0; i < count; ++i)
    signal[i] = pcm[i] / 32768.0f;
  free(pcm);
  monitor_config_t config = {.f_min = 100,
                             .f_max = 3200,
                             .sample_rate = 12000,
                             .time_osr = 2,
                             .freq_osr = 2,
                             .protocol =
                                 ft4 ? FTX_PROTOCOL_FT4 : FTX_PROTOCOL_FT8};
  monitor_t monitor;
  cache_load(cache);
  monitor_init(&monitor, &config);
  for (int offset = 0; offset + monitor.block_size <= count;
       offset += monitor.block_size)
    monitor_process(&monitor, signal + offset);
  decoded_t decoded[kMax_decoded_messages];
  int found = decode_pass(&monitor, &monitor, decoded, 0);
  if (second_pass && found > 0 && found < kMax_decoded_messages) {
    bool removed = false;
    for (int i = 0; i < found; i++)
      removed =
          subtract_signal(signal, count, &monitor, &decoded[i]) || removed;
    if (removed) {
      monitor_t residual;
      monitor_init(&residual, &config);
      for (int offset = 0; offset + residual.block_size <= count;
           offset += residual.block_size)
        monitor_process(&residual, signal + offset);
      found = decode_pass(&residual, &monitor, decoded, found);
      monitor_free(&residual);
    }
  }
  for (int i = 0; i < found; i++) {
    char text[FTX_MAX_MESSAGE_LENGTH];
    ftx_message_offsets_t offsets;
    if (ftx_message_decode(&decoded[i].message, &hash_if, text, &offsets) ==
        FTX_MESSAGE_RC_OK)
      printf("%.2f\t%.1f\t%d\t%s\n", decoded[i].time, decoded[i].frequency,
             decoded[i].snr, text);
  }
  hashtable_cleanup(180);
  cache_save(cache);
  monitor_free(&monitor);
  free(signal);
  return 0;
}
