#!/usr/bin/env python3
"""Parametric generator for the electrode flex (2-layer polyimide).

   python flex_gen.py --pitch 13.0 --out out/flex_M

Writes RS-274X Gerbers, an Excellon drill file and a PNG preview, then runs its own
checks (clearance, copper-to-edge, per-net connectivity, pin map against pinmap.py).

Layers
  F_Cu  signal layer, faces the SKIN. 32 sense lanes + bias spine + ZIF fingers.
  B_Cu  shield layer, faces OUTWARD. Ground pour (hatched in the bend zones) + 16 hop traces.
Geometry (mm): x runs around the wrist, y along the forearm. Pod p sits at x = p * pitch
with pins at y = +10 (P), 0 (BIAS), -10 (N). The tail leaves pod 0 toward -x.
"""
import argparse, os
import numpy as np
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
import pinmap

ap = argparse.ArgumentParser()
ap.add_argument("--pitch", type=float, default=13.0, help="pod pitch on the flat flex (band pitch + about 1 mm slack)")
ap.add_argument("--out", default="out/flex")
ap.add_argument("--pin-hole", type=float, default=1.0, help="plated hole for the pogo-pin tail")
ap.add_argument("--pin-pad", type=float, default=2.0)
A = ap.parse_args()

NP, PITCH, DY = pinmap.NPODS, A.pitch, 10.0
W, LANE, Y_IN = 0.13, 0.30, 1.45            # trace width, lane pitch, innermost lane centre
VIA, VIA_DRILL = 0.50, 0.25
SPINE_W, HOP_DX = 0.30, 1.6
TRUNK_HW, BAR_HW, BAR_HL = 7.2, 1.9, 11.7   # half-widths of trunk and pod bars, bar half-length
XA, XB, TAIL_EXTRA, FING_L, FING_W = -3.0, -17.0, 5.0, 3.5, 0.30
X_FING1 = XB - TAIL_EXTRA                   # finger end nearest the trunk
X_TIP = X_FING1 - FING_L - 0.3
TAIL_HW = 10.25                             # 20.5 mm wide tail for a 40-pin 0.5 mm ZIF
MIN_CLR, MIN_EDGE = 0.10, 0.20

xp = lambda p: p * PITCH
fy = lambda pin: 9.75 - 0.5 * (pin - 1)     # finger centre for FPC pin 1..40
fmap = pinmap.fpc_map()
pin_of = {net: pin for pin, net in fmap.items() if net.startswith("E")}

def lane_y(pin):
    if 3 <= pin <= 18:
        return Y_IN + (18 - pin) * LANE
    if 23 <= pin <= 38:
        return -(Y_IN + (pin - 23) * LANE)
    raise ValueError(pin)

front, back = {}, {}                        # net -> list of (LineString, width)
vias, th_pads, fingers = [], [], []         # (x, y, net)
def add(layer, net, pts, w=W):
    layer.setdefault(net, []).append((LineString(pts), w))

for p in range(NP):
    x, up = xp(p), (p % 2 == 0)
    s = 1.0 if up else -1.0                 # which half of the trunk this pod uses
    direct, hop = ("P", "N") if up else ("N", "P")
    for pol, y in (("P", DY), ("N", -DY)):
        th_pads.append((x, y, f"E{p}_{pol}"))
    th_pads.append((x, 0.0, "BIAS_ELEC"))
    # direct electrode: straight in from its own side to the inner lane of the pair
    nd, yd = f"E{p}_{direct}", lane_y(pin_of[f"E{p}_{direct}"])
    add(front, nd, [(x, s * DY), (x, yd + s * 0.5), (x - 0.5, yd), (XA, yd)])
    # hopped electrode: crosses under the trunk on the back layer, via, then the outer lane
    nh, yh = f"E{p}_{hop}", lane_y(pin_of[f"E{p}_{hop}"])
    vx, vy = x - HOP_DX, yh + s * 0.45
    add(back, nh, [(x, -s * DY), (vx, -s * (DY - HOP_DX)), (vx, vy)])
    vias.append((vx, vy, nh))
    add(front, nh, [(vx, vy), (vx - 0.45, yh), (XA, yh)])

for pin, net in fmap.items():               # fan-out and ZIF fingers
    yf, xc = fy(pin), X_FING1 - FING_L / 2
    fingers.append((xc, yf, "GND" if net == "SHLD" else net, pin))
    if net.startswith("E"):
        add(front, net, [(XA, lane_y(pin)), (XB, yf), (xc, yf)])
    elif net == "SHLD":
        vx = X_FING1 + (1.5 if pin % 2 else 2.5)
        add(front, "GND", [(xc, yf), (vx, yf)])
        vias.append((vx, yf, "GND"))
    else:
        add(front, "BIAS_ELEC", [(XB + 1.0, 0.0), (XB, yf), (xc, yf)], 0.2)
