"""Kepler engine: the orbit/transit math from github.com/TimEwing/kepler's kepler.py, minus matplotlib.

Python computes the data; the page draws the four panels. Differences from the original:
  * bug fixes: semi-minor axis is a*sqrt(1-e^2) (was (1-e)*a, which moved the star off the focus);
    find_transit's x_rot(t2) was missing args; pixel rows used pix_width for y
  * find_transit brackets crossings by sampling the whole orbit instead of assuming +-pi/4 windows,
    so any periapsis/eccentricity works
  * frames are evenly spaced in time (mean anomaly, via Kepler's equation) instead of in eccentric
    anomaly; identical for circular orbits
  * the lightcurve uses the exact circle-circle overlap; the sensor still uses geo.py's
    pixel/circle/circle intersection, with shortcuts for "planet off the star" and "planet fully on it"
  * math instead of numpy, so the browser doesn't need to download numpy
Runs natively too: `python3 engine.py` prints a summary of the default setup.
"""

import math
import random

from geo import circular_rect_intersect, three_way_intersect, circular_intersect

FRAMES = 200          # original: window * 0.005 steps
PAD = 0.35            # lightcurve margin each side of the transit (original: 10%; wider leaves enough
                      # out-of-transit baseline to see a noisy dip against)
GM_SUN = 1.32712440018e11   # km^3/s^2
DETECTION_SIGMA = 7.1       # Kepler pipeline's multiple-event-statistic threshold

# Noise models: (noise in ppm over ref_hours, observing baseline in days)
#   kepler: measured CDPP for 12th-magnitude sun-like stars (design goal was 20 ppm), 4-year mission
#   tess:   typical precision on hourly timescales, one 27-day sector
TELESCOPES = {
    'kepler': (30.0, 6.5, 4 * 365.25),
    'tess':   (60.0, 1.0, 27.0),
}


class NoTransit(Exception):
    pass


def make_args(sma, ecc, ape, inc, solar_rad, planet_rad, noise=0.001, pixels=8, seed=0,
              star_mass=1.0, telescope='custom'):
    """Angles in radians, distances in km, star_mass in solar masses. inc is the tilt from edge-on.

    telescope: 'custom' uses `noise` (std dev per lightcurve point, as a fraction of total flux, like
    the original); 'kepler' / 'tess' derive it from TELESCOPES; 'none' turns noise off.
    """
    if not 0 <= ecc < 1:
        raise NoTransit("eccentricity has to be at least 0 and below 1")
    args = dict(sma=sma, ecc=ecc, ape=ape, inc=inc, solar_rad=solar_rad, planet_rad=planet_rad,
                lightcurve_noise=noise, pixels=(pixels, pixels), seed=seed, star_mass=star_mass,
                telescope=telescope)
    args['smi'] = args['sma'] * math.sqrt(1 - ecc**2)  # semi minor axis (fixed; was (1-ecc)*sma)
    if sma * (1 - ecc) <= solar_rad + planet_rad:
        raise NoTransit("the planet's closest approach is inside the star")
    return args


# ---------- orbit (same as kepler.py; t is the eccentric anomaly) ----------

def x(t, args):
    return args['sma'] * math.cos(t) + args['ecc'] * args['sma']

def y(t, args):
    return args['smi'] * math.sin(t)

def x_rot(t, args):
    return x(t, args) * math.cos(args['ape']) + y(t, args) * math.sin(args['ape'])

def y_rot(t, args):
    return -x(t, args) * math.sin(args['ape']) + y(t, args) * math.cos(args['ape'])

# Projection, assuming earth is along the +x direction
def projection_y(t, args):
    return x_rot(t, args) * math.sin(args['inc'])

def projection_x(t, args):
    return y_rot(t, args)


# ---------- transit window ----------

def solve(t0, t1, f, target, precision=1e-9, max_itr=200):
    """Bisection for f(t) = target on a bracket [t0, t1] where f crosses target."""
    f0 = f(t0) - target
    if f0 == 0:
        return t0
    if f(t1) - target == 0:
        return t1
    for _ in range(max_itr):
        t = (t0 + t1) / 2
        v = f(t) - target
        if abs(v) <= precision or abs(t1 - t0) < 1e-15:
            return t
        if (v < 0) == (f0 < 0):
            t0, f0 = t, v
        else:
            t1 = t
    return (t0 + t1) / 2


