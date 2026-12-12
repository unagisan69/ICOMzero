/* Decoder frontend adapted from kgoba/ft8_lib demo/decode_ft8.c.
 * Copyright (c) 2018 Kārlis Goba, MIT license. See vendor/ft8_lib/LICENSE.
 * The frontend exposes decoding only and reports no estimated SNR.
 */
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <time.h>
#include <math.h>
#include <ft8/encode.h>
#include <ft8/decode.h>
#include <ft8/message.h>
#include <common/monitor.h>

#define LOG_LEVEL LOG_ERROR
#include <ft8/debug.h>

enum { kMin_score = 10, kMax_candidates = 140, kLDPC_iterations = 25,
       kMax_decoded_messages = 50 };

#define CALLSIGN_HASHTABLE_SIZE 256

static struct
{
    char callsign[12]; ///> Up to 11 symbols of callsign + trailing zeros (always filled)
    uint32_t hash;     ///> 8 MSBs contain the age of callsign; 22 LSBs contain hash value
} callsign_hashtable[CALLSIGN_HASHTABLE_SIZE];

static int callsign_hashtable_size;

void hashtable_init(void)
{
    callsign_hashtable_size = 0;
    memset(callsign_hashtable, 0, sizeof(callsign_hashtable));
}

void hashtable_cleanup(uint8_t max_age)
{
    for (int idx_hash = 0; idx_hash < CALLSIGN_HASHTABLE_SIZE; ++idx_hash)
    {
        if (callsign_hashtable[idx_hash].callsign[0] != '\0')
        {
            uint8_t age = (uint8_t)(callsign_hashtable[idx_hash].hash >> 24);
            if (age > max_age)
            {
                LOG(LOG_INFO, "Removing [%s] from hash table, age = %d\n", callsign_hashtable[idx_hash].callsign, age);
                // free the hash entry
                callsign_hashtable[idx_hash].callsign[0] = '\0';
                callsign_hashtable[idx_hash].hash = 0;
                callsign_hashtable_size--;
            }
            else
            {
                // increase callsign age
                callsign_hashtable[idx_hash].hash = (((uint32_t)age + 1u) << 24) | (callsign_hashtable[idx_hash].hash & 0x3FFFFFu);
            }
        }
    }
}

void hashtable_add(const char* callsign, uint32_t hash)
{
    uint16_t hash10 = (hash >> 12) & 0x3FFu;
    int idx_hash = (hash10 * 23) % CALLSIGN_HASHTABLE_SIZE;
    while (callsign_hashtable[idx_hash].callsign[0] != '\0')
    {
        if (((callsign_hashtable[idx_hash].hash & 0x3FFFFFu) == hash) && (0 == strcmp(callsign_hashtable[idx_hash].callsign, callsign)))
        {
            // reset age
            callsign_hashtable[idx_hash].hash &= 0x3FFFFFu;
            LOG(LOG_DEBUG, "Found a duplicate [%s]\n", callsign);
            return;
        }
        else
        {
            LOG(LOG_DEBUG, "Hash table clash!\n");
            // Move on to check the next entry in hash table
            idx_hash = (idx_hash + 1) % CALLSIGN_HASHTABLE_SIZE;
        }
    }
    callsign_hashtable_size++;
    strncpy(callsign_hashtable[idx_hash].callsign, callsign, 11);
    callsign_hashtable[idx_hash].callsign[11] = '\0';
    callsign_hashtable[idx_hash].hash = hash;
}

bool hashtable_lookup(ftx_callsign_hash_type_t hash_type, uint32_t hash, char* callsign)
{
    uint8_t hash_shift = (hash_type == FTX_CALLSIGN_HASH_10_BITS) ? 12 : (hash_type == FTX_CALLSIGN_HASH_12_BITS ? 10 : 0);
    uint16_t hash10 = (hash >> (12 - hash_shift)) & 0x3FFu;
    int idx_hash = (hash10 * 23) % CALLSIGN_HASHTABLE_SIZE;
    while (callsign_hashtable[idx_hash].callsign[0] != '\0')
    {
        if (((callsign_hashtable[idx_hash].hash & 0x3FFFFFu) >> hash_shift) == hash)
        {
            strcpy(callsign, callsign_hashtable[idx_hash].callsign);
            return true;
        }
        // Move on to check the next entry in hash table
        idx_hash = (idx_hash + 1) % CALLSIGN_HASHTABLE_SIZE;
    }
    callsign[0] = '\0';
    return false;
}