add(front, "BIAS_ELEC", [(xp(NP - 1), 0.0), (XB + 1.0, 0.0)], SPINE_W)

# ---- outline -----------------------------------------------------------------
x_end = xp(NP - 1) + BAR_HW
shape = unary_union(
    [box(XA, -TRUNK_HW, x_end, TRUNK_HW),
     Polygon([(XA, TRUNK_HW), (XB, TAIL_HW), (XB, -TAIL_HW), (XA, -TRUNK_HW)]),
     box(X_TIP, -TAIL_HW, XB, TAIL_HW)] +
    [box(xp(p) - BAR_HW, -BAR_HL, xp(p) + BAR_HW, BAR_HL) for p in range(NP)])
outline = shape.buffer(0.8, resolution=8).buffer(-0.8, resolution=8)      # radius on every inside corner
outline = outline.buffer(-0.5, resolution=8).buffer(0.5, resolution=8)    # and every outside corner
assert outline.geom_type == "Polygon" and not outline.interiors

# ---- back-side shield pour -----------------------------------------------------
keep = []
for net, segs in back.items():
    if net != "GND":
        keep += [ls.buffer(w / 2 + 0.25) for ls, w in segs]
keep += [Point(x, y).buffer(VIA / 2 + 0.25) for x, y, n in vias if n != "GND"]
keep += [Point(x, y).buffer(A.pin_pad / 2 + 0.3) for x, y, n in th_pads]
pour = outline.buffer(-0.3).intersection(box(X_FING1 + 0.5, -99, 999, 99)).difference(unary_union(keep))
bend = unary_union([box(xp(p) + BAR_HW + 0.4, -99, xp(p + 1) - BAR_HW - 0.4, 99) for p in range(NP - 1)])
solid = pour.difference(bend)
hatch_zone = pour.intersection(bend.buffer(0.15)).intersection(outline.buffer(-0.45))
hatch = []
x0, x1 = hatch_zone.bounds[0] - 20, hatch_zone.bounds[2] + 20
for sgn in (1, -1):
    for k in np.arange(x0, x1, 0.9):
        g = LineString([(k, -10), (k + sgn * 20, 10)]).intersection(hatch_zone)
        for part in getattr(g, "geoms", [g]):
            if part.geom_type == "LineString" and part.length > 0.3:
                hatch.append(part)
HATCH_W = 0.22

# ---- checks --------------------------------------------------------------------
def copper(layer_segs, net, layer):
    g = [ls.buffer(w / 2) for ls, w in layer_segs.get(net, [])]
    g += [Point(x, y).buffer(VIA / 2) for x, y, n in vias if n == net]
    g += [Point(x, y).buffer(A.pin_pad / 2) for x, y, n in th_pads if n == net]
    if layer == "F":
        g += [box(x - FING_L / 2, y - FING_W / 2, x + FING_L / 2, y + FING_W / 2) for x, y, n, _ in fingers if n == net]
    if layer == "B" and net == "GND":
        g += [solid] + [h.buffer(HATCH_W / 2) for h in hatch]
    return unary_union(g) if g else None

report = []
all_nets = sorted(set(front) | set(back) | {"GND"})
for layer, segs in (("F", front), ("B", back)):
    cu = {n: copper(segs, n, layer) for n in all_nets}
    cu = {n: g for n, g in cu.items() if g is not None and not g.is_empty}
    names = list(cu)
    worst = (9e9, None)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            d = cu[names[i]].distance(cu[names[j]])
            if d < worst[0]:
                worst = (d, (names[i], names[j]))
    edge = min(g.distance(outline.exterior) for g in cu.values())
    report.append(f"{layer}_Cu: min clearance {worst[0]:.3f} mm between {worst[1]}, min copper-to-edge {edge:.3f} mm")
    assert worst[0] >= MIN_CLR - 1e-6, report[-1]
    assert edge >= MIN_EDGE - 1e-6, report[-1]
    assert all(outline.contains(g) for g in cu.values()), "copper outside the outline"
for p in range(NP):                          # every electrode reaches the finger pinmap says it should
    for pol in "PN":
        net = f"E{p}_{pol}"
        u = unary_union([copper(front, net, "F")] + ([copper(back, net, "B")] if net in back else []))
        assert u.geom_type == "Polygon", f"{net} is not one connected piece"
        pad = next(Point(x, y) for x, y, n in th_pads if n == net)
        fing = next(Point(x, y) for x, y, n, k in fingers if n == net and k == pin_of[net])
        assert u.contains(pad) and u.contains(fing), net
