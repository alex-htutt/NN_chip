---
date: 2026-11-29
tags: [area/projects, type/project]
status: active
topic: "Tiny Tapeout SKY130 chip: ternary NN reflex + 2-channel motor PWM with hard safety override"
deadline: 2026-12-05
related: ["[[projects/synthset/_context_synthset]]", "[[projects/synthset/streetsim/_context_streetsim]]"]
---

# NN_chip — Plan (tapeout v1)

> **Draft, subject to change.** The macro plan is stable unless goals change. The micro plan (pins, register map, widths, build order) gets revised as area, timing, and test results come in. Change log at the bottom.

## Macro plan

**Goal.** Tape out, through NY Design on a Tiny Tapeout SKY130 (ChipFoundry) shuttle, a chip that drives two motors from a tiny on-chip neural network, with a hard-wired safety stop that overrides it. It is the streetsim hierarchy in silicon: NN = decision layer, action table = skills, PWM = actuators, safety override = interrupt.

**Why.** Learn digital silicon design end to end, get a working part back for personal robots, and get a hardware target for interrupt/reflex models trained on [[projects/synthset/streetsim/_context_streetsim|streetsim]] data. Weights and the action table load at runtime over SPI, so the network can be trained after tapeout, once streetsim data exists. Raw compute is not the point: the RP2040 on the demo board outperforms anything that fits in one tile.

**Constraints.**
- 1×1 tile (~167×108 µm) until NY Design confirms more. Storage (flip-flops) is the binding resource.
- Pins: 8 in, 8 out, 8 bidirectional, `clk`, `rst_n`. RP2040 on the TT demo board drives SPI and reads outputs.
- Target clock 10 MHz.
- Deadline Sat 2026-12-05 (confirm whether that is NY Design's cutoff or the shuttle's).
- Builder is new to Verilog. Middle path: Claude writes most RTL and all tests; the user reviews and writes `ternary_mac.v` against ready-made tests.

**Scope ladder** (ship the highest rung that fits and passes):
- **L0, must ship:** SPI register file, 2-channel PWM + direction, safety override, manually selected action.
- **L1:** NN inference selects the action.
- **L2, stretch:** quadrature encoder counter on `ui[4..5]`; action hysteresis.

**Area cut order if it does not fit:** narrow biases / action-table entries → 3 inputs instead of 4 → limit SPI readback → latches for weight registers → ask NY Design for 1×2.

**Milestones.**
- M1: golden model + SPI + PWM pass tests; first hardening gives real area.
- M2: NN core matches the golden model on ≥1000 random networks.
- M3: full top passes RTL and gate-level tests; GDS action green.
- M4: docs + submission.

## Micro plan

### Behaviour spec (the golden model is the reference)

**Network.** `N_IN=4` unsigned 8-bit features `X[i]` → `N_HID=4` hidden units → `N_ACT=4` action scores.
- Ternary weight encoding, 2 bits: `00`=0, `01`=+1, `11`=−1, `10`=0.
- Hidden: `acc_j = B1[j] + Σ_i w1[j][i]·X[i]` (B1 signed 8-bit; range −1148..1147, 12-bit signed). `h_j = (acc_j ≥ 0)`, meaning ±1.
- Scores: `s_k = B2[k] + Σ_j w2[k][j]·(h_j ? +1 : −1)` (B2 signed **5-bit**, register bits 4:0).
- Action = argmax `s_k`; ties go to the lowest index (by convention action 0 = STOP).
- Sequential: init with the bias, then one term per cycle → about 5 cycles per neuron, about 41 cycles per inference.

**Trigger.** Inference starts on a completed SPI write to `X3` (0x03) or `CTRL` (0x1D). The host writes X0..X3 in order. With SCLK ≤ clk/4, the next 16-bit transaction cannot finish within one inference, so features need no snapshot. `VALID` drops at the trigger and rises when the inference finishes.

**Action selection.** `CTRL.NN_EN=1` → last NN action (reset value 0). `NN_EN=0` → `CTRL.MANUAL_ACT`.

**Motor outputs.** Action `a` selects table bytes `L=ACT[2a]`, `R=ACT[2a+1]`: bit 7 = direction, bits 6:3 = 4-bit magnitude `m` (bits 2:0 ignored), expanded to `mag = {m, m[3:1]}` (0→0, 15→127). PWM: a free-running 7-bit counter; `PWM = (cnt < mag)`. 10 MHz / 128 ≈ 78 kHz; mag 127 → 99.2% duty.

**Safety.** `TRIP = ESTOP_pin | CTRL.SW_ESTOP | (X0 < THR)`. While tripped, both magnitudes are forced to 0. The ESTOP pin goes through a 2-FF synchronizer; PWM goes low within ≤4 clocks of ESTOP (≤400 ns at 10 MHz). This path is independent of the NN.

### Pins
| Pin | Signal |
|---|---|
| `ui[0]` | SCLK |
| `ui[1]` | MOSI |
| `ui[2]` | CS_N |
| `ui[3]` | ESTOP (active high) |
| `ui[4..5]` | ENC_A / ENC_B (L2, else unused) |
| `uo[0]` / `uo[1]` | PWM_L / DIR_L |
| `uo[2]` / `uo[3]` | PWM_R / DIR_R |
| `uo[4]` | TRIP |
| `uo[6:5]` | ACTION |
| `uo[7]` | VALID |
| `uio[0]` | MISO (only output-enabled bidir pin) |

