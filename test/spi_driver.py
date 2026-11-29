"""cocotb SPI mode-0 master used by the unit and top-level tests."""

from cocotb.triggers import ClockCycles


class SpiMaster:
    """Bit-bangs SPI mode 0 (MSB first), synchronous to the DUT clock.

    half = system clock cycles per SCLK half period (>= 2 keeps SCLK <= clk/4).
    The setters/getter abstract over pin wiring (module ports vs ui_in bits).
    """

    def __init__(self, clk, set_sclk, set_mosi, set_cs_n, get_miso, half=4):
        self.clk = clk
        self.set_sclk = set_sclk
        self.set_mosi = set_mosi
        self.set_cs_n = set_cs_n
        self.get_miso = get_miso
        self.half = half

    async def idle(self):
        self.set_cs_n(1)
        self.set_sclk(0)
        self.set_mosi(0)
        await ClockCycles(self.clk, self.half)

    async def _bits(self, value, n):
        """Shift n bits out on MOSI; return the n bits read from MISO."""
        got = 0
        for i in range(n - 1, -1, -1):
            self.set_mosi((value >> i) & 1)
            await ClockCycles(self.clk, self.half)
            got = (got << 1) | int(self.get_miso())   # sample at the rising edge
            self.set_sclk(1)
            await ClockCycles(self.clk, self.half)
            self.set_sclk(0)
        return got

    async def xfer(self, b0, b1):
        """One 16-bit transaction. Returns the byte read during byte 1."""
        self.set_cs_n(0)
        await ClockCycles(self.clk, self.half)
        await self._bits(b0, 8)
        got = await self._bits(b1, 8)
        await ClockCycles(self.clk, self.half)
        self.set_cs_n(1)
        await ClockCycles(self.clk, 2 * self.half)
        return got

    async def write(self, addr, data):
        await self.xfer(addr & 0x3F, data & 0xFF)

    async def read(self, addr):
        return await self.xfer(0x80 | (addr & 0x3F), 0x00)

    async def partial(self, value, n):
        """Send n bits then release CS (used to test aborted transactions)."""
        self.set_cs_n(0)
        await ClockCycles(self.clk, self.half)
        await self._bits(value, n)
        self.set_cs_n(1)
        await ClockCycles(self.clk, 2 * self.half)
