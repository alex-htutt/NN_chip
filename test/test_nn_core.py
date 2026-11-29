"""Unit tests for src/nn_core.v (C4): random networks vs the golden model."""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

import reflex_model as m


def pack32(regs, base):
    return sum(regs[base + i] << (8 * i) for i in range(4))


async def setup(dut):
    cocotb.start_soon(Clock(dut.clk, 100, unit="ns").start())
    dut.start.value = 0
    for s in ("x_flat", "w1_flat", "b1_flat", "w2_flat", "b2_flat"):
        getattr(dut, s).value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 1)


def load(dut, regs):
    dut.x_flat.value = pack32(regs, m.X_BASE)
    dut.w1_flat.value = pack32(regs, m.W1_BASE)
    dut.b1_flat.value = pack32(regs, m.B1_BASE)
    dut.w2_flat.value = pack32(regs, m.W2_BASE)
    dut.b2_flat.value = pack32(regs, m.B2_BASE)


async def run(dut, max_cycles=60):
    dut.start.value = 1
    await RisingEdge(dut.clk)
    dut.start.value = 0
    await RisingEdge(dut.clk)
    assert dut.valid.value == 0 and dut.busy.value == 1
    for c in range(max_cycles):
        await RisingEdge(dut.clk)
        if dut.valid.value == 1:
            return int(dut.action.value), c
    raise AssertionError("inference did not finish")


@cocotb.test()
async def test_hand_example(dut):
    await setup(dut)
    net = m.Net(w1=[[1, -1, 0, 0], [-1, 0, 0, 0], [0] * 4, [0] * 4], b1=[-10, 50, -1, 0],
                w2=[[0] * 4, [1, 0, 0, 0], [0, 1, 0, 0], [-1, -1, 0, 0]], b2=[0] * 4,
                act=[(0, 0)] * 4, x=[100, 20, 0, 0])
    regs = net.to_regs()
    load(dut, regs)
    action, cycles = await run(dut)
    assert action == m.infer(regs).action == 1
    dut._log.info(f"inference latency ~{cycles + 2} cycles")


@cocotb.test()
async def test_random_vs_model(dut):
    await setup(dut)
    rng = random.Random(42)
    hits = [0] * 4
    for i in range(1000):
        regs = m.random_net(rng).to_regs()
        load(dut, regs)
        want = m.infer(regs)
        got, _ = await run(dut)
        assert got == want.action, f"net {i}: got {got}, want {want}"
        hits[got] += 1
    dut._log.info(f"action histogram {hits}")
    assert all(hits), "random nets should exercise every action"


@cocotb.test()
async def test_restart_mid_inference(dut):
    await setup(dut)
    rng = random.Random(3)
    a = m.random_net(rng).to_regs()
    load(dut, a)
    dut.start.value = 1
    await RisingEdge(dut.clk)
    dut.start.value = 0
    await ClockCycles(dut.clk, 17)          # partway through layer 1
    b = m.random_net(rng).to_regs()
    load(dut, b)
    got, _ = await run(dut)
    assert got == m.infer(b).action
