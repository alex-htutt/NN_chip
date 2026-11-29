"""Unit tests for src/ternary_mac.v (C4a): every weight code x sampled acc/x values."""

import random

import cocotb
from cocotb.triggers import Timer

import reflex_model as m


def to12(v):
    return v & 0xFFF


def from12(v):
    v &= 0xFFF
    return v - 4096 if v & 0x800 else v


ACCS = [0, 1, -1, 1147, -1148, 2047 - 255, -2048 + 255, 100, -100]
XS = [0, 1, 127, 128, 200, 255]


async def check(dut, acc, x, w):
    dut.acc_in.value = to12(acc)
    dut.x.value = x
    dut.w.value = w
    await Timer(1, unit="ns")
    got = from12(int(dut.acc_out.value))
    want = acc + m.decode_w(w) * x
    assert got == want, f"acc={acc} x={x} w={w:02b}: got {got}, want {want}"


@cocotb.test()
async def test_corners(dut):
    for w in range(4):
        for acc in ACCS:
            for x in XS:
                await check(dut, acc, x, w)


@cocotb.test()
async def test_random(dut):
    rng = random.Random(7)
    for _ in range(2000):
        x = rng.randint(0, 255)
        acc = rng.randint(-2048 + 255, 2047 - 255)
        await check(dut, acc, x, rng.randint(0, 3))