ftx_callsign_hash_interface_t hash_if = {
    .lookup_hash = hashtable_lookup,
    .save_hash = hashtable_add
};

/* Approximate SNR in a 2500 Hz reference bandwidth, from spectral energy.
 * Integrate the reconstructed tone's Hann main lobe, subtract local median
 * noise (corrected for exponential-power median), and normalize by bandwidth.
 * This is independent of the Costas synchronization score. */
static int compare_float(const void *a, const void *b) {
    float x=*(const float*)a, y=*(const float*)b; return (x>y)-(x<y);
}
static float power_at(const ftx_waterfall_t *wf, int block, int sub, int q) {
    int bin=q/wf->freq_osr, fs=q%wf->freq_osr;
    int index=block*wf->block_stride+(sub*wf->freq_osr+fs)*wf->num_bins+bin;
    return powf(10.0f, WF_ELEM_MAG(wf->mag[index])/10.0f);
}
static int estimate_snr(const monitor_t *mon, const ftx_candidate_t *cand, const ftx_message_t *msg) {
    const ftx_waterfall_t *wf=&mon->wf;
    uint8_t tones[105];
    bool ft4 = mon->wf.protocol == FTX_PROTOCOL_FT4;
    int symbols = ft4 ? 105 : 79;
    if (ft4) ft4_encode(msg->payload,tones); else ft8_encode(msg->payload,tones);
    double energy=0, noise_sum=0; int used=0;
    int limit=wf->num_bins*wf->freq_osr;
    for(int k=ft4 ? 1 : 0;k<symbols-(ft4 ? 1 : 0);k++) {
        int block=cand->time_offset+k;
        if(block<0 || block>=wf->num_blocks) continue;
        int base=cand->freq_offset*wf->freq_osr+cand->freq_sub;
        int center=base+tones[k]*wf->freq_osr;
        if(center<2 || center+2>=limit) continue;
        float noise[160]; int n=0;
        for(int q=base-70;q<=base+84 && n<160;q++)
            if(q>=0 && q<limit && (q<base-5 || q>base+19))
                noise[n++]=power_at(wf,block,cand->time_sub,q);
        if(n<20) continue;
        qsort(noise,n,sizeof(float),compare_float);
        float floor=noise[n/2]/0.69314718f;
        float total=0;
        for(int q=center-2;q<=center+2;q++) total+=power_at(wf,block,cand->time_sub,q);
        energy+=total-5*floor; noise_sum+=floor; used++;
    }
    if(!used || energy<=0 || noise_sum<=0) return -50;
    float snr=10*log10f((float)(energy/noise_sum)*(1.0f/(mon->symbol_period*wf->freq_osr))/2500.0f);
    return (int)lroundf(fmaxf(-50,fminf(49,snr)));
}