def find_transit(args, samples=4096):
    """Returns (window_start, t_mid, window_end) in eccentric anomaly, unwrapped so start < mid < end.

    The window is when the planet's sky-plane x offset is within solar_rad + planet_rad of the star,
    around the crossing on the near (+x, Earth-facing) side.
    """
    f = lambda t: projection_x(t, args)
    ts = [2 * math.pi * i / samples for i in range(samples + 1)]
    mid = None
    for a, b in zip(ts, ts[1:]):
        if (f(a) <= 0) != (f(b) <= 0):
            t = solve(a, b, f, 0)
            if x_rot(t, args) > 0:
                mid = t
                break
    if mid is None:
        raise NoTransit("the planet never crosses in front of the star")

    edge = args['solar_rad'] + args['planet_rad']
    step = 2 * math.pi / samples

    def walk(direction):
        t = mid
        for _ in range(samples):
            nt = t + direction * step
            if abs(f(nt)) >= edge:
                return solve(t, nt, lambda s: abs(f(s)), edge)
            t = nt
        raise NoTransit("the orbit is too small to leave the star's disk")

    return walk(-1), mid, walk(+1)


# ---------- Kepler's equation: frames evenly spaced in time ----------
# x = a*cos(t) + e*a puts t = 0 at apoapsis (distance a(1+e)), i.e. t = E + pi for the usual
# eccentric anomaly E. Substituting into M = E - e*sin(E) gives M = t + e*sin(t) (up to a constant).

def mean_anomaly(t, e):
    return t + e * math.sin(t)

def eccentric_anomaly(M, e, E0):
    """Inverse of mean_anomaly (Newton's method), starting from E0."""
    E = E0
    for _ in range(50):
        d = (E + e * math.sin(E) - M) / (1 + e * math.cos(E))
        E -= d
        if abs(d) < 1e-13:
            break
    return E


# ---------- the main computation ----------

def setup(args):
    """Everything except the per-frame sensor images. Cheap."""
    e = args['ecc']
    ws, mid, we = find_transit(args)
    Ms, Mmid, Me = (mean_anomaly(E, e) for E in (ws, mid, we))
    span = Me - Ms

    def times(M0, M1, n):
        out, E = [], ws
        for i in range(n):
            M = M0 + (M1 - M0) * i / (n - 1)
            E = eccentric_anomaly(M, e, E)
            out.append((M, E))
        return out

    frames = times(Ms, Me, FRAMES)
    curve = times(Ms - span * PAD, Me + span * PAD, int(FRAMES * (1 + 2 * PAD)))

    R, Rp = args['solar_rad'], args['planet_rad']
    full = math.pi * R**2

    # Physical time from Kepler's third law
    period_s = 2 * math.pi * math.sqrt(args['sma']**3 / (GM_SUN * args['star_mass']))
    period_h = period_s / 3600
    point_h = (curve[1][0] - curve[0][0]) / (2 * math.pi) * period_h   # time per lightcurve point

    # Noise per lightcurve point, after stacking every transit seen during the observation
    tel = args['telescope']
    n_transits = 1
    if tel in TELESCOPES:
        ppm, ref_h, baseline_d = TELESCOPES[tel]
        # A window of length L catches floor(L/P) or floor(L/P)+1 transits, the latter with probability
        # frac(L/P), so round to the likelier count. At least 1: we assume we caught the one we're showing.
        n_transits = max(1, round(baseline_d * 24 / period_h))
        sigma = ppm * 1e-6 * math.sqrt(ref_h / point_h) / math.sqrt(n_transits)
    elif tel == 'none':
        sigma = 0.0
    else:
        sigma = args['lightcurve_noise']

    rng = random.Random(args['seed'])
    clean = []
    lightcurve = []
    for M, E in curve:
        blocked = circular_intersect(0, 0, R, projection_x(E, args), projection_y(E, args), Rp)
        clean.append(blocked / full)
        lightcurve.append((full - blocked) / full + rng.gauss(0, 1) * sigma)

    # Matched-filter signal-to-noise of the (stacked) transit: sqrt(sum(depth_i^2)) / sigma_point
    snr = math.sqrt(sum(d * d for d in clean)) / sigma if sigma > 0 else math.inf

    # Depth: the deepest point along the actual path (noise-free)
    depth = 0.0
    for M, E in frames:
        depth = max(depth, circular_intersect(0, 0, R, projection_x(E, args), projection_y(E, args), Rp) / full)

    orbit = [(x_rot(t / 100, args), y_rot(t / 100, args)) for t in range(0, 629)]
    return {
        'frames': [{'M': M, 'transit': (projection_x(E, args), -projection_y(E, args)),  # flipped like the original
                    'topdown': (x_rot(E, args), y_rot(E, args))} for M, E in frames],
        'curve_M': [M for M, _ in curve],
        'curve': lightcurve,
        'model': [1 - d for d in clean],              # noise-free lightcurve
        'orbit': orbit,
        'impact': abs(projection_y(mid, args)) / R,    # sky-plane offset at mid-transit, in star radii
        'transits': depth > 0,
        'depth': depth,
        'duration': span / (2 * math.pi),             # fraction of the orbital period
        'period_hours': period_h,
        'duration_hours': span / (2 * math.pi) * period_h,
        'n_transits': n_transits,
        'sigma': sigma,                               # noise per lightcurve point, after stacking
        'snr': snr if snr != math.inf else None,
        'threshold': DETECTION_SIGMA,
        'solar_rad': R, 'planet_rad': Rp, 'sma': args['sma'],
    }


