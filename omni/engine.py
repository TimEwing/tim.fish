"""Omnichrome engine, single-file port of github.com/TimEwing/omni for the browser.

The algorithm (OmniPix / OmniCluster / OmniChunk / OmniCube and the main assignment loop) is the
same as the original; the differences are plumbing:
  * no numpy / Pillow: images are flat lists of level values, so Pyodide doesn't need to fetch them
  * settings that were constants or hard-coded are parameters to generate()
  * prints are replaced with a progress callback
Runs under plain CPython too: `python3 engine.py 5` writes out_5bit.ppm.
"""

import colorsys
import math
import random
import time
from functools import total_ordering
from heapq import heappush, heappop

_INF = float('infinity')

# Module-level settings, set by generate() (the original kept these in constants.py)
_SIZE = 128        # color levels per channel
_HUE_WEIGHT = 8    # hue scaling in OmniPix.dist


class _Progress:
    """Throttled progress reporter: cb(phase, fraction, image_or_None)."""

    def __init__(self, cb, interval=0.2):
        self.cb = cb
        self.interval = interval
        self.last = 0.0
        self.image = None  # bytearray of level values, attached during assignment

    def __call__(self, phase, frac, force=False):
        if self.cb is None:
            return
        now = time.time()
        if force or now - self.last >= self.interval:
            self.last = now
            self.cb(phase, min(frac, 1.0), self.image)


_progress = _Progress(None)


@total_ordering
class OmniPix():
    __slots__ = ('color', 'potential', 'selected', 'hsv')

    def __init__(self, r, g, b):
        self.color = (r, g, b)
        self.potential = 0
        self.selected = False
        self.hsv = self._hsv()

    def __eq__(self, other):
        try:
            return self.color == other.color
        except AttributeError:
            return self.color == other

    # Rank colors based on intensity (G, then R, then B)
    def __gt__(self, other):
        if self.color[1] > other.color[1]:
            return True
        elif self.color[1] < other.color[1]:
            return False
        elif self.color[0] > other.color[0]:
            return True
        elif self.color[0] < other.color[0]:
            return False
        elif self.color[2] > other.color[2]:
            return True
        elif self.color[2] < other.color[2]:
            return False
        else:
            return False

    def __hash__(self):
        return hash(self.color)

    def __repr__(self):
        return str(self.color) + ' ' + str(self.potential)

    def dist(self, other):
        if self == other:
            return 0
        sh, oh = self.hsv, other.hsv
        return (
            # Hue is circular; take the shorter distance, scaled by both saturations
            min((sh[0] - oh[0]) % _SIZE, (oh[0] - sh[0]) % _SIZE)
                * (sh[1] / _SIZE)
                * (oh[1] / _SIZE)
                * _HUE_WEIGHT
            + abs(sh[1] - oh[1])
            + abs(sh[2] - oh[2])
        )

    def get_potential(self, other):
        sh, oh = self.hsv, other.hsv
        d = (
            min((sh[0] - oh[0]) % _SIZE, (oh[0] - sh[0]) % _SIZE)
            + abs(sh[1] - oh[1])
            + abs(sh[2] - oh[2])
        )
        return 1/d if d != 0 else _INF

    def _hsv(self):
        h, s, v = colorsys.rgb_to_hsv(
            self.color[0] / _SIZE,
            self.color[1] / _SIZE,
            self.color[2] / _SIZE,
        )
        return (int(h * _SIZE), int(s * _SIZE), int(v * _SIZE))


