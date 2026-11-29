/*
 * tt_um_alex_htutt_nn_reflex: ternary-NN reflex driving 2-channel motor PWM,
 * with a hard safety override that bypasses the NN.
 * Spec: notes/plan.md.
 *
 * Copyright (c) 2026 alex-htutt
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

module tt_um_alex_htutt_nn_reflex (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  localparam N_REGS = 30;

  // ---- pins ----
  wire sclk  = ui_in[0];
  wire mosi  = ui_in[1];
  wire cs_n  = ui_in[2];
  wire estop = ui_in[3];

  // ---- SPI register file ----
  wire [8*N_REGS-1:0] regs;
  wire                wr_stb;
  wire [5:0]          wr_addr;
  wire                miso;
  wire [7:0]          status;

  spi_regs #(.N_REGS(N_REGS), .READBACK(0)) u_spi (
      .clk(clk), .rst_n(rst_n),
      .sclk(sclk), .mosi(mosi), .cs_n(cs_n), .miso(miso),
      .status(status), .regs_flat(regs),
      .wr_stb(wr_stb), .wr_addr(wr_addr)
  );

  // Register fields (addresses: notes/plan.md register map)
  wire [7:0]  x0      = regs[8*8'h00 +: 8];
  wire [63:0] act_tab = regs[8*8'h14 +: 64];
  wire [7:0]  thr     = regs[8*8'h1C +: 8];
  wire [7:0]  ctrl    = regs[8*8'h1D +: 8];
  wire        nn_en      = ctrl[0];
  wire [1:0]  manual_act = ctrl[2:1];
  wire        sw_estop   = ctrl[3];

  // ---- NN: starts on a write to X3 (0x03) or CTRL (0x1D) ----
  wire start = wr_stb && (wr_addr == 6'h03 || wr_addr == 6'h1D);
  wire [1:0] nn_action;
  wire       nn_valid;
  wire       nn_busy;

  nn_core u_nn (
      .clk(clk), .rst_n(rst_n), .start(start),
      .x_flat (regs[8*8'h00 +: 32]),
      .w1_flat(regs[8*8'h04 +: 32]),
      .b1_flat(regs[8*8'h08 +: 32]),
      .w2_flat(regs[8*8'h0C +: 32]),
      .b2_flat(regs[8*8'h10 +: 32]),
      .action(nn_action), .valid(nn_valid), .busy(nn_busy)
  );

  // ---- safety override (independent of the NN) ----
  reg [1:0] estop_s;
  always @(posedge clk) begin
    if (!rst_n) estop_s <= 2'b00;
    else        estop_s <= {estop_s[0], estop};
  end
  wire trip = estop_s[1] | sw_estop | (x0 < thr);

  // ---- action -> motor command ----
  wire [1:0] action = nn_en ? nn_action : manual_act;
  wire [7:0] cmd_l  = act_tab[16*action +: 8];
  wire [7:0] cmd_r  = act_tab[16*action + 8 +: 8];
  // Table entry: bit 7 = direction, bits 6:3 = 4-bit magnitude (bits 2:0 ignored),
  // expanded to 7 bits as {m, m[3:1]} so 0 -> 0 and 15 -> 127 (full duty range).
  wire [3:0] m4_l   = cmd_l[6:3];
  wire [3:0] m4_r   = cmd_r[6:3];
  wire [6:0] mag_l  = trip ? 7'd0 : {m4_l, m4_l[3:1]};
  wire [6:0] mag_r  = trip ? 7'd0 : {m4_r, m4_r[3:1]};

  wire pwm_l, pwm_r;
  pwm u_pwm (
      .clk(clk), .rst_n(rst_n),
      .mag_l(mag_l), .mag_r(mag_r),
      .pwm_l(pwm_l), .pwm_r(pwm_r)
  );

  // Register the remaining outputs so they change in step with the PWM pins.
  reg dir_l_q, dir_r_q, trip_q;
  reg [1:0] action_q;
  always @(posedge clk) begin
    if (!rst_n) begin
      dir_l_q  <= 1'b0;
      dir_r_q  <= 1'b0;
      trip_q   <= 1'b0;
      action_q <= 2'd0;
    end else begin
      dir_l_q  <= cmd_l[7];
      dir_r_q  <= cmd_r[7];
      trip_q   <= trip;
      action_q <= action;
    end
  end

  assign status  = {4'b0000, nn_valid, trip, action};
  assign uo_out  = {nn_valid, action_q, trip_q, dir_r_q, pwm_r, dir_l_q, pwm_l};
  assign uio_out = {7'b0000000, miso};
  assign uio_oe  = 8'b00000001;

  // List all unused inputs to prevent warnings
  wire _unused = &{ena, ui_in[7:4], uio_in, nn_busy, 1'b0};

endmodule