static void decode(const monitor_t* mon)
{
    const ftx_waterfall_t* wf = &mon->wf;
    // Find top candidates by Costas sync score and localize them in time and frequency
    ftx_candidate_t candidate_list[kMax_candidates];
    int num_candidates = ftx_find_candidates(wf, kMax_candidates, candidate_list, kMin_score);

    // Hash table for decoded messages (to check for duplicates)
    int num_decoded = 0;
    ftx_message_t decoded[kMax_decoded_messages];
    ftx_message_t* decoded_hashtable[kMax_decoded_messages];

    // Initialize hash table pointers
    for (int i = 0; i < kMax_decoded_messages; ++i)
    {
        decoded_hashtable[i] = NULL;
    }

    // Go over candidates and attempt to decode messages
    for (int idx = 0; idx < num_candidates && num_decoded < kMax_decoded_messages; ++idx)
    {
        const ftx_candidate_t* cand = &candidate_list[idx];

        float freq_hz = (mon->min_bin + cand->freq_offset + (float)cand->freq_sub / wf->freq_osr) / mon->symbol_period;
        float time_sec = (cand->time_offset + (float)cand->time_sub / wf->time_osr) * mon->symbol_period;

#ifdef WATERFALL_USE_PHASE
        // int resynth_len = 12000 * 16;
        // float resynth_signal[resynth_len];
        // for (int pos = 0; pos < resynth_len; ++pos)
        // {
        //     resynth_signal[pos] = 0;
        // }
        // monitor_resynth(mon, cand, resynth_signal);
        // char resynth_path[80];
        // sprintf(resynth_path, "resynth_%04f_%02.1f.wav", freq_hz, time_sec);
        // save_wav(resynth_signal, resynth_len, 12000, resynth_path);
#endif

        ftx_message_t message;
        ftx_decode_status_t status;
        if (!ftx_decode_candidate(wf, cand, kLDPC_iterations, &message, &status))
        {
            if (status.ldpc_errors > 0)
            {
                LOG(LOG_DEBUG, "LDPC decode: %d errors\n", status.ldpc_errors);
            }
            else if (status.crc_calculated != status.crc_extracted)
            {
                LOG(LOG_DEBUG, "CRC mismatch!\n");
            }
            continue;
        }

        LOG(LOG_DEBUG, "Checking hash table for %4.1fs / %4.1fHz [%d]...\n", time_sec, freq_hz, cand->score);
        int idx_hash = message.hash % kMax_decoded_messages;
        bool found_empty_slot = false;
        bool found_duplicate = false;
        do
        {
            if (decoded_hashtable[idx_hash] == NULL)
            {
                LOG(LOG_DEBUG, "Found an empty slot\n");
                found_empty_slot = true;
            }
            else if ((decoded_hashtable[idx_hash]->hash == message.hash) && (0 == memcmp(decoded_hashtable[idx_hash]->payload, message.payload, sizeof(message.payload))))
            {
                LOG(LOG_DEBUG, "Found a duplicate!\n");
                found_duplicate = true;
            }
            else
            {
                LOG(LOG_DEBUG, "Hash table clash!\n");
                // Move on to check the next entry in hash table
                idx_hash = (idx_hash + 1) % kMax_decoded_messages;
            }
        } while (!found_empty_slot && !found_duplicate);

        if (found_empty_slot)
        {
            // Fill the empty hashtable slot
            memcpy(&decoded[idx_hash], &message, sizeof(message));
            decoded_hashtable[idx_hash] = &decoded[idx_hash];
            ++num_decoded;

            char text[FTX_MAX_MESSAGE_LENGTH];
            ftx_message_offsets_t offsets;
            ftx_message_rc_t unpack_status = ftx_message_decode(&message, &hash_if, text, &offsets);
            if (unpack_status != FTX_MESSAGE_RC_OK)
                continue;

            printf("%.2f\t%.1f\t%d\t%s\n", time_sec, freq_hz, estimate_snr(mon, cand, &message), text);

        }
    }
    LOG(LOG_INFO, "Decoded %d messages, callsign hashtable size %d\n", num_decoded, callsign_hashtable_size);
    hashtable_cleanup(10);
}


int main(int argc, char **argv)
{
    bool ft4 = argc == 2 && strcmp(argv[1], "FT4") == 0;
    if (argc != 1 && !ft4) {
        fprintf(stderr, "Read mono 12 kHz signed 16-bit little-endian PCM from stdin\n");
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
    monitor_config_t config = {
        .f_min = 100, .f_max = 3200, .sample_rate = 12000,
        .time_osr = 2, .freq_osr = 2, .protocol = ft4 ? FTX_PROTOCOL_FT4 : FTX_PROTOCOL_FT8
    };
    monitor_t monitor;
    hashtable_init();
    monitor_init(&monitor, &config);
    for (int offset = 0; offset + monitor.block_size <= count; offset += monitor.block_size)
        monitor_process(&monitor, signal + offset);
    decode(&monitor);
    monitor_free(&monitor);
    free(signal);
    return 0;
}