assert copper(front, "BIAS_ELEC", "F").geom_type == "Polygon"
gnd_b = copper(back, "GND", "B")
assert gnd_b.geom_type == "Polygon", "shield pour is split"
assert all(gnd_b.contains(Point(x, y)) for x, y, n in vias if n == "GND")
report.append(f"connectivity: 32 electrode nets, bias spine and shield verified; "
              f"board {outline.bounds[2] - outline.bounds[0]:.1f} x {outline.bounds[3] - outline.bounds[1]:.1f} mm")

# ---- Gerber / drill writers -------------------------------------------------------
os.makedirs(A.out, exist_ok=True)
c = lambda v: str(int(round(v * 1e6)))

class Gerber:
    def __init__(self, name, function):
        self.path, self.aps, self.body = os.path.join(A.out, name), {}, []
        self.head = ["%TF.GenerationSoftware,openmyo16,flex_gen.py,1*%", f"%TF.FileFunction,{function}*%",
                     "%FSLAX46Y46*%", "%MOMM*%", "%LPD*%"]
    def ap(self, spec):
        if spec not in self.aps:
            self.aps[spec] = 10 + len(self.aps)
        self.body.append(f"D{self.aps[spec]}*")
    def line(self, pts, w):
        self.ap(f"C,{w:.3f}")
        self.body.append(f"X{c(pts[0][0])}Y{c(pts[0][1])}D02*")
        self.body += [f"X{c(x)}Y{c(y)}D01*" for x, y in pts[1:]]
    def flash(self, x, y, spec):
        self.ap(spec)
        self.body.append(f"X{c(x)}Y{c(y)}D03*")
    def region(self, ring):
        pts = list(ring.coords)
        self.body += ["G36*", f"X{c(pts[0][0])}Y{c(pts[0][1])}D02*"]
        self.body += [f"X{c(x)}Y{c(y)}D01*" for x, y in pts[1:]] + ["G37*"]
    def polygon(self, poly):
        for g in getattr(poly, "geoms", [poly]):
            self.region(g.exterior)
            if g.interiors:
                self.body.append("%LPC*%")
                for r in g.interiors:
                    self.region(r)
                self.body.append("%LPD*%")
    def save(self):
        defs = [f"%ADD{n}{s}*%" for s, n in self.aps.items()]
        open(self.path, "w").write("\n".join(self.head + defs + ["G01*"] + self.body + ["M02*"]) + "\n")

PAD = f"C,{A.pin_pad:.3f}"
g = Gerber("flex-F_Cu.gbr", "Copper,L1,Top")
for net, segs in front.items():
    for ls, w in segs:
        g.line(list(ls.coords), w)
for x, y, n, _ in fingers:
    g.flash(x, y, f"R,{FING_L:.3f}X{FING_W:.3f}")
for x, y, n in vias:
    g.flash(x, y, f"C,{VIA:.3f}")
for x, y, n in th_pads:
    g.flash(x, y, PAD)
g.save()
g = Gerber("flex-B_Cu.gbr", "Copper,L2,Bot")
g.polygon(solid)
for h in hatch:
    g.line(list(h.coords), HATCH_W)
for net, segs in back.items():
    for ls, w in segs:
        g.line(list(ls.coords), w)
for x, y, n in vias:
    g.flash(x, y, f"C,{VIA:.3f}")
for x, y, n in th_pads:
    g.flash(x, y, PAD)
g.save()
# coverlay openings (drawn features = exposed copper)
g = Gerber("flex-F_Mask.gbr", "Soldermask,Top")
for x, y, n in th_pads:
    g.flash(x, y, f"C,{A.pin_pad + 0.15:.3f}")
g.polygon(box(X_TIP + 0.1, -TAIL_HW + 0.2, X_FING1 + 0.2, TAIL_HW - 0.2))
g.save()
g = Gerber("flex-B_Mask.gbr", "Soldermask,Bot")
for x, y, n in th_pads:
    g.flash(x, y, f"C,{A.pin_pad + 0.15:.3f}")
g.save()
g = Gerber("flex-Edge_Cuts.gbr", "Profile,NP")
g.line(list(outline.exterior.coords), 0.10)
g.save()
# stiffeners: FR4 0.4 mm on the skin (F) side under every pod bar, PI on the B side behind the fingers
g = Gerber("flex-Stiffener_F_FR4_0.4mm.gbr", "Other,Stiffener")
for p in range(NP):
    g.polygon(box(xp(p) - BAR_HW + 0.2, -BAR_HL + 0.2, xp(p) + BAR_HW - 0.2, BAR_HL - 0.2))
