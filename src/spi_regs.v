/*
 * SPI slave (mode 0, MSB first) + register file.
 * SPI pins are sampled on the system clock: 2-FF synchronizers, then edge detect.
 * SCLK must be <= clk/4.
 *
 * Transaction (CS_N low, 16 bits):
 *   byte 0 = {RW, 0, addr[5:0]}   RW=1 -> read
 *   byte 1 = write data (committed on the 16th rising SCLK edge)
 *            or read data on MISO. MISO advances ~3 clocks after each rising
 *            SCLK edge (after the master has sampled), so it has a full SCLK
 *            period to settle; this is what makes reads work at clk/4.
 *
 * Spec: notes/plan.md (SPI protocol, Register map).
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

module spi_regs #(
    parameter N_REGS   = 30,         // write registers 0x00..N_REGS-1
    parameter READBACK = 1           // 1: registers readable; 0: only STATUS (saves area)
) (
    input  wire                  clk,
    input  wire                  rst_n,
    input  wire                  sclk,
    input  wire                  mosi,
    input  wire                  cs_n,
    output wire                  miso,
    input  wire [7:0]            status,      // read-only register at STATUS_ADDR
    output wire [8*N_REGS-1:0]   regs_flat,   // register r at bits [8r+7:8r]
    output reg                   wr_stb,      // 1-cycle pulse after a write commits
    output reg  [5:0]            wr_addr      // address of that write
);

  localparam [5:0] STATUS_ADDR = 6'h1E;

  // ---- synchronizers + edge detect ----
  reg [2:0] sclk_s;   // [0],[1] = sync, [2] = previous, for edge detect
  reg [1:0] mosi_s;
  reg [1:0] cs_s;

  always @(posedge clk) begin
    if (!rst_n) begin
      sclk_s <= 3'b000;
      mosi_s <= 2'b00;
      cs_s   <= 2'b11;
    end else begin
      sclk_s <= {sclk_s[1:0], sclk};
      mosi_s <= {mosi_s[0], mosi};
      cs_s   <= {cs_s[0], cs_n};
    end
  end

  wire sclk_rise = (sclk_s[2:1] == 2'b01);
  wire mosi_b    = mosi_s[1];
  wire selected  = ~cs_s[1];

  // ---- register file ----
  reg [7:0] regs [0:N_REGS-1];

  genvar g;
  generate
    for (g = 0; g < N_REGS; g = g + 1) begin : flat
      assign regs_flat[8*g +: 8] = regs[g];
    end
  endgenerate

  // ---- shift logic ----
  reg [3:0] bit_cnt;     // rising edges seen in this transaction (wraps at 16)
  reg [6:0] shift_in;    // last 7 bits received
  reg       rw;
  reg [5:0] addr;
  reg [7:0] shift_out;

  wire [7:0] byte_in = {shift_in, mosi_b};   // full byte at the 8th / 16th rise

  // Read mux, indexed by the address byte as it completes (8th rising edge).
  wire [5:0] rd_addr = byte_in[5:0];
  reg  [7:0] read_val;
  always @(*) begin
    if (READBACK && rd_addr < N_REGS)
      read_val = regs[rd_addr];
    else if (rd_addr == STATUS_ADDR)
      read_val = status;
    else
      read_val = 8'h00;
  end

  integer r;
  always @(posedge clk) begin
    wr_stb <= 1'b0;
    if (!rst_n) begin
      bit_cnt   <= 4'd0;
      shift_in  <= 7'd0;
      rw        <= 1'b0;
      addr      <= 6'd0;
      shift_out <= 8'd0;
      wr_addr   <= 6'd0;
      for (r = 0; r < N_REGS; r = r + 1) regs[r] <= 8'h00;
    end else if (!selected) begin
      bit_cnt   <= 4'd0;
      shift_out <= 8'd0;
    end else begin
      if (sclk_rise) begin
        shift_in <= byte_in[6:0];
        bit_cnt  <= bit_cnt + 4'd1;
        if (bit_cnt == 4'd7) begin
          rw        <= byte_in[7];
          addr      <= byte_in[5:0];
          shift_out <= byte_in[7] ? read_val : 8'h00;
        end else begin
          shift_out <= {shift_out[6:0], 1'b0};
        end
        if (bit_cnt == 4'd15 && !rw) begin
          if (addr < N_REGS) regs[addr] <= byte_in;
          wr_stb  <= 1'b1;
          wr_addr <= addr;
        end
      end
    end
  end

  assign miso = shift_out[7];

endmodule