class OmniCluster():
    # Tree-build progress: total pixels assigned to centroids so far, vs. a rough estimate
    built = 0
    build_estimate = 1

    def __init__(self, omni_pixels, chunk_pix, chunk_size=4, depth=0):
        self.omni_pixels = omni_pixels
        self.chunk_pix = chunk_pix
        self.chunk_size = chunk_size  # number of branches per stem
        self.tree = None
        self.leafs = None
        self.depth = depth
        self.build()

    def build(self):
        if len(self.omni_pixels) <= self.chunk_size:
            self.leafs = self.omni_pixels
            return
        # Pick centroids: random.sample of indices, popped from the list back-to-front
        centroids = [
            self.omni_pixels.pop(x)
            for x in sorted(random.sample(range(len(self.omni_pixels)), self.chunk_size))[::-1]
        ]
        centroid_assignments = {}
        for centroid in centroids:
            centroid_assignments[centroid] = [centroid]
        for omni_pix in self.omni_pixels:
            centroid = min(centroids, key=omni_pix.dist)
            centroid_assignments[centroid].append(omni_pix)

        OmniCluster.built += len(self.omni_pixels)
        _progress('building color tree', OmniCluster.built / OmniCluster.build_estimate)

        self.tree = {}
        for centroid in centroid_assignments:
            try:
                self.tree[centroid] = OmniCluster(
                    centroid_assignments[centroid],
                    self.chunk_pix,
                    self.chunk_size,
                    depth=self.depth+1,
                )
            except RecursionError:
                # Random centroid selection can (rarely) produce a very lopsided tree
                raise RuntimeError(
                    "color tree got too deep (unlucky centroids), try another seed"
                ) from None

    def pop(self, target):
        if self.tree is None:
            if len(self.leafs) == 0:
                return None
            node = min(self.leafs, key=lambda x: target.dist(x))
            self.leafs.remove(node)
            return node
        elif len(self.tree) == 0:
            return None
        else:
            while True:
                if len(self.tree) > 0:
                    subtree_color = min(self.tree, key=lambda x: target.dist(x))
                    node = self.tree[subtree_color].pop(target)
                    if node is None:
                        del self.tree[subtree_color]
                    else:
                        return node
                else:
                    return None


class OmniChunk():
    def __init__(self, chunk_pix, branches):
        self.chunk_pix = chunk_pix
        self.branches = branches
        self.tree = None

    def build(self, omni_cube, count, last=False):
        if last:
            selected_pix = [x for x in omni_cube.cube if not x.selected]
        else:
            selected_pix = []
            adj_pixels_set = set()
            adj_pixels_heap = []

            current_pix = omni_cube.cube[self.chunk_pix]
            while len(selected_pix) < count:
                selected_pix.append(current_pix)
                current_pix.selected = True
                for adj_pix in omni_cube.adj(current_pix):
                    if adj_pix not in adj_pixels_set:
                        adj_pixels_set.add(adj_pix)
                        heappush(
                            adj_pixels_heap,
                            (adj_pix.potential - adj_pix.get_potential(self.chunk_pix), adj_pix)
                        )
                if len(adj_pixels_set) > 0:
                    potential, current_pix = heappop(adj_pixels_heap)
                    adj_pixels_set.discard(current_pix)
                else:
                    if len(selected_pix) == count:
                        break
                    current_pix = min(
                        [x for x in omni_cube.cube if x.potential < _INF and not x.selected],
                        key=self.chunk_pix.dist,
                    )

        self.tree = OmniCluster(selected_pix, self.chunk_pix, self.branches)

    def pop(self, omni_pix):
        return self.tree.pop(omni_pix)


