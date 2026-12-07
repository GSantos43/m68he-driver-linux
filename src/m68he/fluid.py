"""High-contrast 2D Stable Fluids simulation (Jos Stam method) for boot screen & Mural.

Implements a smooth CPU 2D Stable Fluids solver with:
- Continuous line-interpolated pointer trails, click bursts, keypress pulses, and organic ambient jets
- Semi-Lagrangian advection: q(x, t + dt) = q(x - u(x)*dt, t)
- Damped diffusion (Gauss-Seidel relaxation)
- Pressure projection: nabla^2 p = div(u), u <- u - grad(p)
- Enhanced vorticity confinement creating luminous swirling filaments
- Electric-blue / cyan emissive veins + bloom buffer over near-black obsidian (#03050B)
"""

from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class FluidConfig:
    width: int = 72
    height: int = 42
    viscosity: float = 0.00009
    diffusion: float = 0.00006
    dye_decay: float = 0.982
    velocity_decay: float = 0.988
    vorticity: float = 4.2
    solver_iterations: int = 6
    reduced_motion: bool = False
    ambient_enabled: bool = True


class StableFluidSim:
    """CPU-friendly 2D Jos Stam Stable Fluids solver producing RGB24 + bloom frames."""

    def __init__(self, config: FluidConfig | None = None) -> None:
        self.cfg = config or FluidConfig()
        self.w = max(20, int(self.cfg.width))
        self.h = max(14, int(self.cfg.height))
        n = self.w * self.h
        self.u = [0.0] * n
        self.v = [0.0] * n
        self.u0 = [0.0] * n
        self.v0 = [0.0] * n
        # Dye channels: d0 = electric blue plasma, d1 = bright cyan core filaments
        self.d0 = [0.0] * n
        self.d1 = [0.0] * n
        self.d0_prev = [0.0] * n
        self.d1_prev = [0.0] * n
        self._p = [0.0] * n
        self._div = [0.0] * n
        self._curl = [0.0] * n
        self._rgb_buf = bytearray(n * 3)
        self._bloom_buf = bytearray(n * 3)
        self._time = 0.0
        self._paused = False
        self._seed_initial_aesthetic()

    def _seed_initial_aesthetic(self) -> None:
        """Seed crisp diagonal electric-blue/cyan filaments in top-right and flowing trails in lower-left."""
        self.inject_splat(0.88, 0.14, -2.1, 1.15, blue=1.35, cyan=0.95, radius=0.075)
        self.inject_splat(0.76, 0.24, -1.7, 0.85, blue=1.10, cyan=0.80, radius=0.065)
        self.inject_splat(0.92, 0.30, -1.9, 0.45, blue=0.95, cyan=0.70, radius=0.060)
        self.inject_splat(0.10, 0.86, 2.0, -0.95, blue=1.25, cyan=0.90, radius=0.070)
        self.inject_splat(0.22, 0.78, 1.6, -0.65, blue=0.95, cyan=0.75, radius=0.060)
        self.inject_splat(0.08, 0.68, 1.4, -0.30, blue=0.80, cyan=0.60, radius=0.055)
        for _ in range(12):
            self.step(0.032)

    @property
    def paused(self) -> bool:
        return self._paused

    def set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)

    def set_reduced_motion(self, reduced: bool) -> None:
        self.cfg.reduced_motion = bool(reduced)

    def reset(self) -> None:
        n = self.w * self.h
        self.u = [0.0] * n
        self.v = [0.0] * n
        self.d0 = [0.0] * n
        self.d1 = [0.0] * n
        self._time = 0.0
        self._seed_initial_aesthetic()

    def inject_splat(
        self,
        nx: float,
        ny: float,
        vx: float,
        vy: float,
        *,
        blue: float = 1.2,
        cyan: float = 0.95,
        radius: float = 0.075,
    ) -> None:
        """Inject velocity impulse and blue/cyan dye at normalized coordinates [0..1]."""
        if self.cfg.reduced_motion:
            vx *= 0.25
            vy *= 0.25
            blue *= 0.45
            cyan *= 0.45
        w = self.w
        h = self.h
        cx = max(1.0, min(w - 2.0, nx * (w - 1)))
        cy = max(1.0, min(h - 2.0, ny * (h - 1)))
        rad = max(1.4, radius * min(w, h))
        r2 = rad * rad
        inv_2sigma2 = 1.0 / (0.38 * r2)
        x0 = max(1, int(cx - rad - 1))
        x1 = min(w - 2, int(cx + rad + 1))
        y0 = max(1, int(cy - rad - 1))
        y1 = min(h - 2, int(cy + rad + 1))
        u = self.u
        v = self.v
        d0 = self.d0
        d1 = self.d1
        exp = math.exp
        for y in range(y0, y1 + 1):
            dy = y - cy
            dy2 = dy * dy
            row = y * w
            for x in range(x0, x1 + 1):
                dx = x - cx
                dist2 = dx * dx + dy2
                if dist2 <= r2:
                    falloff = exp(-dist2 * inv_2sigma2)
                    idx = row + x
                    u[idx] += vx * falloff
                    v[idx] += vy * falloff
                    nb = d0[idx] + blue * falloff
                    nc = d1[idx] + cyan * falloff
                    d0[idx] = 3.0 if nb > 3.0 else nb
                    d1[idx] = 3.0 if nc > 3.0 else nc

    def inject_trail(
        self,
        nx0: float,
        ny0: float,
        nx1: float,
        ny1: float,
        vx: float,
        vy: float,
        *,
        blue: float = 0.95,
        cyan: float = 1.15,
        radius: float = 0.062,
    ) -> None:
        """Interpolate continuous filament along pointer movement so fast drags stay silky smooth."""
        dist = math.hypot(nx1 - nx0, ny1 - ny0)
        steps = max(1, min(6, int(dist / 0.025) + 1))
        scale = 1.0 / steps
        for s in range(1, steps + 1):
            t = s / float(steps)
            self.inject_splat(
                nx0 + (nx1 - nx0) * t,
                ny0 + (ny1 - ny0) * t,
                vx * scale,
                vy * scale,
                blue=blue * scale,
                cyan=cyan * scale,
                radius=radius,
            )

    def inject_burst(self, nx: float, ny: float) -> None:
        """Inject a swirling radial cyan/blue plasma bloom on click."""
        for k in range(5):
            ang = self._time * 1.7 + k * (math.tau / 5.0)
            vx = math.cos(ang) * 1.65
            vy = math.sin(ang) * 1.65
            self.inject_splat(
                nx + math.cos(ang) * 0.018,
                ny + math.sin(ang) * 0.024,
                vx,
                vy,
                blue=1.2,
                cyan=1.45,
                radius=0.075,
            )

    def inject_keypress(self, key_index_norm_x: float, key_index_norm_y: float = 0.55) -> None:
        """Inject a crisp luminous cyan swirl when a physical key is pressed."""
        angle = (self._time * 2.4 + key_index_norm_x * 6.28318) % 6.28318
        vx = math.cos(angle) * 1.85
        vy = math.sin(angle) * 1.45 - 0.85
        self.inject_splat(
            key_index_norm_x,
            key_index_norm_y,
            vx,
            vy,
            blue=1.45,
            cyan=1.65,
            radius=0.08,
        )

    def _set_bounds(self, b: int, x: list[float]) -> None:
        w = self.w
        h = self.h
        last_row = (h - 1) * w
        if b == 2:
            for i in range(1, w - 1):
                x[i] = -x[w + i]
                x[last_row + i] = -x[last_row - w + i]
        else:
            for i in range(1, w - 1):
                x[i] = x[w + i]
                x[last_row + i] = x[last_row - w + i]
        if b == 1:
            for j in range(1, h - 1):
                row = j * w
                x[row] = -x[row + 1]
                x[row + w - 1] = -x[row + w - 2]
        else:
            for j in range(1, h - 1):
                row = j * w
                x[row] = x[row + 1]
                x[row + w - 1] = x[row + w - 2]
        x[0] = 0.5 * (x[1] + x[w])
        x[w - 1] = 0.5 * (x[w - 2] + x[2 * w - 1])
        x[last_row] = 0.5 * (x[last_row + 1] + x[last_row - w])
        x[last_row + w - 1] = 0.5 * (x[last_row + w - 2] + x[last_row - 1])

    def _diffuse(self, b: int, x: list[float], x0: list[float], diff: float, dt: float) -> None:
        w = self.w
        h = self.h
        a = dt * diff * (w - 2) * (h - 2)
        if a <= 1e-9:
            x[:] = x0
            return
        inv_c = 1.0 / (1.0 + 4.0 * a)
        iters = max(2, self.cfg.solver_iterations // 2)
        for _ in range(iters):
            for j in range(1, h - 1):
                row = j * w
                up = row - w
                dn = row + w
                for i in range(1, w - 1):
                    idx = row + i
                    x[idx] = (x0[idx] + a * (x[idx - 1] + x[idx + 1] + x[up + i] + x[dn + i])) * inv_c
            self._set_bounds(b, x)

    def _advect(
        self,
        b: int,
        d: list[float],
        d0: list[float],
        u: list[float],
        v: list[float],
        dt: float,
    ) -> None:
        """Semi-Lagrangian advection q(x, t+dt) = q(x - u(x)*dt, t) with bilinear interpolation."""
        w = self.w
        h = self.h
        dt_x = dt * (w - 2)
        dt_y = dt * (h - 2)
        max_x = w - 1.5
        max_y = h - 1.5
        for j in range(1, h - 1):
            row = j * w
            for i in range(1, w - 1):
                idx = row + i
                x = i - dt_x * u[idx]
                y = j - dt_y * v[idx]
                if x < 0.5:
                    x = 0.5
                elif x > max_x:
                    x = max_x
                if y < 0.5:
                    y = 0.5
                elif y > max_y:
                    y = max_y
                i0 = int(x)
                j0 = int(y)
                s1 = x - i0
                s0 = 1.0 - s1
                t1 = y - j0
                t0 = 1.0 - t1
                r0 = j0 * w + i0
                r1 = r0 + w
                d[idx] = (
                    s0 * (t0 * d0[r0] + t1 * d0[r1])
                    + s1 * (t0 * d0[r0 + 1] + t1 * d0[r1 + 1])
                )
        self._set_bounds(b, d)

    def _project(self, u: list[float], v: list[float]) -> None:
        """Helmholtz-Hodge pressure projection: nabla^2 p = div(u), u <- u - grad(p)."""
        w = self.w
        h = self.h
        p = self._p
        div = self._div
        hx = 0.5 / (w - 2)
        hy = 0.5 / (h - 2)
        for j in range(1, h - 1):
            row = j * w
            up = row - w
            dn = row + w
            for i in range(1, w - 1):
                idx = row + i
                div[idx] = -(
                    hx * (u[idx + 1] - u[idx - 1])
                    + hy * (v[dn + i] - v[up + i])
                )
                p[idx] = 0.0
        self._set_bounds(0, div)
        self._set_bounds(0, p)

        for _ in range(self.cfg.solver_iterations):
            for j in range(1, h - 1):
                row = j * w
                up = row - w
                dn = row + w
                for i in range(1, w - 1):
                    idx = row + i
                    p[idx] = 0.25 * (div[idx] + p[idx - 1] + p[idx + 1] + p[up + i] + p[dn + i])
            self._set_bounds(0, p)

        sx = 0.5 * (w - 2)
        sy = 0.5 * (h - 2)
        for j in range(1, h - 1):
            row = j * w
            up = row - w
            dn = row + w
            for i in range(1, w - 1):
                idx = row + i
                u[idx] -= sx * (p[idx + 1] - p[idx - 1])
                v[idx] -= sy * (p[dn + i] - p[up + i])
        self._set_bounds(1, u)
        self._set_bounds(2, v)

    def _apply_vorticity(self, dt: float) -> None:
        eps = self.cfg.vorticity
        if eps <= 0.0:
            return
        w = self.w
        h = self.h
        u = self.u
        v = self.v
        curl = self._curl
        for j in range(1, h - 1):
            row = j * w
            up = row - w
            dn = row + w
            for i in range(1, w - 1):
                idx = row + i
                curl[idx] = 0.5 * ((v[idx + 1] - v[idx - 1]) - (u[dn + i] - u[up + i]))
        for j in range(2, h - 2):
            row = j * w
            up = row - w
            dn = row + w
            for i in range(2, w - 2):
                idx = row + i
                dw_dx = 0.5 * (abs(curl[idx + 1]) - abs(curl[idx - 1]))
                dw_dy = 0.5 * (abs(curl[dn + i]) - abs(curl[up + i]))
                mag = math.hypot(dw_dx, dw_dy) + 1e-5
                c = curl[idx]
                u[idx] += dt * eps * ((dw_dy / mag) * c)
                v[idx] -= dt * eps * ((dw_dx / mag) * c)

    def step(self, dt: float = 0.032) -> None:
        if self._paused:
            return
        dt = max(0.006, min(0.055, float(dt)))
        self._time += dt

        if self.cfg.reduced_motion:
            self._render_rgb()
            return

        if self.cfg.ambient_enabled:
            t = self._time
            # Fine swirling electric-blue/cyan jets in upper-right and lower-left
            tx1 = 0.86 + 0.08 * math.sin(t * 0.85)
            ty1 = 0.17 + 0.08 * math.cos(t * 0.67)
            self.inject_splat(
                tx1,
                ty1,
                -0.95 + 0.42 * math.cos(t * 1.25),
                0.62 + 0.38 * math.sin(t * 0.98),
                blue=0.24,
                cyan=0.18,
                radius=0.062,
            )
            tx2 = 0.72 + 0.07 * math.cos(t * 0.58)
            ty2 = 0.28 + 0.07 * math.sin(t * 0.91)
            self.inject_splat(
                tx2,
                ty2,
                -0.72 + 0.36 * math.sin(t * 0.88),
                0.38 + 0.34 * math.cos(t * 0.76),
                blue=0.17,
                cyan=0.15,
                radius=0.052,
            )
            lx = 0.13 + 0.10 * math.cos(t * 0.62)
            ly = 0.83 + 0.07 * math.sin(t * 0.79)
            self.inject_splat(
                lx,
                ly,
                0.88 + 0.38 * math.sin(t * 1.05),
                -0.52 + 0.32 * math.cos(t * 0.72),
                blue=0.22,
                cyan=0.16,
                radius=0.058,
            )

        # Velocity step
        self._apply_vorticity(dt)
        self.u0[:] = self.u
        self.v0[:] = self.v
        self._diffuse(1, self.u, self.u0, self.cfg.viscosity, dt)
        self._diffuse(2, self.v, self.v0, self.cfg.viscosity, dt)
        self._project(self.u, self.v)
        self.u0[:] = self.u
        self.v0[:] = self.v
        self._advect(1, self.u, self.u0, self.u0, self.v0, dt)
        self._advect(2, self.v, self.v0, self.u0, self.v0, dt)
        self._project(self.u, self.v)

        v_dec = self.cfg.velocity_decay
        d_dec = self.cfg.dye_decay
        u = self.u
        v = self.v
        for i in range(len(u)):
            u[i] *= v_dec
            v[i] *= v_dec

        # Dye step
        self.d0_prev[:] = self.d0
        self.d1_prev[:] = self.d1
        self._diffuse(0, self.d0, self.d0_prev, self.cfg.diffusion, dt)
        self._diffuse(0, self.d1, self.d1_prev, self.cfg.diffusion, dt)
        self.d0_prev[:] = self.d0
        self.d1_prev[:] = self.d1
        self._advect(0, self.d0, self.d0_prev, self.u, self.v, dt)
        self._advect(0, self.d1, self.d1_prev, self.u, self.v, dt)
        d0 = self.d0
        d1 = self.d1
        for i in range(len(d0)):
            d0[i] *= d_dec
            d1[i] *= d_dec

        self._render_rgb()

    def _render_rgb(self) -> None:
        """Filmic tone-mapped deep obsidian + electric-blue/cyan luminous plasma veins + subtle bloom."""
        buf = self._rgb_buf
        bloom = self._bloom_buf
        d0 = self.d0
        d1 = self.d1
        u = self.u
        v = self.v
        curl = self._curl
        n = self.w * self.h
        for i in range(n):
            b_dye = d0[i]
            c_dye = d1[i]
            # Vorticity + speed sculpts fine luminous filaments rather than solid white blobs
            shear = math.hypot(u[i], v[i]) * 0.65 + abs(curl[i]) * 0.95
            vein_e = (b_dye * 0.45 + c_dye * 0.85) * (0.42 + (1.45 if shear > 1.45 else shear))
            # Filmic Reinhard compression keeps saturated electric blue & cyan without clipping to flat white
            hdr_r = 0.012 + 0.03 * b_dye + 0.14 * c_dye + 0.36 * (vein_e * vein_e)
            hdr_g = 0.020 + 0.32 * b_dye + 0.78 * c_dye + 0.58 * (vein_e * vein_e)
            hdr_b = 0.045 + 1.15 * b_dye + 1.10 * c_dye + 0.72 * (vein_e * vein_e)

            r = (hdr_r / (1.0 + hdr_r)) * 255.0
            g = (hdr_g / (1.0 + hdr_g)) * 255.0
            b = (hdr_b / (1.0 + hdr_b)) * 255.0

            off = i * 3
            buf[off] = 255 if r >= 255.0 else int(r)
            buf[off + 1] = 255 if g >= 255.0 else int(g)
            buf[off + 2] = 255 if b >= 255.0 else int(b)

            # Soft cyan/blue emissive bloom only on luminous filaments
            br = max(0.0, r - 65.0) * 0.35
            bg = max(0.0, g - 95.0) * 0.48
            bb = max(0.0, b - 120.0) * 0.58
            bloom[off] = 255 if br >= 255.0 else int(br)
            bloom[off + 1] = 255 if bg >= 255.0 else int(bg)
            bloom[off + 2] = 255 if bb >= 255.0 else int(bb)

    def rgb_bytes(self) -> bytes:
        return bytes(self._rgb_buf)

    def bloom_bytes(self) -> bytes:
        return bytes(self._bloom_buf)

    @property
    def frame_size(self) -> tuple[int, int]:
        return (self.w, self.h)
