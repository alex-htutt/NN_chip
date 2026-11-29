# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0
"""Top-level tests for tt_um_alex_htutt_nn_reflex (C5). CI runs these on RTL
and on the gate-level netlist (GATES=yes, where the random sweep is shortened)."""

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

import reflex_model as m
from spi_driver import SpiMaster

GL = os.environ.get("GATES") == "yes"
PERIOD = m.PWM_PERIOD

SCLK, MOSI, CS_N, ESTOP = 0, 1, 2, 3
PWM_L, DIR_L, PWM_R, DIR_R, TRIP, VALID = 0, 1, 2, 3, 4, 7


class Pins:
    """Shadow of ui_in so individual bits can be driven."""

    def __init__(self, dut):
        self.dut = dut
        self.ui = 0

    def set_bit(self, bit, v):
        self.ui = (self.ui & ~(1 << bit)) | ((v & 1) << bit)
        self.dut.ui_in.value = self.ui

    def setter(self, bit):
        return lambda v: self.set_bit(bit, v)


def uo(dut):
    return int(dut.uo_out.value)


def bit(v, b):
    return (v >> b) & 1


def out_action(dut):
    return (uo(dut) >> 5) & 0b11


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 100, unit="ns").start())   # 10 MHz
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    pins = Pins(dut)
    pins.set_bit(CS_N, 1)
    spi = SpiMaster(dut.clk, pins.setter(SCLK), pins.setter(MOSI), pins.setter(CS_N),
                    lambda: int(dut.uio_out.value) & 1, half=4)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)
    return spi, pins


async def load(spi, regs, skip_ctrl=False):
    """Write config registers (everything except features and CTRL), then CTRL."""
    for a in range(m.W1_BASE, m.CTRL):
        await spi.write(a, regs[a])
    if not skip_ctrl:
        await spi.write(m.CTRL, regs[m.CTRL])


async def set_features(spi, x):
    for i, v in enumerate(x):
        await spi.write(m.X_BASE + i, v)   # write to X3 starts inference


async def wait_valid(dut, max_cycles=200):
    for _ in range(max_cycles):
        await RisingEdge(dut.clk)
        if bit(uo(dut), VALID):
            await ClockCycles(dut.clk, 2)   # let registered outputs catch up
            return
    raise AssertionError("VALID never rose")


async def measure_duty(dut, periods=2):
    await ClockCycles(dut.clk, PERIOD)
    hl = hr = 0
    for _ in range(periods * PERIOD):
        await RisingEdge(dut.clk)
        v = uo(dut)
        hl += bit(v, PWM_L)
        hr += bit(v, PWM_R)
    return hl // periods, hr // periods


def table_net(**kw):
    z = [[0] * 4 for _ in range(4)]
    base = dict(w1=[r[:] for r in z], b1=[0] * 4, w2=[r[:] for r in z], b2=[0] * 4,
                act=[(m.act_byte(0, 0), m.act_byte(0, 0)),
                     (m.act_byte(0, 4), m.act_byte(0, 4)),
                     (m.act_byte(1, 12), m.act_byte(0, 11)),
                     (m.act_byte(1, 8), m.act_byte(1, 2))])
    base.update(kw)
    return m.Net(**base)


@cocotb.test()
async def test_reset_state(dut):
    spi, _ = await setup(dut)
    v = uo(dut)
    assert bit(v, PWM_L) == bit(v, PWM_R) == 0
    assert bit(v, VALID) == 0
    assert int(dut.uio_oe.value) == 0b00000001
    assert await spi.read(m.STATUS) == m.status_byte(0, 0, 0)


@cocotb.test()
async def test_manual_mode(dut):
    spi, _ = await setup(dut)
    for a in range(4):
        net = table_net(ctrl=a << m.CTRL_MANUAL_SHIFT)
        regs = net.to_regs()
        await load(spi, regs)
        want = m.outputs(regs, nn_action=0)
        dl, dr = await measure_duty(dut)
        v = uo(dut)
        assert out_action(dut) == a
        assert (dl, bit(v, DIR_L), dr, bit(v, DIR_R)) == \
            (want.mag_l, want.dir_l, want.mag_r, want.dir_r), f"action {a}"


