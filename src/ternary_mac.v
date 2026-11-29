/*
 * Ternary multiply-accumulate step (C4a, yours to write).
 *
 * One term of a neuron's sum:  acc_out = acc_in + w * x,  with w in {-1, 0, +1}.
 * Because w is ternary there is no multiplier: add x, subtract x, or pass acc_in.
 *
 * Weight code (2 bits):  2'b01 -> +1   2'b11 -> -1   2'b00 or 2'b10 -> 0
 * acc is 12-bit two's complement; x is an unsigned byte (0..255).
 * Never overflows for our network: |acc| <= 1148 < 2048.
 *
 * Purely combinational: no clock, no registers. The sequencer in nn_core.v
 * calls it once per cycle.
 *
 * Verify:  cd test && make -f Makefile.unit TOP=ternary_mac
 *
 * Hints:
 *   - x is unsigned 8-bit; acc is 12-bit. Zero-extend x to 12 bits first:
 *     {4'b0000, x}. (Sign-extending would turn x=200 into a negative number.)
 *   - A `case (w)` inside `always @(*)`, or a nested ?: on an `assign`, both work.
 *   - Give the 2'b10 code an explicit branch (or a default) so nothing is left
 *     undriven; an incomplete combinational case infers a latch.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

module ternary_mac (
    input  wire [11:0] acc_in,
    input  wire [7:0]  x,
    input  wire [1:0]  w,
    output wire [11:0] acc_out
);

  // TODO: replace this line with the real add / subtract / pass logic.
  assign acc_out = acc_in;

endmodule
