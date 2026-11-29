"""Unit tests for src/pwm.v (C3)."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

PERIOD = 128


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 100, unit="ns").start())
    dut.mag_l.value = 0
    dut.mag_r.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    dut.rst_n.value = 1


async def count_high(dut, cycles):
    hl = hr = 0
    for _ in range(cycles):
        await RisingEdge(dut.clk)
        hl += int(dut.pwm_l.value)
        hr += int(dut.pwm_r.value)
    return hl, hr


@cocotb.test()
async def test_duty(dut):
    await setup(dut)
    for ml, mr in [(0, 127), (1, 64), (40, 41), (127, 0), (100, 3)]:
        dut.mag_l.value = ml
        dut.mag_r.value = mr
        await ClockCycles(dut.clk, PERIOD)     # settle one full period
        hl, hr = await count_high(dut, 4 * PERIOD)
        assert (hl, hr) == (4 * ml, 4 * mr), f"mag {(ml, mr)} -> {(hl, hr)}"


@cocotb.test()
async def test_zero_is_always_low(dut):
    await setup(dut)
    hl, hr = await count_high(dut, 3 * PERIOD)
    assert (hl, hr) == (0, 0)


@cocotb.test()
async def test_drop_to_zero_fast(dut):
    """Changing mag to 0 forces the pin low within 2 clocks (safety path)."""
    await setup(dut)
    dut.mag_l.value = 127
    await ClockCycles(dut.clk, PERIOD + 5)
    assert dut.pwm_l.value == 1
    dut.mag_l.value = 0
    await ClockCycles(dut.clk, 2)
    for _ in range(PERIOD):
        await RisingEdge(dut.clk)
        assert dut.pwm_l.value == 0
