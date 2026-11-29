/*
 * Ternary NN sequencer: 4 inputs -> 4 sign hidden units -> 4 scores -> argmax.
 * One ternary_mac term per cycle; 5 cycles per neuron (bias load + 4 terms),
 * 40 cycles per inference. Bit-exact with test/reflex_model.py:infer().
 *
 * Layer 2 reuses the same MAC with x = 1: a hidden unit of -1 is handled by
 * negating the weight code instead of the input.
 *
 * start: begin (or restart) an inference using the current register values.
 * valid: drops at start, rises when the new action is latched.
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

module nn_core (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire [31:0] x_flat,    // X[i]  at [8i+7:8i], unsigned
    input  wire [31:0] w1_flat,   // W1[j] at [8j+7:8j], 2-bit codes per input
    input  wire [31:0] b1_flat,   // B1[j], signed
    input  wire [31:0] w2_flat,   // W2[k], 2-bit codes per hidden unit
    input  wire [31:0] b2_flat,   // B2[k], signed 5-bit in bits [4:0] (upper bits ignored)
    output reg  [1:0]  action,
    output reg         valid,
    output reg         busy
);

  reg        layer;      // 0 = hidden layer, 1 = output layer
  reg  [1:0] n;          // neuron index
  reg  [2:0] t;          // 0 = load bias, 1..4 = term t-1
  reg  [11:0] acc;
  reg  [3:0] hidden;     // 1 = +1, 0 = -1
  reg  [11:0] best;      // best score so far (signed)
  reg  [1:0] best_idx;

  wire [1:0] term = t[1:0] - 2'd1;   // input / hidden index for t = 1..4

  // Bias for neuron n of the current layer, sign-extended to 12 bits.
  wire [7:0]  b1_8  = b1_flat[8*n +: 8];
  wire [4:0]  b2_5  = b2_flat[8*n +: 5];
  wire [11:0] bias  = layer ? {{7{b2_5[4]}}, b2_5} : {{4{b1_8[7]}}, b1_8};

  // Weight code for (neuron n, term), and the MAC's x input.
  wire [7:0] wrow   = layer ? w2_flat[8*n +: 8] : w1_flat[8*n +: 8];
  wire [1:0] wcode  = wrow[2*term +: 2];
  wire [1:0] wneg   = (wcode == 2'b01) ? 2'b11 :
                      (wcode == 2'b11) ? 2'b01 : 2'b00;
  wire [1:0] mac_w  = (layer && !hidden[term]) ? wneg : wcode;
  wire [7:0] mac_x  = layer ? 8'd1 : x_flat[8*term +: 8];

  wire [11:0] mac_out;
  ternary_mac u_mac (
      .acc_in (acc),
      .x      (mac_x),
      .w      (mac_w),
      .acc_out(mac_out)
  );

  // Final value of a neuron is mac_out on its last term (t == 4).
  wire better = (n == 2'd0) || ($signed(mac_out) > $signed(best));  // strict: ties keep lower index

  always @(posedge clk) begin
    if (!rst_n) begin
      busy     <= 1'b0;
      valid    <= 1'b0;
      action   <= 2'd0;
      layer    <= 1'b0;
      n        <= 2'd0;
      t        <= 3'd0;
      acc      <= 12'd0;
      hidden   <= 4'd0;
      best     <= 12'd0;
      best_idx <= 2'd0;
    end else if (start) begin
      busy  <= 1'b1;
      valid <= 1'b0;
      layer <= 1'b0;
      n     <= 2'd0;
      t     <= 3'd0;
    end else if (busy) begin
      if (t == 3'd0) begin
        acc <= bias;
        t   <= 3'd1;
      end else if (t != 3'd4) begin
        acc <= mac_out;
        t   <= t + 3'd1;
      end else begin
        // neuron n finished with value mac_out
        t <= 3'd0;
        n <= n + 2'd1;
        if (!layer) begin
          hidden[n] <= ~mac_out[11];          // acc >= 0  ->  +1
          if (n == 2'd3) layer <= 1'b1;
        end else begin
          if (better) begin
            best     <= mac_out;
            best_idx <= n;
          end
          if (n == 2'd3) begin
            action <= better ? n : best_idx;
            valid  <= 1'b1;
            busy   <= 1'b0;
          end
        end
      end
    end
  end

endmodule