class Sensor:
    """Per-frame pixel images, like kepler.py's data_time_series (0-255, rows top to bottom)."""

    def __init__(self, args, frames):
        self.args = args
        self.frames = frames
        n = args['pixels'][0]
        R = args['solar_rad']
        self.n = n
        self.pw = 2 * R / n
        self.pix_max = self.pw * self.pw
        # Unobstructed light per pixel never changes, so compute it once
        self.solar = [[circular_rect_intersect(x * self.pw - R, y * self.pw - R, (x + 1) * self.pw - R,
                                               (y + 1) * self.pw - R, 0, 0, R)
                       for x in range(n)] for y in range(n)]

    def frame(self, i):
        a = self.args
        R, Rp, n, pw = a['solar_rad'], a['planet_rad'], self.n, self.pw
        ox, oy = self.frames[i]['transit']
        oy = -oy  # undo the display flip; geometry uses projection_y directly
        d = math.hypot(ox, oy)
        out = []
        for y in range(n):
            y0, y1 = y * pw - R, (y + 1) * pw - R
            for x in range(n):
                x0, x1 = x * pw - R, (x + 1) * pw - R
                area = self.solar[y][x]
                if area > 0 and d < R + Rp and x1 > ox - Rp and x0 < ox + Rp and y1 > oy - Rp and y0 < oy + Rp:
                    if d + Rp <= R:   # planet entirely on the star: blocked = planet within the pixel
                        area -= circular_rect_intersect(x0, y0, x1, y1, ox, oy, Rp)
                    else:
                        area -= three_way_intersect(x0, y0, x1, y1, 0, 0, R, ox, oy, Rp)
                out.append(max(0, min(255, int(area / self.pix_max * 255))))
        return out


if __name__ == '__main__':
    import time
    # kepler.py's get_args() defaults
    a = make_args(sma=9_000_000, ecc=0.0, ape=0.0, inc=0.01, solar_rad=696_000, planet_rad=680_000)
    t0 = time.time()
    s = setup(a)
    t1 = time.time()
    sensor = Sensor(a, s['frames'])
    imgs = [sensor.frame(i) for i in range(FRAMES)]
    t2 = time.time()
    print(f"setup {1000*(t1-t0):.0f} ms, sensor {1000*(t2-t1):.0f} ms; impact {s['impact']:.3f} R*, "
          f"depth {100*s['depth']:.1f}%, duration {100*s['duration']:.2f}% of orbit")