class OmniCube():
    def __init__(self, colorsize, chunks, branches=4):
        # chunks: list of ((r,g,b), size) tuples
        self.colorsize = colorsize
        self.colorsize_max = colorsize - 1
        self.branches = branches
        self.chunk_pixels = [OmniPix(*color) for color, _ in chunks]
        self.chunk_sizes = {color: size for color, size in chunks}
        self.chunks = {}
        self.cube = {}
        _progress('building color cube', 0, force=True)
        for r in range(colorsize):
            for g in range(colorsize):
                for b in range(colorsize):
                    new_pix = OmniPix(r, g, b)
                    self.cube[new_pix] = new_pix
            _progress('building color cube', (r + 1) / colorsize)

        n = len(self.cube)
        OmniCluster.built = 0
        OmniCluster.build_estimate = n * max(1.0, math.log(max(n / branches, 2), branches))

        self.set_potentials()
        self.build_chunks()

    def set_potentials(self):
        n = len(self.cube)
        _progress('setting potentials', 0, force=True)
        for i, color in enumerate(self.cube.values()):
            potential = 0
            for chunk_pix in self.chunk_pixels:
                potential += color.get_potential(chunk_pix)
            color.potential = potential
            if i & 1023 == 0:
                _progress('setting potentials', i / n)

    def build_chunks(self):
        for chunk_pix in self.chunk_pixels:
            self.chunks[chunk_pix] = OmniChunk(chunk_pix, self.branches)
        for chunk_num, (chunk_color, chunk) in enumerate(self.chunks.items()):
            last = chunk_num == len(self.chunk_pixels) - 1
            chunk.build(self, self.chunk_sizes[chunk_color], last=last)

    def adj(self, color):
        r, g, b = color.color
        out = []
        if r > 0:
            out.append(self.cube[(r-1, g, b)])
        if r < self.colorsize_max:
            out.append(self.cube[(r+1, g, b)])
        if g > 0:
            out.append(self.cube[(r, g-1, b)])
        if g < self.colorsize_max:
            out.append(self.cube[(r, g+1, b)])
        if b > 0:
            out.append(self.cube[(r, g, b-1)])
        if b < self.colorsize_max:
            out.append(self.cube[(r, g, b+1)])
        return [x for x in out if not self.cube[x].selected]

    def pop(self, chunk, target):
        return self.chunks[OmniPix(*chunk)].pop(OmniPix(*target))


# ---------- pixel orderings ----------
# Each returns a sort key for (x, y), where x is the row (0..w-1) and y the column (0..h-1),
# matching the original's input_image[x, y] indexing.

def _spiral_key(w, h, pitch=12.0):
    def key(c):
        dx, dy = c[0] - w/2, c[1] - h/2
        r = math.hypot(dx, dy)
        t = (math.atan2(dx, dy) / (2 * math.pi)) % 1.0
        return math.floor(r / pitch - t) + t
    return key


ORDERINGS = {
    'center':   ("center out (circles)",  lambda w, h: lambda c: math.hypot(c[0] - w/2, c[1] - h/2)),
    'edges':    ("edges in",              lambda w, h: lambda c: -math.hypot(c[0] - w/2, c[1] - h/2)),
    'square':   ("center out (squares)",  lambda w, h: lambda c: max(abs(c[0] - w/2), abs(c[1] - h/2))),
    'diamond':  ("center out (diamonds)", lambda w, h: lambda c: abs(c[0] - w/2) + abs(c[1] - h/2)),
    'diagonal': ("diagonal sweep",        lambda w, h: lambda c: (c[0] - w/2) + (c[1] - h/2)),
    'spiral':   ("spiral",                _spiral_key),
    'sweep':    ("radar sweep",           lambda w, h: lambda c: math.atan2(c[0] - w/2, c[1] - h/2)),
    # From an older version of omni (commit a5a0147): grow outward from two centers on the diagonal
    'twin':     ("twin centers",          lambda w, h: lambda c: min((c[0] - w/4)**2 + (c[1] - h/4)**2,
                                                                   (c[0] - 3*w/4)**2 + (c[1] - 3*h/4)**2)),
    'rows':     ("row by row",            lambda w, h: lambda c: c[0] * h + c[1]),
    'random':   ("random",                None),  # handled in generate()
}


