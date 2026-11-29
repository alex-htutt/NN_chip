"""Bit-exact golden model of tt_um_alex_htutt_nn_reflex.

The RTL must match this model. Spec: NN_chip/notes/plan.md (Behaviour spec,
Register map). Stdlib only, so cocotb tests and plain unittest can import it.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

N_IN = 4
N_HID = 4
N_ACT = 4

# Register addresses
X_BASE = 0x00
W1_BASE = 0x04
B1_BASE = 0x08
W2_BASE = 0x0C
B2_BASE = 0x10
ACT_BASE = 0x14
THR = 0x1C
CTRL = 0x1D
STATUS = 0x1E
N_RW_REGS = 0x1E  # 0x00..0x1D are read/write

# CTRL bits
CTRL_NN_EN = 1 << 0
CTRL_MANUAL_SHIFT = 1
CTRL_SW_ESTOP = 1 << 3

PWM_PERIOD = 128  # 7-bit free-running counter

# Ternary weight codes
W_CODE = {0: 0b00, 1: 0b01, -1: 0b11}


def decode_w(code: int) -> int:
    """2-bit weight code -> {-1, 0, +1}. 0b10 decodes as 0."""
    code &= 0b11
    return {0b00: 0, 0b01: 1, 0b11: -1, 0b10: 0}[code]


def pack_w(weights: list[int]) -> int:
    """Pack up to 4 ternary weights into a byte: weight i at bits [2i+1:2i]."""
    assert len(weights) <= 4
    byte = 0
    for i, w in enumerate(weights):
        byte |= W_CODE[w] << (2 * i)
    return byte


def unpack_w(byte: int, n: int = 4) -> list[int]:
    return [decode_w(byte >> (2 * i)) for i in range(n)]


def s8(v: int) -> int:
    """Interpret a byte as signed 8-bit."""
    v &= 0xFF
    return v - 256 if v & 0x80 else v


def s5(v: int) -> int:
    """Interpret the low 5 bits of a byte as signed 5-bit (B2 registers)."""
    v &= 0x1F
    return v - 32 if v & 0x10 else v


def u8(v: int) -> int:
    """Signed or unsigned int -> byte."""
    return v & 0xFF


def act_byte(direction: int, mag4: int) -> int:
    """Action-table byte: bit 7 = direction, bits 6:3 = 4-bit magnitude."""
    assert direction in (0, 1) and 0 <= mag4 <= 15
    return (direction << 7) | (mag4 << 3)


def eff_mag(table_byte: int) -> int:
    """7-bit PWM magnitude from a table byte: {m, m[3:1]}, so 0->0 and 15->127."""
    m4 = (table_byte >> 3) & 0xF
    return (m4 << 3) | (m4 >> 1)


@dataclass
class Net:
    """Logical network/config; to_regs() produces the register image."""

    w1: list[list[int]]          # [N_HID][N_IN], ternary
    b1: list[int]                # [N_HID], -128..127
    w2: list[list[int]]          # [N_ACT][N_HID], ternary
    b2: list[int]                # [N_ACT], -16..15 (5-bit; register bits 7:5 ignored)
    act: list[tuple[int, int]]   # [N_ACT] of (L byte, R byte)
    thr: int = 0
    ctrl: int = CTRL_NN_EN
    x: list[int] = field(default_factory=lambda: [0] * N_IN)

    def to_regs(self) -> list[int]:
        regs = [0] * N_RW_REGS
        for i in range(N_IN):
            regs[X_BASE + i] = u8(self.x[i])
        for j in range(N_HID):
            regs[W1_BASE + j] = pack_w(self.w1[j])
            regs[B1_BASE + j] = u8(self.b1[j])
        for k in range(N_ACT):
            regs[W2_BASE + k] = pack_w(self.w2[k])
            regs[B2_BASE + k] = u8(self.b2[k])
            regs[ACT_BASE + 2 * k] = self.act[k][0]
            regs[ACT_BASE + 2 * k + 1] = self.act[k][1]
        regs[THR] = u8(self.thr)
        regs[CTRL] = u8(self.ctrl)
        return regs


@dataclass
class Inference:
    hidden_acc: list[int]
    hidden: list[int]   # 1 means +1, 0 means -1
    scores: list[int]
    action: int


def infer(regs: list[int]) -> Inference:
    """Run the network on the register image (features read from X0..X3)."""
    x = [regs[X_BASE + i] & 0xFF for i in range(N_IN)]
    hidden_acc, hidden = [], []
    for j in range(N_HID):
        w = unpack_w(regs[W1_BASE + j], N_IN)
        acc = s8(regs[B1_BASE + j]) + sum(w[i] * x[i] for i in range(N_IN))
        hidden_acc.append(acc)
        hidden.append(1 if acc >= 0 else 0)
    scores = []
    for k in range(N_ACT):
        w = unpack_w(regs[W2_BASE + k], N_HID)
        s = s5(regs[B2_BASE + k]) + sum(
            w[j] * (1 if hidden[j] else -1) for j in range(N_HID))
        scores.append(s)
    action = 0
    for k in range(1, N_ACT):
        if scores[k] > scores[action]:  # strict: ties keep the lower index
            action = k
    return Inference(hidden_acc, hidden, scores, action)


@dataclass
class Outputs:
    action: int
    trip: int
    mag_l: int   # effective magnitude after the safety override
    dir_l: int
    mag_r: int
    dir_r: int


def outputs(regs: list[int], nn_action: int, estop_pin: int = 0) -> Outputs:
    """Steady-state motor outputs given the last NN action."""
    ctrl = regs[CTRL]
    if ctrl & CTRL_NN_EN:
        action = nn_action
    else:
        action = (ctrl >> CTRL_MANUAL_SHIFT) & 0b11
    trip = int(bool(estop_pin) or bool(ctrl & CTRL_SW_ESTOP)
               or regs[X_BASE + 0] < regs[THR])
    l = regs[ACT_BASE + 2 * action]
    r = regs[ACT_BASE + 2 * action + 1]
    mag_l = 0 if trip else eff_mag(l)
    mag_r = 0 if trip else eff_mag(r)
    return Outputs(action, trip, mag_l, (l >> 7) & 1, mag_r, (r >> 7) & 1)


def status_byte(action: int, trip: int, valid: int) -> int:
    return (action & 0b11) | (trip << 2) | (valid << 3)


def pwm_high(cnt: int, mag: int) -> int:
    """PWM pin level for counter value cnt (0..127)."""
    return int(cnt < mag)


def random_net(rng: random.Random) -> Net:
    t = lambda: rng.choice((-1, 0, 1))
    return Net(
        w1=[[t() for _ in range(N_IN)] for _ in range(N_HID)],
        b1=[rng.randint(-128, 127) for _ in range(N_HID)],
        w2=[[t() for _ in range(N_HID)] for _ in range(N_ACT)],
        b2=[rng.randint(-16, 15) if rng.random() < 0.3 else rng.randint(-3, 3)
            for _ in range(N_ACT)],
        act=[(rng.randint(0, 255), rng.randint(0, 255)) for _ in range(N_ACT)],
        thr=rng.randint(0, 255) if rng.random() < 0.3 else 0,
        ctrl=CTRL_NN_EN,
        x=[rng.randint(0, 255) for _ in range(N_IN)],
    )
