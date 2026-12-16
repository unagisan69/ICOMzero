/* Exercise bounded callsign caching and make receive-only hash fixtures.
 * This test executable never connects to a radio. */
#define main decoder_frontend_main
#include "../native/ft8_decode.c"
#undef main
#include <assert.h>

int main(int argc, char **argv) {
  if (argc == 3 && !strcmp(argv[1], "--table")) {
    char call[12], found[12];
    for (int i = 0; i < 700; i++) {
      snprintf(call, sizeof(call), "T%dABC", i);
      hashtable_add(call, (uint32_t)i);
    }
    assert(callsign_hashtable_size == CALLSIGN_HASHTABLE_SIZE);
    assert(!hashtable_lookup(FTX_CALLSIGN_HASH_22_BITS, 999999, found));
    cache_save(argv[2]);
    memset(callsign_hashtable, 0, sizeof(callsign_hashtable));
    callsign_hashtable_size = 0;
    cache_load(argv[2]);
    assert(callsign_hashtable_size == CALLSIGN_HASHTABLE_SIZE);
    assert(hashtable_lookup(FTX_CALLSIGN_HASH_22_BITS, 699, found));
    assert(!strcmp(found, "T699ABC"));
    hashtable_cleanup(0);
    assert(callsign_hashtable_size == 0);
    return 0;
  }
  if (argc != 2)
    return 2;
  ftx_message_t msg;
  assert(ftx_message_encode(&msg, &hash_if, argv[1]) == FTX_MESSAGE_RC_OK);
  uint8_t tones[79];
  ft8_encode(msg.payload, tones);
  float *wave = malloc(79 * 1920 * sizeof(float));
  int16_t *pcm = calloc(180000, sizeof(int16_t));
  synth_gfsk_iq(tones, 79, 1500, 2, .160, 12000, wave, NULL);
  for (int i = 0; i < 79 * 1920; i++)
    pcm[6000 + i] = (int16_t)lrintf(wave[i] * 6500);
  assert(fwrite(pcm, 2, 180000, stdout) == 180000);
  free(wave);
  free(pcm);
  return 0;
}
