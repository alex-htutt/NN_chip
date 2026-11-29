/*
 * Two-channel PWM with a shared free-running 7-bit counter.
 * pwm_x is high while cnt < mag_x, so duty = mag/128 (mag 0 = always low).
 * Outputs are registered so the pins never glitch.
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

module pwm (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [6:0] mag_l,
    input  wire [6:0] mag_r,
    output reg        pwm_l,
    output reg        pwm_r
);

  reg [6:0] cnt;

  always @(posedge clk) begin
    if (!rst_n) begin
      cnt   <= 7'd0;
      pwm_l <= 1'b0;
      pwm_r <= 1'b0;
    end else begin
      cnt   <= cnt + 7'd1;
      pwm_l <= (cnt < mag_l);
      pwm_r <= (cnt < mag_r);
    end
  end

endmodule