g.save()
g = Gerber("flex-Stiffener_B_PI_to_0.3mm_total.gbr", "Other,Stiffener")
g.polygon(box(X_TIP, -TAIL_HW, X_FING1 + 1.0, TAIL_HW))
g.save()
with open(os.path.join(A.out, "flex-PTH.drl"), "w") as f:
    f.write(f"M48\nMETRIC,TZ\nT1C{VIA_DRILL:.3f}\nT2C{A.pin_hole:.3f}\n%\nG90\nG05\nT1\n")
    f.write("".join(f"X{x:.3f}Y{y:.3f}\n" for x, y, n in vias))
    f.write("T2\n" + "".join(f"X{x:.3f}Y{y:.3f}\n" for x, y, n in th_pads) + "M30\n")
with open(os.path.join(A.out, "README_fab.txt"), "w") as f:
    f.write("openmyo16 electrode flex, pod pitch %.2f mm\n" % PITCH +
            "2-layer polyimide flex, 1/2 oz copper, ENIG, 0.13 mm base. Min trace/space 0.13/0.10 mm, min drill 0.25 mm.\n"
            "F_Cu = signal side (faces skin). B_Cu = shield side.\n"
            "Stiffeners: FR4 0.4 mm on F side under each pod bar (clear the 3 pin holes); PI on B side behind the\n"
            "ZIF fingers for 0.30 mm total thickness. ZIF: 40 pins, 0.5 mm pitch, pin 1 at +y.\n"
            "Hard gold on the fingers is preferable to ENIG if the tail will be re-mated often.\n\n" + "\n".join(report) + "\n")

# ---- preview ----------------------------------------------------------------------
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, axes = plt.subplots(2, 1, figsize=(20, 7))
for ax, (lay, segs, col) in zip(axes, (("F_Cu (skin side): sense lanes, bias spine, ZIF fingers", front, "#b5651d"),
                                       ("B_Cu (outer side): shield pour, hatched bends, hop traces", back, "#1f5fa8"))):
    ax.plot(*outline.exterior.xy, color="k", lw=0.8)
    if segs is back:
        for gg in getattr(solid, "geoms", [solid]):
            ax.fill(*gg.exterior.xy, color="#9ec5ee", lw=0)
            for r in gg.interiors:
                ax.fill(*r.xy, color="white", lw=0)
        for h in hatch:
            ax.plot(*h.xy, color="#9ec5ee", lw=0.5)
    for net, ss in segs.items():
        for ls, w in ss:
            ax.plot(*ls.xy, color=col, lw=0.6)
    if segs is front:
        for x, y, n, _ in fingers:
            ax.plot([x - FING_L / 2, x + FING_L / 2], [y, y], color=col, lw=1.0)
    for x, y, n in th_pads:
        ax.add_patch(plt.Circle((x, y), A.pin_pad / 2, color="#d4a017"))
        ax.add_patch(plt.Circle((x, y), A.pin_hole / 2, color="white"))
    for x, y, n in vias:
        ax.add_patch(plt.Circle((x, y), VIA / 2, color="k"))
    ax.set_aspect("equal"); ax.set_title(lay, fontsize=10); ax.axis("off")
fig.tight_layout(); fig.savefig(os.path.join(A.out, "preview.png"), dpi=170)
fig2, ax = plt.subplots(figsize=(12, 9))
ax.plot(*outline.exterior.xy, color="k", lw=0.8)
for net, ss in back.items():
    for ls, w in ss:
        ax.plot(*ls.xy, color="#1f5fa8", lw=1.2)
for net, ss in front.items():
    for ls, w in ss:
        ax.plot(*ls.xy, color="#b5651d", lw=1.2)
for x, y, n in th_pads:
    ax.add_patch(plt.Circle((x, y), A.pin_pad / 2, color="#d4a017", alpha=0.7))
for x, y, n in vias:
    ax.add_patch(plt.Circle((x, y), VIA / 2, color="k"))
for x, y, n, _ in fingers:
    ax.plot([x - FING_L / 2, x + FING_L / 2], [y, y], color="#b5651d", lw=2)
ax.set_xlim(X_TIP - 1, xp(1) + 4); ax.set_ylim(-12.5, 12.5); ax.set_aspect("equal")
ax.set_title("tail, fan-out and pods 0-1 (brown = F_Cu, blue = B_Cu hops)")
fig2.tight_layout(); fig2.savefig(os.path.join(A.out, "preview_detail.png"), dpi=150)
print("\n".join(report)); print("wrote", A.out)