def generate(levels, rows, cols, input_levels=None, ordering='center', hue_weight=8,
             branches=4, self_weight=1, seed=None, by_input_color=None, progress=None):
    """Make an omnichromatic image.

    levels:        colors per channel; rows * cols must equal levels**3
    input_levels:  flat bytes/list of rows*cols*3 level values (0..levels-1), or None for black
    by_input_color: None to fill everywhere at once, or 'dark' / 'light' to fill one input color
                    region at a time, darkest or lightest first, using `ordering` within each region
    Returns a bytearray of rows*cols*3 level values (scale by 256/levels for 8-bit RGB).
    progress(phase, fraction, image_bytearray_or_None) is called periodically.
    """
    global _SIZE, _HUE_WEIGHT, _progress
    if rows * cols != levels ** 3:
        raise ValueError(f"{rows}x{cols} image needs {rows*cols} colors but there are {levels**3}")
    _SIZE = levels
    _HUE_WEIGHT = hue_weight
    _progress = _Progress(progress)
    if seed is not None:
        random.seed(seed)
    w, h = rows, cols
    n = w * h

    if input_levels is None:
        input_levels = bytes(n * 3)
    src = [tuple(input_levels[i*3:i*3+3]) for i in range(n)]  # src[x*h + y]

    # Chunk per unique input color, sized by its number of occurrences
    counts = {}
    for c in src:
        counts[c] = counts.get(c, 0) + 1
    chunks = sorted(counts.items())

    cube = OmniCube(levels, chunks, branches)

    if ordering == 'random':
        coords = [(x, y) for x in range(w) for y in range(h)]
        random.Random(seed).shuffle(coords)
    else:
        coords = sorted(((x, y) for x in range(w) for y in range(h)),
                        key=ORDERINGS[ordering][1](w, h))
    if by_input_color:
        # Rank regions by perceived brightness (Rec. 601 luma), ties broken by OmniPix ranking.
        # Stable sort keeps the chosen ordering within each region.
        regions = sorted(counts, key=lambda c: (0.299*c[0] + 0.587*c[1] + 0.114*c[2], OmniPix(*c)),
                         reverse=(by_input_color == 'light'))
        rank = {c: i for i, c in enumerate(regions)}
        coords.sort(key=lambda c: rank[src[c[0]*h + c[1]]])

    # Like the original, targets are read from the image being overwritten in place: already-placed
    # neighbors contribute their new color, unplaced ones their input color.
    img = list(src)
    out = bytearray(input_levels)
    _progress.image = out
    _progress('placing colors', 0, force=True)
    for i, (x, y) in enumerate(coords):
        p = x*h + y
        tl = []
        if x > 0:
            tl.append(img[p - h])
        if y > 0:
            tl.append(img[p - 1])
        if x < w-2:
            tl.append(img[p + h])
        if y < h-2:
            tl.append(img[p + 1])
        for _ in range(self_weight):
            tl.append(img[p])
        if not tl:
            tl.append(img[p])
        k = len(tl)
        target = (sum(c[0] for c in tl) // k, sum(c[1] for c in tl) // k, sum(c[2] for c in tl) // k)
        color = cube.pop(src[p], target).color
        img[p] = color
        out[p*3:p*3+3] = bytes(color)
        _progress('placing colors', (i + 1) / n)
    _progress('done', 1.0, force=True)
    return out


if __name__ == '__main__':
    import sys
    bits = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    ordering = sys.argv[2] if len(sys.argv) > 2 else 'center'
    lv = 2 ** bits
    r, c = 2 ** (3*bits // 2), 2 ** (3*bits - 3*bits // 2)
    t0 = time.time()
    def cb(phase, frac, img):
        print(f"\r[{time.time()-t0:6.1f}s] {phase:<22} {frac*100:5.1f}%", end='', flush=True)
    res = generate(lv, r, c, ordering=ordering, seed=1, progress=cb)
    print()
    print("unique colors:", len(set(zip(res[0::3], res[1::3], res[2::3]))), "of", r*c)
    with open(f"out_{bits}bit.ppm", "wb") as f:
        f.write(f"P6 {c} {r} 255\n".encode() + bytes(v * 256 // lv for v in res))
