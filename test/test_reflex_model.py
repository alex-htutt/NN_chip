"""Unit tests for the golden model. Run: python -m unittest test_reflex_model (from test/)."""

import random
import unittest

import reflex_model as m


class TestWeights(unittest.TestCase):
    def test_pack_roundtrip(self):
        rng = random.Random(0)
        for _ in range(200):
            w = [rng.choice((-1, 0, 1)) for _ in range(4)]
            self.assertEqual(m.unpack_w(m.pack_w(w)), w)

    def test_code_10_is_zero(self):
        self.assertEqual(m.decode_w(0b10), 0)
        self.assertEqual(m.unpack_w(0b10101010), [0, 0, 0, 0])

    def test_bit_positions(self):
        self.assertEqual(m.pack_w([1, 0, 0, 0]), 0b00000001)
        self.assertEqual(m.pack_w([0, 0, 0, -1]), 0b11000000)

    def test_s8(self):
        self.assertEqual(m.s8(0x80), -128)
        self.assertEqual(m.s8(0x7F), 127)
        self.assertEqual(m.s8(m.u8(-5)), -5)


def simple_net(**kw):
    z = [[0] * 4 for _ in range(4)]
    base = dict(w1=[r[:] for r in z], b1=[0] * 4, w2=[r[:] for r in z], b2=[0] * 4,
                act=[(0, 0)] * 4)
    base.update(kw)
    return m.Net(**base)


class TestInfer(unittest.TestCase):
    def test_hand_example(self):
        # hidden0 = x0 - x1 - 10 ; hidden1 = -x0 + 50 ; others = bias only
        net = simple_net(
            w1=[[1, -1, 0, 0], [-1, 0, 0, 0], [0] * 4, [0] * 4],
            b1=[-10, 50, -1, 0],
            w2=[[0] * 4, [1, 0, 0, 0], [0, 1, 0, 0], [-1, -1, 0, 0]],
            b2=[0, 0, 0, 0],
            x=[100, 20, 0, 0])
        r = m.infer(net.to_regs())
        self.assertEqual(r.hidden_acc, [70, -50, -1, 0])
        self.assertEqual(r.hidden, [1, 0, 0, 1])
        self.assertEqual(r.scores, [0, 1, -1, 0])
        self.assertEqual(r.action, 1)

    def test_ties_pick_lowest(self):
        net = simple_net(b2=[5, 5, 5, 5])
        self.assertEqual(m.infer(net.to_regs()).action, 0)
        net = simple_net(b2=[1, 7, 7, 3])
        self.assertEqual(m.infer(net.to_regs()).action, 1)

    def test_acc_range_fits_12_bits(self):
        net = simple_net(w1=[[1] * 4, [-1] * 4, [0] * 4, [0] * 4], b1=[127, -128, 0, 0],
                         x=[255] * 4)
        acc = m.infer(net.to_regs()).hidden_acc
        self.assertEqual(acc[:2], [1147, -1148])
        for a in acc:
            self.assertTrue(-2048 <= a <= 2047)

    def test_b2_extremes(self):
        net = simple_net(b2=[-16, -16, -15, -16])
        self.assertEqual(m.infer(net.to_regs()).action, 2)
        net = simple_net(b2=[15, 14, 15, -16])
        self.assertEqual(m.infer(net.to_regs()).scores, [15, 14, 15, -16])

    def test_b2_upper_bits_ignored(self):
        regs = simple_net(b2=[0, 0, 0, 0]).to_regs()
        regs[m.B2_BASE + 1] = 0xE1   # low 5 bits = +1
        self.assertEqual(m.infer(regs).scores[1], 1)


class TestOutputs(unittest.TestCase):
    def setUp(self):
        self.net = simple_net(act=[(0x00, 0x00), (m.act_byte(1, 5), m.act_byte(0, 6)),
                                   (0x7F, 0xFF), (0x80, 0x07)])

    def test_nn_action_selects_table(self):
        o = m.outputs(self.net.to_regs(), nn_action=1)
        self.assertEqual((o.action, o.trip, o.mag_l, o.dir_l, o.mag_r, o.dir_r),
                         (1, 0, 42, 1, 51, 0))

    def test_eff_mag(self):
        self.assertEqual([m.eff_mag(m.act_byte(0, v)) for v in (0, 1, 8, 15)],
                         [0, 8, 68, 127])
        self.assertEqual(m.eff_mag(0x07), 0)       # bits 2:0 ignored
        self.assertEqual(m.outputs(self.net.to_regs(), 3).mag_r, 0)

    def test_manual_action(self):
        self.net.ctrl = 2 << m.CTRL_MANUAL_SHIFT  # NN_EN=0, manual=2
        o = m.outputs(self.net.to_regs(), nn_action=1)
        self.assertEqual((o.action, o.mag_l, o.mag_r, o.dir_r), (2, 127, 127, 1))

    def test_estop_pin_and_sw(self):
        for kw in ({"estop_pin": 1}, {}):
            if not kw:
                self.net.ctrl = m.CTRL_NN_EN | m.CTRL_SW_ESTOP
            o = m.outputs(self.net.to_regs(), nn_action=1, **kw)
            self.assertEqual((o.trip, o.mag_l, o.mag_r), (1, 0, 0))
            self.assertEqual((o.dir_l, o.dir_r), (1, 0))  # direction unaffected

    def test_range_threshold(self):
        self.net.thr = 50
        self.net.x = [49, 0, 0, 0]
        self.assertEqual(m.outputs(self.net.to_regs(), 1).trip, 1)
        self.net.x = [50, 0, 0, 0]
        self.assertEqual(m.outputs(self.net.to_regs(), 1).trip, 0)

    def test_thr_zero_never_trips(self):
        self.assertEqual(m.outputs(self.net.to_regs(), 1).trip, 0)

    def test_pwm(self):
        self.assertEqual(sum(m.pwm_high(c, 0) for c in range(128)), 0)
        self.assertEqual(sum(m.pwm_high(c, 40) for c in range(128)), 40)
        self.assertEqual(sum(m.pwm_high(c, 127) for c in range(128)), 127)


class TestRegs(unittest.TestCase):
    def test_random_net_regs_are_bytes(self):
        rng = random.Random(1)
        for _ in range(50):
            regs = m.random_net(rng).to_regs()
            self.assertEqual(len(regs), m.N_RW_REGS)
            self.assertTrue(all(0 <= v <= 255 for v in regs))

    def test_random_nets_cover_all_actions(self):
        rng = random.Random(2)
        seen = {m.infer(m.random_net(rng).to_regs()).action for _ in range(500)}
        self.assertEqual(seen, {0, 1, 2, 3})


if __name__ == "__main__":
    unittest.main()
