"""Unit tests for src/spi_regs.v (C2)."""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

from spi_driver import SpiMaster

N_REGS = 30


def setter(sig):
    def f(v):
        sig.value = v
    return f


async def setup(dut, half=4):
    cocotb.start_soon(Clock(dut.clk, 100, unit="ns").start())
    dut.status.value = 0
    spi = SpiMaster(dut.clk, setter(dut.sclk), setter(dut.mosi), setter(dut.cs_n),
                    lambda: dut.miso.value, half=half)
    await spi.idle()
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)
    return spi


def flat_reg(dut, r):
    return (int(dut.regs_flat.value) >> (8 * r)) & 0xFF


class StrobeLog:
    def __init__(self, dut):
        self.events = []
        cocotb.start_soon(self._run(dut))

    async def _run(self, dut):
        while True:
            await RisingEdge(dut.clk)
            if dut.wr_stb.value == 1:
                self.events.append(int(dut.wr_addr.value))


@cocotb.test()
async def test_reset_zero(dut):
    spi = await setup(dut)
    for r in range(N_REGS):
        assert flat_reg(dut, r) == 0
        assert await spi.read(r) == 0


@cocotb.test()
async def test_write_readback_all(dut):
    spi = await setup(dut)
    rng = random.Random(1)
    vals = [rng.randint(0, 255) for _ in range(N_REGS)]
    vals[3], vals[4] = 0xFF, 0x80   # edge patterns
    for r, v in enumerate(vals):
        await spi.write(r, v)
    for r, v in enumerate(vals):
        assert flat_reg(dut, r) == v, f"reg {r:#x}"
        got = await spi.read(r)
        assert got == v, f"read {r:#x}: {got:#x} != {v:#x}"


@cocotb.test()
async def test_status_and_unmapped(dut):
    spi = await setup(dut)
    dut.status.value = 0xA5
    assert await spi.read(0x1E) == 0xA5
    assert await spi.read(0x1F) == 0x00
    assert await spi.read(0x3F) == 0x00
    before = [flat_reg(dut, r) for r in range(N_REGS)]
    await spi.write(0x1E, 0x55)   # read-only: ignored
    await spi.write(0x30, 0x55)   # unmapped: ignored
    assert [flat_reg(dut, r) for r in range(N_REGS)] == before
    assert await spi.read(0x1E) == 0xA5


@cocotb.test()
async def test_write_strobe(dut):
    spi = await setup(dut)
    log = StrobeLog(dut)
    await spi.write(0x03, 0x11)
    await spi.read(0x03)            # reads must not strobe
    await spi.write(0x1D, 0x01)
    assert log.events == [0x03, 0x1D]


@cocotb.test()
async def test_aborted_transaction(dut):
    spi = await setup(dut)
    log = StrobeLog(dut)
    await spi.write(0x05, 0x42)
    await spi.partial(0x05, 12)     # CS released after 12 bits: no write
    assert flat_reg(dut, 0x05) == 0x42
    await spi.write(0x05, 0x99)     # next full transaction still aligned
    assert flat_reg(dut, 0x05) == 0x99
    assert log.events == [0x05, 0x05]


@cocotb.test()
async def test_fastest_sclk(dut):
    """SCLK = clk/4 (half period of 2 clocks) is the documented limit."""
    spi = await setup(dut, half=2)
    for r, v in [(0, 0x3C), (0x1C, 0xC3), (0x1D, 0x81)]:
        await spi.write(r, v)
        assert await spi.read(r) == v