@cocotb.test()
async def test_nn_random_vs_model(dut):
    spi, _ = await setup(dut)
    rng = random.Random(11)
    n_nets, n_inputs = (3, 3) if GL else (25, 8)
    for i in range(n_nets):
        net = m.random_net(rng)
        net.thr = 0
        regs = net.to_regs()
        await load(spi, regs)
        for _ in range(n_inputs):
            x = [rng.randint(0, 255) for _ in range(4)]
            for k, v in enumerate(x):
                regs[m.X_BASE + k] = v
            await set_features(spi, x)
            await wait_valid(dut)
            want = m.infer(regs).action
            assert out_action(dut) == want, f"net {i} x={x}"
            assert await spi.read(m.STATUS) == m.status_byte(want, 0, 1)


@cocotb.test()
async def test_nn_drives_pwm(dut):
    spi, _ = await setup(dut)
    # hidden0 = x1 - x0 (>=0 when the obstacle is "closer" on the x1 side);
    # action 2 if hidden0 is +1, else action 1.
    net = table_net(w1=[[-1, 1, 0, 0], [0] * 4, [0] * 4, [0] * 4], b1=[0, 0, 0, 0],
                    w2=[[0] * 4, [-1, 0, 0, 0], [1, 0, 0, 0], [0] * 4], b2=[-5, 0, 0, -5],
                    ctrl=m.CTRL_NN_EN)
    regs = net.to_regs()
    await load(spi, regs)
    for x, want_a in [([10, 200, 0, 0], 2), ([200, 10, 0, 0], 1)]:
        await set_features(spi, x)
        await wait_valid(dut)
        assert out_action(dut) == want_a
        dl, dr = await measure_duty(dut)
        tab = net.act[want_a]
        assert (dl, dr) == (m.eff_mag(tab[0]), m.eff_mag(tab[1]))


@cocotb.test()
async def test_estop_pin_latency(dut):
    spi, pins = await setup(dut)
    regs = table_net(ctrl=3 << m.CTRL_MANUAL_SHIFT).to_regs()   # manual action 3
    regs[m.ACT_BASE + 6] = m.act_byte(1, 15)
    regs[m.ACT_BASE + 7] = m.act_byte(0, 15)
    await load(spi, regs)
    await ClockCycles(dut.clk, PERIOD + 4)
    assert bit(uo(dut), PWM_L) == 1 and bit(uo(dut), PWM_R) == 1
    pins.set_bit(ESTOP, 1)
    lat = None
    for c in range(1, 10):
        await RisingEdge(dut.clk)
        v = uo(dut)
        if bit(v, PWM_L) == 0 and bit(v, PWM_R) == 0 and bit(v, TRIP) == 1:
            lat = c
            break
    assert lat is not None and lat <= 4, f"ESTOP latency {lat} clocks"
    dut._log.info(f"ESTOP -> PWM low in {lat} clocks")
    assert (await measure_duty(dut)) == (0, 0)
    assert bit(uo(dut), DIR_L) == 1           # direction is not touched
    pins.set_bit(ESTOP, 0)
    assert (await measure_duty(dut)) == (127, 127)


@cocotb.test()
async def test_range_and_sw_trip(dut):
    spi, _ = await setup(dut)
    net = table_net(ctrl=2 << m.CTRL_MANUAL_SHIFT, thr=50)
    regs = net.to_regs()
    await load(spi, regs)
    await spi.write(m.X_BASE, 49)                       # too close: trip
    assert (await measure_duty(dut)) == (0, 0)
    assert bit(uo(dut), TRIP) == 1
    assert await spi.read(m.STATUS) & 0b100
    await spi.write(m.X_BASE, 50)                       # at threshold: clear
    regs[m.X_BASE] = 50
    want = m.outputs(regs, nn_action=0)                 # manual action 2, X0 = 50
    assert (await measure_duty(dut)) == (want.mag_l, want.mag_r)
    assert want.mag_l > 0 and want.mag_r > 0
    await spi.write(m.CTRL, (2 << m.CTRL_MANUAL_SHIFT) | m.CTRL_SW_ESTOP)
    assert (await measure_duty(dut)) == (0, 0)
