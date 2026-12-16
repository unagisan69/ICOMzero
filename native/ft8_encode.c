/* GFSK synthesis adapted from kgoba/ft8_lib, MIT, Kārlis Goba. */
#include "gfsk.h"
#include <ft8/encode.h>
#include <ft8/message.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
  if (argc < 3 || argc > 5)
    return 2;
  int ft4 = argc == 5 && strcmp(argv[4], "FT4") == 0;
  if (argc == 5 && !ft4)
    return 2;
  float frequency = strtof(argv[2], NULL);
  int rate = argc >= 4 ? atoi(argv[3]) : 48000;
  if (!(frequency >= 200 && frequency <= 2800) ||
      (rate != 12000 && rate != 48000))
    return 2;
  char to[14], de[14], extra[7], tail;
  if (strncmp(argv[1], "CQ POTA ", 8) == 0) {
    /* CQ plus its directed modifier is one standard FT8 callsign field. */
    strcpy(to, "CQ POTA");
    if (sscanf(argv[1] + 8, "%13s %6s %c", de, extra, &tail) != 2)
      return 2;
  } else if (sscanf(argv[1], "%13s %13s %6s %c", to, de, extra, &tail) != 3)
    return 2;
  ftx_message_t msg;
  if (ftx_message_encode_std(&msg, NULL, to, de, extra) != FTX_MESSAGE_RC_OK)
    return 3;
  uint8_t tones[105];
  int symbols = ft4 ? 105 : 79;
  float period = ft4 ? .048f : .160f;
  if (ft4)
    ft4_encode(msg.payload, tones);
  else
    ft8_encode(msg.payload, tones);
  int count = symbols * (int)(rate * period + .5f);
  float *wave = malloc(count * sizeof(float));
  int16_t *pcm = malloc(count * sizeof(int16_t));
  if (!wave || !pcm)
    return 1;
  synth_gfsk_iq(tones, symbols, frequency, ft4 ? 1.0f : 2.0f, period, rate,
                wave, NULL);
  for (int i = 0; i < count; i++)
    pcm[i] = (int16_t)lrintf(wave[i] * 6553);
  int ok = fwrite(pcm, sizeof(int16_t), count, stdout) == (size_t)count;
  free(wave);
  free(pcm);
  return ok ? 0 : 1;
}
