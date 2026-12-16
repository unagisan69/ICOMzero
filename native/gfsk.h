#ifndef ICOMZERO_GFSK_H
#define ICOMZERO_GFSK_H
#include <math.h>
#include <stdint.h>
/* Shared GFSK synthesis from kgoba/ft8_lib, MIT, Kārlis Goba. */
#define GFSK_CONST_K 5.336446f
static void gfsk_pulse(int n_spsym, float symbol_bt, float *pulse) {
  for (int i = 0; i < 3 * n_spsym; ++i) {
    float t = i / (float)n_spsym - 1.5f;
    float arg1 = GFSK_CONST_K * symbol_bt * (t + 0.5f);
    float arg2 = GFSK_CONST_K * symbol_bt * (t - 0.5f);
    pulse[i] = (erff(arg1) - erff(arg2)) / 2;
  }
}

/// Synthesize waveform data using GFSK phase shaping.
/// The output waveform will contain n_sym symbols.
/// @param[in] symbols Array of symbols (tones) (0-7 for FT8)
/// @param[in] n_sym Number of symbols in the symbol array
/// @param[in] f0 Audio frequency in Hertz for the symbol 0 (base frequency)
/// @param[in] symbol_bt Symbol smoothing filter bandwidth (2 for FT8, 1 for
/// FT4)
/// @param[in] symbol_period Symbol period (duration), seconds
/// @param[in] signal_rate Sample rate of synthesized signal, Hertz
/// @param[out] signal Output array of signal waveform samples (should have
/// space for n_sym*n_spsym samples)
///
static void synth_gfsk_iq(const uint8_t *symbols, int n_sym, float f0,
                          float symbol_bt, float symbol_period, int signal_rate,
                          float *signal, float *quadrature) {
  int n_spsym = (int)(0.5f + signal_rate * symbol_period); // Samples per symbol
  int n_wave = n_sym * n_spsym; // Number of output samples
  float hmod = 1.0f;

  // Compute the smoothed frequency waveform.
  // Length = (nsym+2)*n_spsym samples, first and last symbols extended
  float dphi_peak = 2 * M_PI * hmod / n_spsym;
  float dphi[n_wave + 2 * n_spsym];

  // Shift frequency up by f0
  for (int i = 0; i < n_wave + 2 * n_spsym; ++i) {
    dphi[i] = 2 * M_PI * f0 / signal_rate;
  }

  float pulse[3 * n_spsym];
  gfsk_pulse(n_spsym, symbol_bt, pulse);

  for (int i = 0; i < n_sym; ++i) {
    int ib = i * n_spsym;
    for (int j = 0; j < 3 * n_spsym; ++j) {
      dphi[j + ib] += dphi_peak * symbols[i] * pulse[j];
    }
  }

  // Add dummy symbols at beginning and end with tone values equal to 1st and
  // last symbol, respectively
  for (int j = 0; j < 2 * n_spsym; ++j) {
    dphi[j] += dphi_peak * pulse[j + n_spsym] * symbols[0];
    dphi[j + n_sym * n_spsym] += dphi_peak * pulse[j] * symbols[n_sym - 1];
  }

  // Calculate and insert the audio waveform
  float phi = 0;
  for (int k = 0; k < n_wave; ++k) { // Don't include dummy symbols
    signal[k] = sinf(phi);
    if (quadrature)
      quadrature[k] = cosf(phi);
    phi = fmodf(phi + dphi[k + n_spsym], 2 * M_PI);
  }

  // Apply envelope shaping to the first and last symbols
  int n_ramp = n_spsym / 8;
  for (int i = 0; i < n_ramp; ++i) {
    float env = (1 - cosf(2 * M_PI * i / (2 * n_ramp))) / 2;
    signal[i] *= env;
    signal[n_wave - 1 - i] *= env;
    if (quadrature) {
      quadrature[i] *= env;
      quadrature[n_wave - 1 - i] *= env;
    }
  }
}

#endif