### SPI protocol
Mode 0 (CPOL=0, CPHA=0), MSB first, sampled on the system clock (2-FF sync + edge detect; SCLK ≤ clk/4, ≤1 MHz recommended). Each transaction is 16 bits with CS_N low:
- Byte 0 = `{RW, 0, addr[5:0]}` (RW=1 read).
- Byte 1 = write data (committed on the 16th rising edge), or read data on MISO. MISO advances about 3 clocks after each rising SCLK edge, so it has a full SCLK period to settle. That makes reads work at clk/4; advancing on the falling edge failed at clk/4.
- CS_N high resets the bit counter. Writes to read-only or unmapped addresses are ignored.
- **Readback:** `spi_regs` parameter `READBACK`. The top uses `READBACK=0`, so only STATUS is readable and all other reads return 0. That removes the 30-way read mux and lets synthesis drop unused register bits. Set it to 1 on a 1×2 tile.

### Register map
| Addr | Name | Contents |
|---|---|---|
| 0x00–0x03 | X0–X3 | features, u8 (X0 = range; larger = farther) |
| 0x04–0x07 | W1[j] | hidden j weights, input i at bits [2i+1:2i] |
| 0x08–0x0B | B1[j] | signed 8-bit |
| 0x0C–0x0F | W2[k] | action k weights, hidden j at bits [2j+1:2j] |
| 0x10–0x13 | B2[k] | signed 5-bit in bits 4:0 |
| 0x14–0x1B | ACT | action a: 0x14+2a = L, 0x15+2a = R; bit7 dir, bits 6:3 magnitude |
| 0x1C | THR | safety threshold, u8 (trip if X0 < THR) |
| 0x1D | CTRL | bit0 NN_EN, bits 2:1 MANUAL_ACT, bit3 SW_ESTOP |
| 0x1E | STATUS (RO) | bits 1:0 action, bit2 trip, bit3 valid |

### Components (build order)
| # | Component | File(s) | Verified by | Depends on |
|---|---|---|---|---|
| C0 | Toolchain: OSS CAD Suite (iverilog, yosys) + cocotb 2.1 in WSL; GitHub Actions on the template | — | template test passes locally, GDS action green | — |
| C1 | Golden model: weight packing, register image, bit-exact inference, outputs | `test/reflex_model.py` | `test/test_reflex_model.py` (stdlib unittest) | — |
| C2 | SPI slave + register file | `src/spi_regs.v` | cocotb: write/read every address, read-only/unmapped behaviour | — |
| C3 | PWM + direction | `src/pwm.v` | cocotb: measured duty = mag/128 | — |
| C4a | Ternary MAC step (user-written) | `src/ternary_mac.v` | cocotb: exhaustive over weight codes × sampled inputs | — |
| C4 | NN sequencer + argmax | `src/nn_core.v` | cocotb: ≥1000 random nets/inputs vs C1 | C1, C4a |
| C5 | Safety (inline in top) + top `tt_um_alex_htutt_nn_reflex` | `src/project.v` | cocotb end-to-end over SPI: PWM, action, trip, ESTOP latency | C2–C4 |
| C6 | Harden: area, timing, gate-level sim | `info.yaml`, `test/Makefile` | GDS + GL test actions green | C5 |
| C7 | Docs + submission | `docs/info.md`, `info.yaml` pinout | TT docs page builds | C6 |

C1, C2, C3 and C4a are independent. Harden a partial top (C2+C3) early to get real area numbers before the NN is built. Module-level cocotb tests run from a separate `test/Makefile.unit`. `test/Makefile` stays the top-level suite that CI and the gate-level sim use.

### Schedule
| Day | Work |
|---|---|
| Sun 11-29 | C0, C1, C2, C3 |
| Mon 11-30 | Early harden; C4a (user); C4 |
| Tue 12-01 | C4 finish, C5 |
| Wed 12-02 | C6, fixes and cuts |
| Thu 12-03 | Buffer |
| Fri 12-04 | Docs, final checks |
| Sat 12-05 | Submit |

## Open questions
- Tile budget beyond 1×1 (asking NY Design directly).
- Exact submission cutoff: NY Design's vs the shuttle's.
- Whether the shuttle's toolchain or template version differs from this repo's template (yaml_version 6).
- The demo board's clock-generation range for 10 MHz (expected fine; confirm in TT docs).

## Status (2026-11-29)
- **Built and passing:** C1 model (18 tests), C2 SPI (6), C3 PWM (3), C4 NN core (3, including 1000 random nets), C5 top (6). C4 and C5 ran against a throwaway reference MAC kept outside the repo; `src/ternary_mac.v` is still a stub for the user.
- **Local toolchain:** WSL, OSS CAD Suite 2026-11-28 in `~/tools/oss-cad-suite`, make in `~/tools/bin`, sky130 hd liberty in `~/tools/pdk/hd_tt.lib`. Run: `export PATH=~/tools/bin:~/tools/oss-cad-suite/bin:$PATH; cd test && make`.
- **Area (yosys + abc, sky130_fd_sc_hd tt, flattened):**

  | Version | Cell area |
  |---|---|
  | First version, full readback | 17,262 µm² |
  | After the cuts above | 13,320 µm² |

  The 1×1 die is about 18,000 µm², so 13,320 µm² needs about 74% placement density (template default 60%; up to 80% reported working). The 200 enable-FFs of the register file are 6,006 µm². The next lever is latches (about −3,000 µm²) or a 1×2 tile.

## Change log
- 2026-11-29: area cuts. Readback limited to STATUS (`READBACK=0`), B2 narrowed to 5-bit, action-table magnitude narrowed to 4-bit, safety logic inlined in the top. MISO now advances after rising SCLK edges.
- 2026-11-29: first draft. Changes from the chat sketch: trigger is a write to X3/CTRL (dropped the RUN pin); 7-bit PWM counter; ESTOP latency ≤4 clocks because of the synchronizer.
